"""Книги с quality_status=ocr_unreliable/excluded не попадают в поиск."""
import sqlite3

import pytest

from akb import db as dbm
from akb import search


def _conn(with_quality_column=True):
    conn = sqlite3.connect(":memory:")
    conn.row_factory = sqlite3.Row
    conn.executescript(dbm.SCHEMA)
    if with_quality_column:
        conn.execute("ALTER TABLE books ADD COLUMN quality_status TEXT")
    return conn


def _add(conn, book_id, quality=None, status="indexed", meta="manual_confirmed"):
    cols = "book_id, title, pdf_path, status, metadata_status"
    vals = [book_id, book_id, "x", status, meta]
    if quality is not None:
        cols += ", quality_status"
        vals.append(quality)
    conn.execute(f"INSERT INTO books ({cols}) VALUES ({','.join('?' * len(vals))})", vals)
    conn.commit()


def test_hidden_quality_statuses_are_excluded():
    conn = _conn()
    _add(conn, "good")
    _add(conn, "bad_ocr", quality="ocr_unreliable")
    _add(conn, "excluded", quality="excluded")
    assert search.allowed_book_ids(conn) == ["good"]


def test_other_quality_values_and_null_stay_visible():
    conn = _conn()
    _add(conn, "a")
    _add(conn, "b", quality="checked")
    assert sorted(search.allowed_book_ids(conn)) == ["a", "b"]


def test_filter_also_applies_with_unreviewed_flag(monkeypatch):
    monkeypatch.setattr(search, "INCLUDE_UNREVIEWED", True)
    conn = _conn()
    _add(conn, "draft_ok", meta="draft")
    _add(conn, "draft_bad", meta="draft", quality="ocr_unreliable")
    assert search.allowed_book_ids(conn) == ["draft_ok"]


def test_works_when_column_is_missing():
    conn = _conn(with_quality_column=False)
    _add(conn, "good")
    assert search.allowed_book_ids(conn) == ["good"]


def test_not_indexed_still_excluded():
    conn = _conn()
    _add(conn, "deferred", status="deferred_no_text")
    _add(conn, "good")
    assert search.allowed_book_ids(conn) == ["good"]
