import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import pytest
from akb import db as dbm
from akb import ingest
from akb.models import BookMeta

PAGES = "<!-- PAGE 1 -->\n\nПервая страница текста.\n\n<!-- PAGE 2 -->\n\nВторая страница текста."


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.setattr(dbm, "DB_PATH", tmp_path / "kb.sqlite3")
    lib, inbox = tmp_path / "library", tmp_path / "inbox"
    inbox.mkdir()
    monkeypatch.setattr(ingest, "LIBRARY_DIR", lib)
    monkeypatch.setattr(ingest, "INBOX_DIR", inbox)
    monkeypatch.setattr(ingest, "LOCK_PATH", tmp_path / ".ingest.lock")

    st = {"extract": 0, "enrich": 0, "index": 0, "fail_index": False,
          "empty": False, "sqlite_chunks_at_index": None, "indexed": {}}

    def fake_extract(pdf, book_id=None):
        st["extract"] += 1
        d = lib / book_id
        d.mkdir(parents=True, exist_ok=True)
        md = "<!-- PAGE 1 -->\n\n" if st["empty"] else PAGES
        (d / "book.md").write_text(md, encoding="utf-8")
        (d / "book.json").write_text(json.dumps({"method": "pymupdf"}), encoding="utf-8")
        return {"markdown": md, "markdown_path": str(d / "book.md"), "json_path": str(d / "book.json")}

    def fake_enrich(book_id, markdown):
        st["enrich"] += 1
        return BookMeta(title="Тестовая книга", authors=["Автор"], confidence=0.9)

    def fake_index(book_id, chunks):
        st["index"] += 1
        with closing(dbm.connect()) as c:
            st["sqlite_chunks_at_index"] = dbm.count_chunks(c, book_id)
        if st["fail_index"]:
            raise RuntimeError("Chroma недоступна")
        st["indexed"][book_id] = {c.chunk_id for c in chunks}

    monkeypatch.setattr(ingest, "extract_pdf", fake_extract)
    monkeypatch.setattr(ingest, "enrich_book", fake_enrich)
    monkeypatch.setattr(ingest, "index_book", fake_index)
    monkeypatch.setattr(ingest, "_chroma_count", lambda bid: len(st["indexed"].get(bid, ())))
    return {"tmp": tmp_path, "inbox": inbox, "lib": lib, "st": st}


def _pdf(folder, name, payload=b"%PDF-1.4 fake-one"):
    p = folder / name
    p.write_bytes(payload)
    return p


def _count(sql, params=()):
    with closing(dbm.connect()) as c:
        return c.execute(sql, params).fetchone()[0]


# ---------------- защита ручных правок и дублей на уровне БД

def test_manual_confirmed_fields_are_protected(tmp_path, monkeypatch):
    monkeypatch.setattr(dbm, "DB_PATH", tmp_path / "p.sqlite3")
    with closing(dbm.connect()) as conn:
        dbm.upsert_book(conn, {"book_id": "m1", "title": "Ручное название", "authors": ["Иванов"],
                               "year": 2020, "pdf_path": "x.pdf", "metadata_status": "manual_confirmed",
                               "needs_review": True, "status": "indexed"})
        dbm.upsert_book(conn, {"book_id": "m1", "title": "Автоматика", "authors": ["Другой"],
                               "year": 1999, "pdf_path": "y.pdf", "metadata_status": "auto_confirmed",
                               "needs_review": False, "status": "stored"})
        row = conn.execute("SELECT * FROM books WHERE book_id='m1'").fetchone()
    assert row["title"] == "Ручное название"
    assert row["authors"] == "Иванов"
    assert row["year"] == 2020
    assert row["needs_review"] == 1
    assert row["metadata_status"] == "manual_confirmed"
    assert row["pdf_path"] == "y.pdf" and row["status"] == "stored"


def test_unique_sha256_enforced(tmp_path, monkeypatch):
    monkeypatch.setattr(dbm, "DB_PATH", tmp_path / "u.sqlite3")
    with closing(dbm.connect()) as conn:
        dbm.upsert_book(conn, {"book_id": "a", "title": "A", "pdf_path": "a.pdf", "sha256": "abc"})
        with pytest.raises(sqlite3.IntegrityError):
            dbm.upsert_book(conn, {"book_id": "b", "title": "B", "pdf_path": "b.pdf", "sha256": "abc"})


# ---------------- импорт

def test_same_file_under_other_name_is_skipped(env):
    a = _pdf(env["inbox"], "a.pdf")
    b = _pdf(env["inbox"], "копия другого имени.pdf")
    r1, r2 = ingest.ingest_file(a), ingest.ingest_file(b)
    assert r1["status"] == "indexed" and r1["book_id"].startswith("pdf_")
    assert r2["status"] == "skipped_known" and r2["book_id"] == r1["book_id"]
    assert env["st"]["extract"] == 1 and env["st"]["enrich"] == 1
    assert _count("SELECT COUNT(*) FROM books") == 1


def test_resume_after_index_failure_does_not_repeat_earlier_stages(env):
    a = _pdf(env["inbox"], "a.pdf")
    env["st"]["fail_index"] = True
    r1 = ingest.ingest_file(a)
    assert r1["status"] == "failed" and r1["stage"] == "index" and r1["error_code"] == "index_error"
    assert _count("SELECT status FROM books") is not None
    assert _count("SELECT COUNT(*) FROM books WHERE status = 'failed'") == 1
    assert _count("SELECT COUNT(*) FROM chunks") > 0

    env["st"]["fail_index"] = False
    r2 = ingest.ingest_file(a)
    assert r2["status"] == "indexed"
    assert env["st"]["extract"] == 1 and env["st"]["enrich"] == 1
    assert _count("SELECT COUNT(*) FROM books WHERE status = 'indexed'") == 1
    assert _count("SELECT MAX(attempts) FROM ingest_jobs") == 2


def test_sqlite_is_written_before_chroma(env):
    ingest.ingest_file(_pdf(env["inbox"], "a.pdf"))
    assert env["st"]["sqlite_chunks_at_index"] > 0


def test_existing_library_file_is_never_overwritten(env):
    a = _pdf(env["inbox"], "a.pdf")
    sha = ingest.sha256_file(a)
    target = env["lib"] / f"pdf_{sha}" / "source.pdf"
    target.parent.mkdir(parents=True)
    target.write_bytes(b"CHUZHOY FAYL")
    res = ingest.ingest_file(a)
    assert res["status"] == "failed" and res["error_code"] == "overwrite_protected"
    assert target.read_bytes() == b"CHUZHOY FAYL"
    assert env["st"]["extract"] == 0


def test_dry_run_changes_nothing(env):
    a = _pdf(env["inbox"], "a.pdf")
    r = ingest.ingest_file(a, dry_run=True)
    assert r["status"] == "would_ingest_new"
    assert not dbm.DB_PATH.exists() and not env["lib"].exists()

    ingest.ingest_file(a)
    jobs = _count("SELECT COUNT(*) FROM ingest_jobs")
    r2 = ingest.ingest_file(a, dry_run=True)
    assert r2["status"] == "would_skip_known"
    assert _count("SELECT COUNT(*) FROM ingest_jobs") == jobs
    assert env["st"]["extract"] == 1


def test_lock_is_exclusive_and_released(env):
    with ingest.ingest_lock():
        with pytest.raises(ingest.IngestLocked):
            with ingest.ingest_lock():
                pass
    assert not ingest.LOCK_PATH.exists()


def test_empty_text_is_reported_not_indexed(env):
    env["st"]["empty"] = True
    res = ingest.ingest_file(_pdf(env["inbox"], "scan.pdf"))
    assert res["status"] == "failed" and res["error_code"] == "empty_text"
    assert env["st"]["index"] == 0


def test_archive_moves_known_file_when_library_copy_exists(env):
    a = _pdf(env["inbox"], "a.pdf")
    ingest.run_batch([a], log=lambda *_: None)
    assert a.exists()
    res = ingest.run_batch([a], archive=True, log=lambda *_: None)
    assert res[0]["status"] == "skipped_known"
    assert not a.exists()
    assert (env["tmp"] / "inbox_archive" / "a.pdf").exists()