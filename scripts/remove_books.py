#!/usr/bin/env python
"""Безопасное удаление книг из базы: пробный прогон по умолчанию, карантин вместо стирания.

Что делает с --apply: копия SQLite-базы, журнал удаляемых строк (для отката),
удаление строк из всех таблиц с колонкой book_id (и из FTS), удаление векторов из Chroma,
перенос data/library/<book_id> в карантин. Без --apply ничего не меняет.

    .\\.venv\\Scripts\\python.exe scripts\\remove_books.py --ids-file audit\\delete_manga_ids.txt
    .\\.venv\\Scripts\\python.exe scripts\\remove_books.py --ids-file audit\\delete_manga_ids.txt --apply
    .\\.venv\\Scripts\\python.exe scripts\\remove_books.py --restore <журнал.json>
"""
from __future__ import annotations

import argparse
import datetime as dt
import json
import shutil
import sqlite3
import sys
from pathlib import Path


def q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def columns(con, table):
    return [r[1] for r in con.execute(f"PRAGMA table_info({q(table)})")]


def tables_with_book_id(con):
    """(таблица, виртуальная ли) для всех таблиц с колонкой book_id."""
    found = []
    for name, sql in con.execute("SELECT name, sql FROM sqlite_master WHERE type='table'"):
        if name.startswith("sqlite_") or name.endswith(("_data", "_idx", "_docsize", "_config", "_content")) and "fts" in name:
            continue
        try:
            if "book_id" in columns(con, name):
                found.append((name, bool(sql and "VIRTUAL" in sql.upper())))
        except sqlite3.Error:
            continue
    return found


def find_chroma_candidates(root: Path):
    """Каталоги Chroma вне резервных копий (backups) и карантина."""
    data = root / "data"
    found = []
    if data.exists():
        for hit in data.rglob("chroma.sqlite3"):
            parts = {x.lower() for x in hit.parts}
            if "backups" in parts or "quarantine" in parts:
                continue
            found.append(hit.parent)
    return found


def find_chroma_dir(root: Path):
    """Единственный найденный каталог или None (при нескольких или ни одном нужен --chroma-dir)."""
    found = find_chroma_candidates(root)
    return found[0] if len(found) == 1 else None


def plan(con, ids):
    result = {}
    for table, virtual in tables_with_book_id(con):
        marks = ",".join("?" * len(ids))
        counts = dict(con.execute(
            f"SELECT book_id, COUNT(*) FROM {q(table)} WHERE book_id IN ({marks}) GROUP BY book_id", ids).fetchall())
        result[table] = {"virtual": virtual, "counts": counts}
    return result


def dump_rows(con, table, ids):
    marks = ",".join("?" * len(ids))
    cur = con.execute(f"SELECT * FROM {q(table)} WHERE book_id IN ({marks})", ids)
    cols = [d[0] for d in cur.description]
    rows = []
    for row in cur.fetchall():
        rows.append([v.hex() if isinstance(v, bytes) else v for v in row])
    return {"columns": cols, "rows": rows}


def fts_tables_for_chunks(con):
    """FTS-таблицы без колонки book_id: строки удаляются по rowid из chunks."""
    names = [r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table' AND sql LIKE '%VIRTUAL%fts%'")]
    return [n for n in names if "book_id" not in columns(con, n)]


def main(argv=None) -> int:
    p = argparse.ArgumentParser(description="Удаление книг в карантин (по умолчанию пробный прогон)")
    p.add_argument("--root", default=".")
    p.add_argument("--db")
    p.add_argument("--ids-file")
    p.add_argument("--ids", nargs="*", default=[])
    p.add_argument("--quarantine")
    p.add_argument("--chroma-dir")
    p.add_argument("--collection", default="textbooks")
    p.add_argument("--skip-vectors", action="store_true")
    p.add_argument("--apply", action="store_true")
    p.add_argument("--restore")
    args = p.parse_args(argv)

    root = Path(args.root).resolve()
    db_path = Path(args.db) if args.db else root / "data" / "knowledge_base.sqlite3"

    if args.restore:
        return restore(Path(args.restore), db_path)

    ids = list(args.ids)
    if args.ids_file:
        ids += [l.strip() for l in Path(args.ids_file).read_text(encoding="utf-8").splitlines() if l.strip()]
    ids = list(dict.fromkeys(ids))
    if not ids:
        print("Не указаны книги (--ids-file или --ids)", file=sys.stderr)
        return 2
    if not db_path.exists():
        print(f"Нет базы: {db_path}", file=sys.stderr)
        return 1

    stamp = dt.date.today().isoformat()
    quarantine = Path(args.quarantine) if args.quarantine else root / "data" / "quarantine" / stamp

    uri = db_path.resolve().as_uri() + ("" if args.apply else "?mode=ro")
    con = sqlite3.connect(uri, uri=True)
    try:
        known = {r[0] for r in con.execute("SELECT book_id FROM books")}
        missing = [i for i in ids if i not in known]
        if missing:
            print("Этих книг нет в базе, остановлено:")
            for m in missing:
                print("  ", m)
            return 1
        report = plan(con, ids)
        print(f"Книг к удалению: {len(ids)}")
        for table, info in report.items():
            print(f"  {table}: {sum(info['counts'].values())} строк")
        for book_id in ids:
            folder = root / "data" / "library" / book_id
            title = con.execute("SELECT title FROM books WHERE book_id=?", (book_id,)).fetchone()[0]
            print(f"  - {title} | папка {'есть' if folder.exists() else 'НЕТ'}")

        chroma_dir = None
        if not args.skip_vectors:
            chroma_dir = Path(args.chroma_dir) if args.chroma_dir else find_chroma_dir(root)
            if chroma_dir is None:
                print("Каталог Chroma не определён однозначно (копии в backups не считаются); "
                      "укажите --chroma-dir или --skip-vectors", file=sys.stderr)
                for c in find_chroma_candidates(root):
                    print("  кандидат:", c, file=sys.stderr)
                return 1
            if "backups" in {x.lower() for x in chroma_dir.parts}:
                print(f"Отказ: {chroma_dir} похож на резервную копию", file=sys.stderr)
                return 1
            print(f"Векторы: {chroma_dir} / {args.collection}")

        if not args.apply:
            print("\nПробный прогон: ничего не изменено. Для удаления добавьте --apply")
            return 0

        quarantine.mkdir(parents=True, exist_ok=True)
        backup = quarantine / f"{db_path.name}.before_remove"
        shutil.copy2(db_path, backup)

        journal = {"created": dt.datetime.now().isoformat(timespec="seconds"), "ids": ids,
                   "quarantine": str(quarantine), "db_backup": str(backup),
                   "library_root": str(root / "data" / "library"), "tables": {}, "fts_rowids": {}}
        marks = ",".join("?" * len(ids))
        fts = fts_tables_for_chunks(con)
        chunk_rowids = []
        if "chunks" in report:
            chunk_rowids = [r[0] for r in con.execute(f"SELECT rowid FROM chunks WHERE book_id IN ({marks})", ids)]
        for table, info in report.items():
            journal["tables"][table] = dump_rows(con, table, ids)
        jpath = quarantine / "journal.json"
        jpath.write_text(json.dumps(journal, ensure_ascii=False), encoding="utf-8")

        with con:
            for name in fts:
                for i in range(0, len(chunk_rowids), 500):
                    part = chunk_rowids[i:i + 500]
                    con.execute(f"DELETE FROM {q(name)} WHERE rowid IN ({','.join('?' * len(part))})", part)
            for table, info in report.items():
                if info["virtual"]:
                    continue
                con.execute(f"DELETE FROM {q(table)} WHERE book_id IN ({marks})", ids)
            for table, info in report.items():
                if info["virtual"]:
                    con.execute(f"DELETE FROM {q(table)} WHERE book_id IN ({marks})", ids)
        print("База: строки удалены")
    finally:
        con.close()

    if chroma_dir is not None:
        import chromadb
        client = chromadb.PersistentClient(path=str(chroma_dir))
        coll = client.get_collection(args.collection)
        before = coll.count()
        coll.delete(where={"book_id": {"$in": ids}})
        print(f"Векторы: {before} -> {coll.count()}")

    moved = 0
    for book_id in ids:
        folder = root / "data" / "library" / book_id
        if folder.exists():
            shutil.move(str(folder), str(quarantine / book_id))
            moved += 1
    print(f"Папок перенесено в карантин: {moved}")
    print(f"Журнал отката: {jpath}")
    print("Теперь запустите reconcile.")
    return 0


def restore(journal_path: Path, db_path: Path) -> int:
    journal = json.loads(journal_path.read_text(encoding="utf-8"))
    con = sqlite3.connect(db_path)
    try:
        with con:
            for table, data in journal["tables"].items():
                cols = data["columns"]
                marks = ",".join("?" * len(cols))
                blob_cols = {c for c in cols}
                for row in data["rows"]:
                    con.execute(f"INSERT OR REPLACE INTO {q(table)} ({','.join(q(c) for c in cols)}) VALUES ({marks})", row)
    finally:
        con.close()
    quarantine = Path(journal["quarantine"])
    library = Path(journal["library_root"])
    for book_id in journal["ids"]:
        src = quarantine / book_id
        if src.exists():
            shutil.move(str(src), str(library / book_id))
    print("Восстановлены строки базы и папки. Векторы и FTS не восстанавливаются: переиндексируйте книги.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
