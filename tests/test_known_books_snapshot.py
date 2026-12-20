"""Тест адаптера снимка известных книг (читает базу только на чтение)."""
import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

from akb.pdfflow_snapshot import SCHEMA, build_snapshot


def _make_db(path: Path, with_pages: bool = True) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE books (book_id TEXT, title TEXT, authors TEXT, sha256 TEXT, quality_status TEXT)")
    con.executemany(
        "INSERT INTO books VALUES (?,?,?,?,?)",
        [("b1", "Книга один", "А. Б.", "aa" * 32, None), ("b2", "Book two", None, None, "text_defects")],
    )
    if with_pages:
        con.execute("CREATE TABLE chunks (book_id TEXT, page_start INTEGER, page_end INTEGER)")
        con.executemany("INSERT INTO chunks VALUES (?,?,?)", [("b1", i, i) for i in range(1, 6)])
    con.commit()
    con.close()


def test_snapshot_fields(tmp_path):
    db = tmp_path / "kb with space.sqlite3"
    _make_db(db)
    snap = build_snapshot(db)
    assert snap["schema"] == SCHEMA
    b1, b2 = snap["books"]
    assert b1["pages"] == 5 and b1["flags"] == [] and b1["sha256"] == "aa" * 32
    assert b2["pages"] is None and b2["flags"] == ["text_defects"] and b2["sha256"] == "" and b2["authors"] == ""


def test_snapshot_without_pages_table(tmp_path):
    db = tmp_path / "kb.sqlite3"
    _make_db(db, with_pages=False)
    assert all(b["pages"] is None for b in build_snapshot(db)["books"])


def test_snapshot_is_read_only(tmp_path):
    db = tmp_path / "kb.sqlite3"
    _make_db(db)
    before = db.read_bytes()
    build_snapshot(db)
    assert db.read_bytes() == before
