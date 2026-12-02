import json
import sqlite3
import sys
from pathlib import Path

import pymupdf
import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import make_demo_data  # noqa: E402


@pytest.fixture(scope="module")
def demo(tmp_path_factory):
    dest = tmp_path_factory.mktemp("demo") / "demo_data"
    return dest, make_demo_data.build(dest)


def test_books_pdfs_and_index(demo):
    dest, result = demo
    english = [b for b in result["books"] if b["language"] == "en"]
    assert len(english) == 2
    if make_demo_data.find_font():
        assert len(result["books"]) == 4 and not result["skipped"]
    conn = sqlite3.connect(result["db"])
    conn.row_factory = sqlite3.Row
    for book in result["books"]:
        row = conn.execute("SELECT * FROM books WHERE book_id = ?", (book["book_id"],)).fetchone()
        assert row["status"] == "indexed" and row["metadata_status"] == "manual_confirmed"
        with pymupdf.open(row["pdf_path"]) as pdf:
            assert pdf.page_count == book["pages"]
            assert [e[2] for e in pdf.get_toc()] == list(range(2, book["pages"] + 1))
            assert "\n" in pdf[1].get_text() and len(pdf[1].get_text()) > 400
        chunks = conn.execute("SELECT COUNT(*) FROM chunks WHERE book_id = ?", (book["book_id"],)).fetchone()[0]
        assert chunks == book["pages"] - 1
    hit = conn.execute("SELECT c.page_start FROM chunks_fts f JOIN chunks c ON c.chunk_id = f.chunk_id "
                       "WHERE chunks_fts MATCH 'hyperparameter'").fetchall()
    assert hit and all(r[0] >= 2 for r in hit)


def test_program_points_at_existing_pages(demo):
    dest, result = demo
    program = json.loads(result["program"].read_text(encoding="utf-8"))
    pages = {}
    conn = sqlite3.connect(result["db"])
    for code, (sha, title) in program["books"].items():
        row = conn.execute("SELECT book_id FROM books WHERE sha256 = ?", (sha,)).fetchone()
        if row:
            pages[code] = next(b["pages"] for b in result["books"] if b["book_id"] == row[0])
    assert {"G", "Q"} <= set(pages)
    for lesson in program["lessons"]:
        assert lesson["questions"], lesson["id"]
        for reading in lesson["readings"]:
            if reading["book"] in pages:
                assert 2 <= reading["from"] <= reading["to"] <= pages[reading["book"]], (lesson["id"], reading)


def test_rebuild_needs_force(demo, tmp_path):
    dest, _ = demo
    with pytest.raises(FileExistsError):
        make_demo_data.build(dest)
    again = make_demo_data.build(tmp_path / "other", force=True)
    assert again["db"].exists()


def test_parse_book_sections():
    book = make_demo_data.parse_book(ROOT / "demo" / "books" / "gradient-descent.md")
    assert book["language"] == "en" and len(book["sections"]) == 5
    assert book["sections"][0]["title"] == "What a loss function measures"
    assert all(len(s["text"]) > 800 for s in book["sections"])
