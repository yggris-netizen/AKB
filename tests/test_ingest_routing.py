"""Маршрутизация при приёме: книги без текста не индексируются и не теряются."""
import json
import sqlite3

import pytest

try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz
    except ImportError:
        fitz = None

pytestmark = pytest.mark.skipif(fitz is None, reason="PyMuPDF не установлен")

from akb import db as dbm
from akb import ingest

LONG = "word " * 100


def _pdf(path, pages, title=None):
    doc = fitz.open()
    for text in pages:
        p = doc.new_page()
        if text:
            p.insert_textbox(fitz.Rect(40, 40, 550, 800), text, fontsize=10)
    if title:
        doc.set_metadata({"title": title})
    doc.save(str(path))
    doc.close()
    return path


@pytest.fixture()
def env(tmp_path, monkeypatch):
    lib = tmp_path / "library"
    monkeypatch.setattr(ingest, "LIBRARY_DIR", lib)
    monkeypatch.setattr(dbm, "DB_PATH", tmp_path / "kb.sqlite3")
    monkeypatch.setattr(ingest, "BASE_DIR", tmp_path)
    return tmp_path


def _row(book_id):
    conn = dbm.connect()
    try:
        return conn.execute("SELECT * FROM books WHERE book_id = ?", (book_id,)).fetchone()
    finally:
        conn.close()


def test_no_text_pdf_is_deferred_with_facts(env):
    f = _pdf(env / "Автор - Название 2020.pdf", [""] * 8, title="Real Title")
    res = ingest.ingest_file(f)
    assert res["status"] == "deferred_no_text"
    row = _row(res["book_id"])
    assert row["status"] == "deferred_no_text"
    assert row["title"] == "Real Title"
    assert row["year"] == 2020
    assert row["needs_review"] == 1
    facts = json.loads(row["facts_json"])
    assert facts["route"] == "deferred_no_text"
    assert facts["facts"]["sources"]["title"] == "pdf_info"
    assert (env / "library" / res["book_id"] / "source.pdf").exists()
    conn = dbm.connect()
    assert dbm.count_chunks(conn, res["book_id"]) == 0
    conn.close()


def test_deferred_is_skipped_on_second_run(env):
    f = _pdf(env / "a.pdf", [""] * 5)
    first = ingest.ingest_file(f)
    second = ingest.ingest_file(f)
    assert second["status"] == "skipped_deferred"
    assert second["book_id"] == first["book_id"]


def test_dry_run_reports_route_and_writes_nothing(env):
    f = _pdf(env / "a.pdf", [""] * 5)
    plan = ingest.ingest_file(f, dry_run=True)
    assert plan["status"] == "would_defer_no_text"
    assert not (env / "library").exists()
    assert not (env / "kb.sqlite3").exists()


def test_text_pdf_goes_to_normal_pipeline(env, monkeypatch):
    f = _pdf(env / "t.pdf", [LONG] * 6)

    def boom(*a, **k):
        raise ingest.IngestError("sentinel", "дошли до extract", retryable=False)

    monkeypatch.setattr(ingest, "_load_or_extract", boom)
    res = ingest.ingest_file(f)
    assert res["status"] == "failed" and res["error_code"] == "sentinel"
    # строки в books ещё нет (упали до записи), поэтому для плана файл снова «новый»
    assert ingest.ingest_file(f, dry_run=True)["status"] == "would_ingest_new"


def test_broken_file_falls_back_to_old_path(env, monkeypatch):
    f = env / "broken.pdf"
    f.write_bytes(b"not a pdf")

    def boom(*a, **k):
        raise ingest.IngestError("sentinel", "дошли до extract", retryable=False)

    monkeypatch.setattr(ingest, "_load_or_extract", boom)
    assert ingest.ingest_file(f)["error_code"] == "sentinel"


def test_existing_db_gets_new_columns(env):
    old_schema = dbm.SCHEMA.replace(",\n    status_reason TEXT, facts_json TEXT", "")
    assert old_schema != dbm.SCHEMA
    raw = sqlite3.connect(env / "kb.sqlite3")
    raw.executescript(old_schema)
    raw.close()
    c = dbm.connect()
    cols = {r["name"] for r in c.execute("PRAGMA table_info(books)")}
    c.close()
    assert {"status_reason", "facts_json"} <= cols


def test_deferred_not_visible_to_search_filter(env):
    f = _pdf(env / "a.pdf", [""] * 5)
    res = ingest.ingest_file(f)
    conn = dbm.connect()
    ids = [r[0] for r in conn.execute("SELECT book_id FROM books WHERE status = 'indexed'")]
    conn.close()
    assert res["book_id"] not in ids
