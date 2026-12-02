"""Ручное исправление метаданных. По умолчанию dry-run (база открывается только на чтение).
  python scripts/fix_metadata.py fixes.json            # показать, что изменится
  python scripts/fix_metadata.py fixes.json --apply    # копия БД + integrity_check копии + запись
Запись получает metadata_status='manual_confirmed', needs_review=0.
Книга задаётся book_id или book_id_like (LIKE, должен найти ровно 1).
Любая ошибка в любой записи отменяет всё. FTS и Chroma скрипт не обновляет."""
import argparse
import json
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_DB = ROOT / "data" / "knowledge_base.sqlite3"
ALLOWED = {"title", "authors", "year", "language", "edition", "publisher",
           "isbn", "topics", "level", "book_type"}
SERVICE = {"book_id", "book_id_like", "note"}


def open_db(path: Path, mode: str) -> sqlite3.Connection:
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode={mode}", uri=True, timeout=10)
    conn.row_factory = sqlite3.Row
    return conn


def to_db(key, value):
    """authors хранится строкой через ', ' (так пишет db.py)."""
    if key == "authors":
        if isinstance(value, list) and all(isinstance(a, str) and a.strip() for a in value):
            return ", ".join(a.strip() for a in value)
        if isinstance(value, str):
            return value.strip()
        raise ValueError("authors: нужна строка или список непустых строк")
    if key == "year" and value is not None and type(value) is not int:
        raise ValueError("year: нужно целое число")
    if isinstance(value, (list, dict)):
        raise ValueError(f"{key}: списки и объекты не поддерживаются")
    return value


def build_plan(conn, fixes):
    columns = {r["name"] for r in conn.execute("PRAGMA table_info(books)")}
    plan, errors, seen = [], [], set()
    for fx in fixes:
        ref = fx.get("book_id") or fx.get("book_id_like")
        if not ref:
            errors.append(f"нет book_id / book_id_like: {fx}")
            continue
        where = "book_id = ?" if fx.get("book_id") else "book_id LIKE ?"
        rows = conn.execute(f"SELECT * FROM books WHERE {where}", (ref,)).fetchall()
        if len(rows) != 1:
            errors.append(f"{ref}: найдено {len(rows)} (нужна ровно 1)")
            continue
        row = rows[0]
        book_id = row["book_id"]
        if book_id in seen:
            errors.append(f"{book_id}: книга указана дважды")
            continue
        seen.add(book_id)
        bad = set(fx) - ALLOWED - SERVICE
        missing = (set(fx) & ALLOWED) - columns
        if bad or missing:
            errors.append(f"{book_id}: недопустимые поля {sorted(bad)}, нет колонок {sorted(missing)}")
            continue
        try:
            changes = {k: to_db(k, v) for k, v in fx.items() if k in ALLOWED}
        except ValueError as e:
            errors.append(f"{book_id}: {e}")
            continue
        if not changes:
            errors.append(f"{book_id}: нет полей для изменения")
            continue
        plan.append((book_id, row, changes))
    return plan, errors


def backup(db_path: Path) -> Path:
    """Копия через SQLite backup API (учитывает WAL) с проверкой самой копии."""
    target = db_path.with_name(f"{db_path.name}.bak_{datetime.now():%Y%m%d_%H%M%S_%f}")
    with closing(open_db(db_path, "ro")) as src, closing(sqlite3.connect(target)) as dst:
        src.backup(dst)
        result = dst.execute("PRAGMA integrity_check").fetchone()[0]
    if result != "ok":
        sys.exit(f"integrity_check копии: {result}. Запись отменена")
    return target


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("fixes")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--db", type=Path, default=DEFAULT_DB)
    a = ap.parse_args(argv)
    if not a.db.is_file():
        sys.exit(f"нет базы: {a.db}")
    fixes = json.loads(Path(a.fixes).read_text(encoding="utf-8-sig"))

    with closing(open_db(a.db, "ro")) as conn:
        plan, errors = build_plan(conn, fixes)
    for book_id, row, changes in plan:
        print(f"\n{book_id}")
        for k, v in changes.items():
            print(f"  {k}: {row[k]!r} -> {v!r}")
        print(f"  metadata_status: {row['metadata_status']!r} -> 'manual_confirmed'")
        print(f"  needs_review: {row['needs_review']!r} -> 0")
    if errors:
        print()
        for e in errors:
            print(f"ОШИБКА {e}")
        sys.exit("Есть ошибки, ничего не записано")
    if not a.apply:
        print(f"\ndry-run: книг к изменению {len(plan)}. Для записи добавьте --apply")
        return
    if (a.db.parent / ".ingest.lock").exists():
        sys.exit("Найден .ingest.lock: идёт ingest или остался старый замок. Запись отменена")

    bak = backup(a.db)
    with closing(open_db(a.db, "rw")) as conn:
        with conn:  # одна транзакция: всё или ничего
            conn.execute("BEGIN IMMEDIATE")
            # план перестраивается под блокировкой записи
            plan, errors = build_plan(conn, fixes)
            if errors:
                raise SystemExit(f"База изменилась, запись отменена: {errors}")
            for book_id, _, changes in plan:
                sets = [f"{k} = ?" for k in changes]
                sets += ["metadata_status = 'manual_confirmed'", "needs_review = 0",
                         "status_reason = 'manual fix'"]
                cur = conn.execute(f"UPDATE books SET {', '.join(sets)} WHERE book_id = ?",
                                   (*changes.values(), book_id))
                if cur.rowcount != 1:
                    raise SystemExit(f"{book_id}: изменено строк {cur.rowcount}, откат")
    print(f"\nзаписано: {len(plan)}; копия БД: {bak}")


if __name__ == "__main__":
    main()
