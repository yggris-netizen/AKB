"""Надёжный импорт PDF: хеш до работы, пропуск известных, возобновление по стадиям.

Порядок стадий: route -> copy -> extract -> enrich -> store (SQLite) -> index (Chroma).
Маршрут: нет текстового слоя или он неполный -> книга регистрируется без индексации (OCR не запускается).
SQLite пишется раньше Chroma; каждая стадия идемпотентна и журналируется в ingest_jobs.
"""
import hashlib
import os
import shutil
import sqlite3
from contextlib import closing, contextmanager
from datetime import datetime, timezone
from pathlib import Path

from . import db as dbm
from . import routing
from .chunking import make_chunks
from .config import BASE_DIR, DATA_DIR, INBOX_DIR, LIBRARY_DIR
from .enrich import enrich_book
from .extract import extract_pdf
from .index import index_book
from .metacheck import verify_metadata
from .models import Chunk

LOCK_PATH = DATA_DIR / ".ingest.lock"

# Книги, которые приняты, но в индекс не идут (нет текста / нужна проверка).
_UNPROCESSED = (routing.ROUTE_DEFERRED, routing.ROUTE_MIXED)


class IngestError(Exception):
    def __init__(self, code: str, message: str, retryable: bool = True):
        super().__init__(message)
        self.code = code
        self.retryable = retryable


class IngestLocked(Exception):
    pass


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            h.update(block)
    return h.hexdigest()


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds").replace("+00:00", "Z")


def _rel(path) -> str:
    """Путь для БД: относительно корня проекта, с прямыми слэшами; иначе абсолютный."""
    p = Path(path)
    try:
        return p.resolve().relative_to(Path(BASE_DIR).resolve()).as_posix()
    except ValueError:
        return str(p)


def _is_placeholder(title) -> bool:
    t = (title or "").strip()
    return (not t) or t.startswith("Неизвестно") or t.startswith("FAILED:")


def _metadata_status(meta, markdown: str = "") -> tuple[str, list[str]]:
    """M3: статус по проверке текста книги, а не по самооценке модели."""
    if getattr(meta, "needs_review", False):
        return "needs_review", ["model_needs_review"]
    return verify_metadata(meta, markdown)


# ------------------------------------------------------------ блокировка

@contextmanager
def ingest_lock():
    path = Path(LOCK_PATH)
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError:
        raise IngestLocked(
            f"Импорт уже запущен или прошлый запуск оборвался. Если других запусков нет, "
            f"удалите файл блокировки: {path}"
        )
    try:
        os.write(fd, f"{os.getpid()} {_now()}".encode())
        os.close(fd)
        yield
    finally:
        path.unlink(missing_ok=True)


# ------------------------------------------------------------ журнал

def _job_start(conn, sha, book_id, source) -> int:
    attempts = conn.execute(
        "SELECT COUNT(*) FROM ingest_jobs WHERE sha256 = ? AND status IN ('failed', 'done')",
        (sha,),
    ).fetchone()[0] + 1
    now = _now()
    cur = conn.execute(
        "INSERT INTO ingest_jobs (sha256, book_id, source_path, stage, status, attempts, "
        "started_at, updated_at) VALUES (?, ?, ?, 'copy', 'running', ?, ?, ?)",
        (sha, book_id, str(source), attempts, now, now),
    )
    conn.commit()
    return cur.lastrowid


def _job_update(conn, job_id, **fields) -> None:
    fields["updated_at"] = _now()
    sets = ", ".join(f"{k} = ?" for k in fields)
    conn.execute(f"UPDATE ingest_jobs SET {sets} WHERE job_id = ?", [*fields.values(), job_id])
    conn.commit()


def _record_skip(conn, sha, book_id, source) -> None:
    now = _now()
    conn.execute(
        "INSERT INTO ingest_jobs (sha256, book_id, source_path, stage, status, attempts, "
        "started_at, updated_at) VALUES (?, ?, ?, 'known', 'skipped', 1, ?, ?)",
        (sha, book_id, str(source), now, now),
    )
    conn.commit()


# ------------------------------------------------------------ стадии

def _publish_pdf(src: Path, book_id: str, sha: str) -> Path:
    target = LIBRARY_DIR / book_id / "source.pdf"
    if target.exists():
        if sha256_file(target) != sha:
            raise IngestError(
                "overwrite_protected",
                f"В библиотеке уже есть другой файл по пути {target}; перезапись запрещена",
                retryable=False,
            )
        return target
    target.parent.mkdir(parents=True, exist_ok=True)
    tmp = target.with_name("source.pdf.tmp")
    shutil.copy2(src, tmp)
    if sha256_file(tmp) != sha:
        tmp.unlink(missing_ok=True)
        raise IngestError("copy_verify_failed", "Хеш копии не совпал с оригиналом")
    os.replace(tmp, target)
    return target


def _already_extracted(book_id: str) -> bool:
    d = LIBRARY_DIR / book_id
    return (d / "book.md").exists() and (d / "book.json").exists()


def _safe_route(pdf_path: Path, *, with_facts: bool):
    """Решение маршрута или None, если определить не удалось (тогда работает прежний путь)."""
    try:
        decision = routing.classify_pdf(pdf_path, with_facts=with_facts)
    except Exception:  # noqa: BLE001
        return None
    return None if decision.route == routing.ROUTE_UNREADABLE else decision


_PLAN_BY_ROUTE = {
    routing.ROUTE_DEFERRED: "would_defer_no_text",
    routing.ROUTE_MIXED: "would_review_mixed",
}


def _load_or_extract(book_id: str, lib_pdf: Path) -> dict:
    book_dir = LIBRARY_DIR / book_id
    md, js = book_dir / "book.md", book_dir / "book.json"
    if md.exists() and js.exists():  # извлечение уже сделано: OCR не повторяем
        return {"markdown": md.read_text(encoding="utf-8"),
                "markdown_path": str(md), "json_path": str(js)}
    return extract_pdf(lib_pdf, book_id=book_id)


def _load_chunks(conn, book_id: str) -> list[Chunk]:
    rows = conn.execute(
        "SELECT chunk_id, book_id, text, page_start, page_end, chapter, section "
        "FROM chunks WHERE book_id = ?", (book_id,)
    ).fetchall()
    return [Chunk(**dict(r)) for r in rows]


def _chroma_count(book_id: str) -> int:
    import chromadb
    from .config import CHROMA_DIR
    col = chromadb.PersistentClient(path=str(CHROMA_DIR)).get_or_create_collection("textbooks")
    return len(col.get(where={"book_id": book_id}, include=[])["ids"])


# ------------------------------------------------------------ основной вход

def _plan(pdf_path: Path, sha: str) -> dict:
    row, n_chunks = None, 0
    if dbm.DB_PATH.exists():
        try:
            conn = sqlite3.connect(Path(dbm.DB_PATH).resolve().as_uri() + "?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            row = conn.execute(
                "SELECT book_id, status FROM books WHERE sha256 = ?", (sha,)).fetchone()
            if row is not None:
                n_chunks = conn.execute(
                    "SELECT COUNT(*) FROM chunks WHERE book_id = ?", (row["book_id"],)).fetchone()[0]
            conn.close()
        except sqlite3.Error:
            row = None
    base = {"file": pdf_path.name, "sha256": sha}
    if row is None:
        decision = _safe_route(pdf_path, with_facts=False)
        status = _PLAN_BY_ROUTE.get(decision.route, "would_ingest_new") if decision else "would_ingest_new"
        out = {**base, "status": status, "book_id": f"pdf_{sha}"}
        if decision is not None:
            out["route"] = decision.route
            out["pages"] = decision.pages
            out["text_ratio"] = decision.text_ratio
        return out
    if row["status"] == "indexed" and n_chunks > 0:
        return {**base, "status": "would_skip_known", "book_id": row["book_id"]}
    if row["status"] in _UNPROCESSED:
        return {**base, "status": "would_skip_deferred", "book_id": row["book_id"]}
    return {**base, "status": "would_resume", "book_id": row["book_id"]}


def ingest_file(pdf_path, *, dry_run: bool = False, owner_meta: dict | None = None,
                on_stage=None) -> dict:
    """owner_meta: поля, подтверждённые владельцем (шаг 8 pdfflow), модель их не меняет."""
    pdf_path = Path(pdf_path)
    sha = sha256_file(pdf_path)
    if dry_run:
        return _plan(pdf_path, sha)

    notify = on_stage or (lambda name: None)
    stage, job_id, book_id = "lookup", None, None
    base = {"file": pdf_path.name, "sha256": sha}
    with closing(dbm.connect()) as conn:
        try:
            row = dbm.find_book_by_sha(conn, sha)
            if row is not None:
                book_id = row["book_id"]
                if row["status"] == "indexed" and dbm.count_chunks(conn, book_id) > 0:
                    _record_skip(conn, sha, book_id, pdf_path)
                    return {**base, "status": "skipped_known", "book_id": book_id}
                if row["status"] in _UNPROCESSED:
                    _record_skip(conn, sha, book_id, pdf_path)
                    return {**base, "status": "skipped_deferred", "book_id": book_id}
            else:
                book_id = f"pdf_{sha}"

            job_id = _job_start(conn, sha, book_id, pdf_path)

            stage = "route"
            _job_update(conn, job_id, stage=stage)
            decision = None if _already_extracted(book_id) else _safe_route(pdf_path, with_facts=True)

            stage = "copy"
            notify(stage)
            lib_pdf = _publish_pdf(pdf_path, book_id, sha)

            if decision is not None and decision.route in _UNPROCESSED:
                # Текста нет или он неполный: OCR не запускаем, факты сохраняем, в индекс не идём.
                stage = "store"
                _job_update(conn, job_id, stage=stage)
                dbm.register_unprocessed(
                    conn, book_id, sha, _rel(lib_pdf),
                    decision.route, decision.reason, decision.to_dict(),
                )
                _job_update(conn, job_id, stage="done", status="done")
                return {**base, "status": decision.route, "book_id": book_id,
                        "reason": decision.reason}

            stage = "extract"
            _job_update(conn, job_id, stage=stage)
            notify(stage)
            extracted = _load_or_extract(book_id, lib_pdf)
            paths = {
                "pdf_path": _rel(lib_pdf),
                "markdown_path": _rel(extracted["markdown_path"]),
                "json_path": _rel(extracted["json_path"]),
            }

            stage = "enrich"
            _job_update(conn, job_id, stage=stage)
            notify(stage)
            have_meta = owner_meta is None and row is not None and not _is_placeholder(row["title"])
            meta = None if have_meta else enrich_book(book_id, extracted["markdown"])

            stage = "store"
            _job_update(conn, job_id, stage=stage)
            notify(stage)
            if have_meta:
                dbm.set_book_state(conn, book_id, "stored", **paths)
            else:
                if owner_meta is None:
                    m_status, m_reasons = _metadata_status(meta, extracted["markdown"])
                else:  # от модели остаются только тема, уровень и тип
                    meta = meta.model_copy(update={**owner_meta, "confidence": 1.0, "needs_review": False})
                    m_status, m_reasons = "manual_confirmed", []
                dbm.upsert_book(conn, {
                    **meta.model_dump(),
                    "book_id": book_id, **paths,
                    "status": "stored",
                    "needs_review": 0 if m_status in ("auto_confirmed", "manual_confirmed") else 1,
                    "sha256": sha,
                    "metadata_status": m_status,
                })
                conn.execute(
                    "UPDATE books SET status_reason = ? WHERE book_id = ? "
                    "AND metadata_status <> 'manual_confirmed'",
                    ("; ".join(m_reasons) or None, book_id))
                conn.commit()
            if dbm.count_chunks(conn, book_id) == 0:
                chunks = make_chunks(book_id, extracted["markdown"])
                if not chunks:
                    raise IngestError("empty_text", "В книге не найден текст для индексации", retryable=False)
                dbm.insert_chunks(conn, [c.model_dump() for c in chunks])

            stage = "index"
            _job_update(conn, job_id, stage=stage)
            notify(stage)
            expected = dbm.count_chunks(conn, book_id)
            if _chroma_count(book_id) < expected:
                index_book(book_id, _load_chunks(conn, book_id))
            dbm.set_book_state(conn, book_id, "indexed")

            _job_update(conn, job_id, stage="done", status="done")
            return {**base, "status": "indexed", "book_id": book_id}

        except Exception as exc:  # noqa: BLE001
            code = exc.code if isinstance(exc, IngestError) else f"{stage}_error"
            retryable = exc.retryable if isinstance(exc, IngestError) else True
            message = str(exc)[:500]
            try:
                conn.rollback()
                if job_id is not None:
                    _job_update(conn, job_id, status="failed", error_code=code,
                                error_message=message, retryable=int(retryable))
                if book_id:
                    conn.execute(
                        "UPDATE books SET status = 'failed' WHERE book_id = ? AND status <> 'indexed'",
                        (book_id,))
                    conn.commit()
            except sqlite3.Error:
                pass
            return {**base, "status": "failed", "stage": stage, "error_code": code,
                    "message": message, "book_id": book_id}


def archive_file(pdf_path: Path, res: dict):
    """Переносит PDF из inbox в inbox_archive, только если копия в библиотеке на месте."""
    lib = LIBRARY_DIR / res["book_id"] / "source.pdf"
    if not lib.exists() or lib.stat().st_size != pdf_path.stat().st_size:
        return None
    dest_dir = INBOX_DIR.parent / "inbox_archive"
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / pdf_path.name
    if dest.exists():
        dest = dest_dir / f"{pdf_path.stem}__{res['sha256'][:8]}{pdf_path.suffix}"
    shutil.move(str(pdf_path), str(dest))
    return dest


def run_batch(files, *, dry_run: bool = False, archive: bool = False, log=print) -> list[dict]:
    files = [Path(f) for f in files]
    results: list[dict] = []

    def _work():
        for i, f in enumerate(files, 1):
            log(f"[{i}/{len(files)}] {f.name}")
            try:
                res = ingest_file(f, dry_run=dry_run)
            except Exception as exc:  # noqa: BLE001
                res = {"file": f.name, "status": "failed", "stage": "unexpected",
                       "error_code": "unexpected_error", "message": str(exc)}
            if archive and not dry_run and res["status"] in (
                    "indexed", "skipped_known", "skipped_deferred", *_UNPROCESSED):
                dest = archive_file(f, res)
                res["archived_to"] = str(dest) if dest else None
            extra = f" ({res.get('error_code')}: {res.get('message')})" if res["status"] == "failed" else ""
            log(f"    -> {res['status']}{extra}")
            results.append(res)

    if dry_run:
        _work()
    else:
        with ingest_lock():
            _work()
    return results
