import sqlite3
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import pytest
from akb import db


@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "fts_test.sqlite3")
    with db.connect() as conn:
        yield conn


def _add_book(conn, book_id):
    db.upsert_book(conn, {
        "book_id": book_id,
        "title": "T",
        "authors": [],
        "pdf_path": "x.pdf",
    })


def _chunk(book_id, suffix, text, page=1):
    return {
        "chunk_id": f"{book_id}:{suffix}",
        "book_id": book_id,
        "text": text,
        "page_start": page,
        "page_end": page,
        "chapter": None,
        "section": None,
    }


def _fts_count(conn, chunk_id):
    return conn.execute(
        "SELECT count(*) FROM chunks_fts WHERE chunk_id = ?", (chunk_id,)
    ).fetchone()[0]


def test_fts_no_duplicates_on_reinsert(temp_db):
    _add_book(temp_db, "b1")
    chunks = [_chunk("b1", "aaa", "градиентный спуск")]
    db.insert_chunks(temp_db, chunks)
    db.insert_chunks(temp_db, chunks)
    assert _fts_count(temp_db, "b1:aaa") == 1


def test_fts_duplicate_ids_in_one_batch(temp_db):
    _add_book(temp_db, "b2")
    chunks = [
        _chunk("b2", "same", "повторяющийся колонтитул", page=3),
        _chunk("b2", "same", "повторяющийся колонтитул", page=9),
    ]
    db.insert_chunks(temp_db, chunks)
    assert temp_db.execute("SELECT count(*) FROM chunks WHERE book_id='b2'").fetchone()[0] == 1
    assert _fts_count(temp_db, "b2:same") == 1


def test_fts_follows_text_change(temp_db):
    _add_book(temp_db, "b3")
    db.insert_chunks(temp_db, [_chunk("b3", "ccc", "старый текст про перцептрон")])
    db.insert_chunks(temp_db, [_chunk("b3", "ccc", "новый текст про трансформер")])
    old = temp_db.execute(
        "SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH ?", ("перцептрон",)
    ).fetchone()[0]
    new = temp_db.execute(
        "SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH ?", ("трансформер",)
    ).fetchone()[0]
    assert old == 0
    assert new == 1


def test_foreign_keys_enabled(temp_db):
    assert temp_db.execute("PRAGMA foreign_keys").fetchone()[0] == 1
    with pytest.raises(sqlite3.IntegrityError):
        db.insert_chunks(temp_db, [_chunk("no_such_book", "zzz", "сирота")])
    temp_db.rollback()