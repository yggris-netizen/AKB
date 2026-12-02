import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import pytest
from akb import cli, search
from akb import db as dbm


@pytest.fixture
def files(tmp_path):
    out = {}
    for key, name in (("pdf", "p.pdf"), ("md", "b.md"), ("js", "b.json")):
        f = tmp_path / name
        f.write_text("x")
        out[key] = f
    return out


@pytest.fixture
def conn(tmp_path, monkeypatch, files):
    monkeypatch.setattr(dbm, "DB_PATH", tmp_path / "r.sqlite3")
    c = dbm.connect()
    dbm.upsert_book(c, {"book_id": "b1", "title": "T", "pdf_path": str(files["pdf"]),
                        "markdown_path": str(files["md"]), "json_path": str(files["js"]),
                        "status": "indexed"})
    dbm.insert_chunks(c, [
        {"chunk_id": "b1:aa", "book_id": "b1", "text": "один", "page_start": 1, "page_end": 1},
        {"chunk_id": "b1:bb", "book_id": "b1", "text": "два", "page_start": 2, "page_end": 2},
    ])
    yield c
    c.close()


def _codes(findings, level=None):
    return {code for lvl, code, _ in findings if level is None or lvl == level}


def test_reconcile_clean(conn):
    f = cli.collect_findings(conn, chroma_ids={"b1:aa", "b1:bb"})
    assert _codes(f, "FAIL") == set()


def test_reconcile_missing_file(conn, files):
    files["md"].unlink()
    assert "missing_file" in _codes(cli.collect_findings(conn), "FAIL")


def test_reconcile_indexed_without_chunks(conn):
    conn.execute("DELETE FROM chunks")
    conn.commit()
    assert "indexed_without_chunks" in _codes(cli.collect_findings(conn), "FAIL")


def test_reconcile_fts_duplicates(conn):
    conn.execute("INSERT INTO chunks_fts (chunk_id, book_id, text) VALUES ('b1:aa', 'b1', 'один')")
    conn.commit()
    assert "fts_duplicates" in _codes(cli.collect_findings(conn), "FAIL")


def test_reconcile_chroma_missing(conn):
    f = cli.collect_findings(conn, chroma_ids={"b1:aa"})
    assert "chroma_missing" in _codes(f, "FAIL")


def test_reconcile_chroma_extra_is_warning(conn):
    f = cli.collect_findings(conn, chroma_ids={"b1:aa", "b1:bb", "b1:zz"})
    assert "chroma_extra" in _codes(f, "WARN")
    assert _codes(f, "FAIL") == set()


def test_answer_survives_model_failure(monkeypatch):
    def boom(**_kw):
        raise ConnectionError("Ollama не запущен")

    monkeypatch.setattr(search, "chat", boom)
    hits = [{"book_title": "К", "page_start": 1, "page_end": 1, "text": "т"}]
    assert "недоступна" in search.answer_from_hits("вопрос", hits)