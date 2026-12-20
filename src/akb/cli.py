"""Единый CLI: status, ingest, ask, review, backup, reconcile."""
import argparse
import shutil
import sqlite3
import sys
import tempfile
from collections import Counter
from contextlib import closing
from datetime import datetime
from pathlib import Path

from .config import (CHAT_MODEL, CHROMA_DIR, DATA_DIR, DB_PATH, EMBEDDING_MODEL,
                     INBOX_DIR, LIBRARY_DIR, resolve_path)

LOCK_NAME = ".ingest.lock"


# ------------------------------------------------------------ служебное

def ollama_status():
    """(доступен, список отсутствующих моделей, текст ошибки)."""
    try:
        import ollama
        resp = ollama.list()
        models = getattr(resp, "models", None) or resp["models"]
        names = {getattr(m, "model", None) or getattr(m, "name", None) for m in models}
    except Exception as exc:  # noqa: BLE001
        return False, [], str(exc)[:150]

    def has(name):
        return name in names or f"{name}:latest" in names

    return True, [m for m in (CHAT_MODEL, EMBEDDING_MODEL) if not has(m)], None


def _ro_connect():
    conn = sqlite3.connect(Path(DB_PATH).resolve().as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


# ------------------------------------------------------------ reconcile

def collect_findings(conn, chroma_ids=None, library_dir=None, check_files=True):
    """Возвращает список (уровень, код, сообщение). Уровни: FAIL, WARN."""
    out = []

    def add(level, code, msg):
        out.append((level, code, msg))

    books = conn.execute(
        "SELECT book_id, status, pdf_path, markdown_path, json_path FROM books").fetchall()
    counts = dict(conn.execute("SELECT book_id, COUNT(*) FROM chunks GROUP BY book_id").fetchall())

    for b in books:
        bid, n = b["book_id"], counts.get(b["book_id"], 0)
        if b["status"] == "indexed" and n == 0:
            add("FAIL", "indexed_without_chunks", bid)
        if b["status"] in ("new", "stored", "failed"):
            add("WARN", "unfinished", f"{bid}: status={b['status']}")
        if check_files:
            for label, col in (("pdf", "pdf_path"), ("md", "markdown_path"), ("json", "json_path")):
                value = b[col]
                p = resolve_path(value) if value else None
                if p is None or not p.exists():
                    add("FAIL", "missing_file", f"{bid} [{label}]")

    n = conn.execute("SELECT COUNT(*) FROM chunks WHERE book_id NOT IN "
                     "(SELECT book_id FROM books)").fetchone()[0]
    if n:
        add("FAIL", "chunks_orphans", f"чанков без книги: {n}")

    dup = conn.execute("SELECT COUNT(*) FROM (SELECT chunk_id FROM chunks_fts "
                       "GROUP BY chunk_id HAVING COUNT(*) > 1)").fetchone()[0]
    if dup:
        add("FAIL", "fts_duplicates", f"chunk_id с повторами в FTS: {dup}; лечится scripts/rebuild_fts.py")
    miss = conn.execute("SELECT COUNT(*) FROM chunks WHERE chunk_id NOT IN "
                        "(SELECT chunk_id FROM chunks_fts)").fetchone()[0]
    if miss:
        add("FAIL", "fts_missing", f"чанков без строки в FTS: {miss}; лечится scripts/rebuild_fts.py")
    orph = conn.execute("SELECT COUNT(*) FROM chunks_fts WHERE chunk_id NOT IN "
                        "(SELECT chunk_id FROM chunks)").fetchone()[0]
    if orph:
        add("FAIL", "fts_orphans", f"строк FTS без чанка: {orph}; лечится scripts/rebuild_fts.py")

    if chroma_ids is not None:
        sql_ids = {r[0] for r in conn.execute("SELECT chunk_id FROM chunks")}
        missing, extra = sql_ids - chroma_ids, chroma_ids - sql_ids
        if missing:
            per = Counter(i.rsplit(":", 1)[0] for i in missing)
            top = ", ".join(f"{k[-12:]}={v}" for k, v in per.most_common(5))
            add("FAIL", "chroma_missing", f"нет в Chroma: {len(missing)} (книги: {top})")
        if extra:
            per = Counter(i.rsplit(":", 1)[0] for i in extra)
            top = ", ".join(f"{k[-12:]}={v}" for k, v in per.most_common(5))
            add("WARN", "chroma_extra", f"в Chroma, но нет в SQLite: {len(extra)} (книги: {top})")

    if library_dir is not None and Path(library_dir).exists():
        known = {b["book_id"] for b in books}
        for d in sorted(Path(library_dir).iterdir()):
            if d.is_dir() and d.name not in known:
                add("WARN", "library_orphan_dir", d.name)

    try:
        stuck = conn.execute("SELECT COUNT(*) FROM ingest_jobs WHERE status = 'running'").fetchone()[0]
        if stuck:
            add("WARN", "stuck_job", f"задач в статусе running: {stuck}")
    except sqlite3.Error:
        pass
    return out


def fetch_chroma_ids(live: bool = False) -> set:
    import chromadb

    def _ids(path):
        col = chromadb.PersistentClient(path=str(path)).get_or_create_collection("textbooks")
        ids, offset = set(), 0
        while True:
            batch = col.get(limit=5000, offset=offset, include=[])["ids"]
            if not batch:
                return ids
            ids.update(batch)
            offset += len(batch)

    if live:
        return _ids(CHROMA_DIR)
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp) / "chroma"
        shutil.copytree(CHROMA_DIR, work)
        return _ids(work)


def cmd_reconcile(a) -> int:
    with closing(_ro_connect()) as conn:
        chroma = None
        if not a.no_chroma:
            print("Читаю Chroma" + (" (живую папку)" if a.live_chroma else " (временная копия)") + "...")
            chroma = fetch_chroma_ids(live=a.live_chroma)
        findings = collect_findings(conn, chroma_ids=chroma, library_dir=LIBRARY_DIR)
        books = conn.execute("SELECT COUNT(*) FROM books").fetchone()[0]
        chunks = conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0]
    if (Path(DATA_DIR) / LOCK_NAME).exists():
        findings.append(("WARN", "stale_lock", f"есть файл блокировки {LOCK_NAME}: идёт импорт или прошлый оборвался"))

    print(f"Книг: {books}, чанков: {chunks}" + (f", векторов: {len(chroma)}" if chroma is not None else ""))
    fails = [f for f in findings if f[0] == "FAIL"]
    for level, code, msg in findings:
        print(f"[{level}] {code}: {msg}")
    print(f"\nИтого: FAIL={len(fails)}, WARN={len(findings) - len(fails)}")
    if not findings:
        print("Расхождений нет.")
    return 1 if fails else 0


# ------------------------------------------------------------ status

def cmd_status(_a) -> int:
    print(f"БД: {DB_PATH}" + ("" if Path(DB_PATH).exists() else "  [НЕ НАЙДЕНА]"))
    if Path(DB_PATH).exists():
        with closing(_ro_connect()) as conn:
            print("Книг по статусам: " + ", ".join(
                f"{r[0]}={r[1]}" for r in conn.execute("SELECT status, COUNT(*) FROM books GROUP BY status")))
            print("Метаданные: " + ", ".join(
                f"{r[0]}={r[1]}" for r in conn.execute("SELECT metadata_status, COUNT(*) FROM books GROUP BY metadata_status")))
            print("На проверке (needs_review=1): " + str(
                conn.execute("SELECT COUNT(*) FROM books WHERE needs_review = 1").fetchone()[0]))
            print(f"Чанков: {conn.execute('SELECT COUNT(*) FROM chunks').fetchone()[0]}, "
                  f"FTS: {conn.execute('SELECT COUNT(*) FROM chunks_fts').fetchone()[0]}")
            try:
                failed = conn.execute("SELECT COUNT(*) FROM ingest_jobs WHERE status = 'failed'").fetchone()[0]
                print(f"Задач импорта с ошибкой: {failed}")
            except sqlite3.Error:
                print("Журнал импорта: таблицы ещё нет")
    print(f"inbox: {len(list(Path(INBOX_DIR).glob('*.pdf')))} PDF, library: "
          f"{len([d for d in Path(LIBRARY_DIR).iterdir() if d.is_dir()])} папок")
    ok, missing, err = ollama_status()
    if not ok:
        print(f"Ollama: НЕДОСТУПЕН ({err})")
    else:
        print("Ollama: доступен" + (f", нет моделей: {', '.join(missing)}" if missing else f", модели на месте ({CHAT_MODEL}, {EMBEDDING_MODEL})"))
    if (Path(DATA_DIR) / LOCK_NAME).exists():
        print(f"Блокировка импорта: ЕСТЬ ({LOCK_NAME})")
    return 0


# ------------------------------------------------------------ ingest

def cmd_ingest(a) -> int:
    from .ingest import IngestLocked, run_batch

    files = sorted(Path(INBOX_DIR).glob("*.pdf"))
    if a.only:
        files = [p for p in files if a.only.lower() in p.name.lower()]
    if a.limit > 0:
        files = files[: a.limit]
    if not files:
        print("Нет PDF для обработки (с учётом фильтров)")
        return 0
    if not a.dry_run:
        ok, missing, err = ollama_status()
        if not ok or missing:
            print("❌ Импорт остановлен: " + (f"Ollama недоступен ({err})" if not ok
                  else f"нет моделей: {', '.join(missing)}") + ". Ничего не записано.")
            return 2
    print(f"Найдено PDF: {len(files)}" + ("  [DRY-RUN]" if a.dry_run else ""))
    try:
        results = run_batch(files, dry_run=a.dry_run, archive=a.archive)
    except IngestLocked as exc:
        print(f"❌ {exc}")
        return 2
    for status, n in sorted(Counter(r["status"] for r in results).items()):
        print(f"  {status}: {n}")
    failed = [r for r in results if r["status"] == "failed"]
    for r in failed:
        print(f"  УПАЛ: {r['file']} на стадии {r.get('stage')} ({r.get('error_code')})")
    return 1 if failed else 0


# ------------------------------------------------------------ ask

def cmd_ask(a) -> int:
    from .search import answer_from_hits, page_label, search

    question = " ".join(a.question)
    hits = search(question, top_k=a.top_k)
    print("\n🔍 НАЙДЕННЫЕ ФРАГМЕНТЫ\n")
    if not hits:
        print("Релевантные фрагменты не найдены.")
    for i, h in enumerate(hits, 1):
        dist = f"distance: {h['distance']:.4f}, " if h["distance"] is not None else ""
        print(f"[{i}] {h['book_title']}, {page_label(h['page_start'], h['page_end'])} "
              f"({dist}rrf: {h['rrf_score']:.4f}) [источник: {h['sources']}]")
        print(f"    {h['text'][:300]}...")
    if not a.no_answer:
        print("\n🤖 ОТВЕТ\n")
        print(answer_from_hits(question, hits))
    return 0


# ------------------------------------------------------------ review

def cmd_review(a) -> int:
    from .db import connect

    if a.action == "list":
        with closing(connect()) as conn:
            rows = conn.execute(
                "SELECT book_id, title, authors, year, isbn, metadata_status, needs_review, confidence "
                "FROM books WHERE needs_review = 1 OR metadata_status IN ('needs_review', 'draft') "
                "ORDER BY title").fetchall()
        if not rows:
            print("✅ Очередь пуста.")
        for i, b in enumerate(rows, 1):
            print(f"{i}. {b['title']}\n   {b['book_id']}\n   авторы: {b['authors'] or '—'} | год: {b['year'] or '?'} "
                  f"| ISBN: {b['isbn'] or 'нет'} | {b['metadata_status']}, needs_review={b['needs_review']}")
        return 0

    if not a.ident:
        print("Укажите book_id или хеш (последние символы book_id)")
        return 2
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT book_id, title FROM books WHERE book_id = ?1 OR substr(book_id, -length(?1)) = ?1",
            (a.ident,)).fetchall()
        if len(rows) != 1:
            print("❌ Не найдено" if not rows else "❌ Несколько совпадений: " + "; ".join(r[0] for r in rows))
            return 1
        conn.execute("UPDATE books SET metadata_status = 'manual_confirmed', needs_review = 0, "
                     "updated_at = CURRENT_TIMESTAMP WHERE book_id = ?", (rows[0]["book_id"],))
        conn.commit()
    print(f"✅ Подтверждено вручную: {rows[0]['title']}")
    return 0


# ------------------------------------------------------------ backup

def _prune(directory: Path, pattern: str, keep: int):
    items = sorted(directory.glob(pattern), key=lambda p: p.name)
    for old in items[:-keep] if keep > 0 else []:
        shutil.rmtree(old) if old.is_dir() else old.unlink()
        print(f"  удалена старая копия: {old.name}")


def cmd_backup(a) -> int:
    backups = Path(DATA_DIR) / "backups"
    backups.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    dst_path = backups / f"knowledge_base.sqlite3.auto-{stamp}"
    src = sqlite3.connect(DB_PATH)
    dst = sqlite3.connect(dst_path)
    try:
        src.backup(dst)
    finally:
        dst.close()
        src.close()
    chk = sqlite3.connect(dst_path)
    result = chk.execute("PRAGMA integrity_check").fetchone()[0]
    chk.close()
    print(f"БД: {dst_path.name}, integrity_check: {result}")
    if result != "ok":
        print("❌ Копия не прошла проверку")
        return 1
    if a.with_chroma:
        copy = backups / f"chroma.auto-{stamp}"
        shutil.copytree(CHROMA_DIR, copy)
        print(f"Chroma: chroma.auto-{stamp}")
        store = copy / "chroma.sqlite3"
        if store.exists():
            with closing(sqlite3.connect(store)) as chk:
                result = chk.execute("PRAGMA integrity_check").fetchone()[0]
            print(f"Chroma integrity_check: {result}")
            if result != "ok":
                print("Копия Chroma не прошла проверку")
                return 1
    if a.prune:
        _prune(backups, "knowledge_base.sqlite3.auto-*", a.keep)
        _prune(backups, "chroma.auto-*", a.keep)
    return 0


# ------------------------------------------------------------ main

def build_parser():
    p = argparse.ArgumentParser(prog="akb", description="AI Knowledge Base")
    sub = p.add_subparsers(dest="cmd", required=True)

    sub.add_parser("status", help="состояние базы и сервисов").set_defaults(fn=cmd_status)

    s = sub.add_parser("ingest", help="обработать PDF из data/inbox")
    s.add_argument("--dry-run", action="store_true")
    s.add_argument("--archive", action="store_true")
    s.add_argument("--limit", type=int, default=0)
    s.add_argument("--only", default="")
    s.set_defaults(fn=cmd_ingest)

    s = sub.add_parser("ask", help="вопрос по библиотеке")
    s.add_argument("question", nargs="+")
    s.add_argument("--top-k", type=int, default=4)
    s.add_argument("--no-answer", action="store_true", help="только фрагменты, без модели")
    s.set_defaults(fn=cmd_ask)

    s = sub.add_parser("review", help="очередь проверки метаданных")
    s.add_argument("action", choices=["list", "confirm"])
    s.add_argument("ident", nargs="?")
    s.set_defaults(fn=cmd_review)

    s = sub.add_parser("backup", help="резервная копия БД (и Chroma)")
    s.add_argument("--with-chroma", action="store_true")
    s.add_argument("--prune", action="store_true", help="удалить старые авто-копии")
    s.add_argument("--keep", type=int, default=5)
    s.set_defaults(fn=cmd_backup)

    s = sub.add_parser("reconcile", help="сверка SQLite, FTS, файлов и Chroma (только чтение)")
    s.add_argument("--no-chroma", action="store_true")
    s.add_argument("--live-chroma", action="store_true", help="читать живую папку Chroma, а не копию")
    s.set_defaults(fn=cmd_reconcile)
    return p


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    args = build_parser().parse_args(argv)
    return args.fn(args)