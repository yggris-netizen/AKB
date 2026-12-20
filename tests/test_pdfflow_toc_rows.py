"""Оглавление с номерами отдельными блоками (шаг 5c)."""
import glob
import os
from pathlib import Path

import pymupdf
import pytest

from pdfflow import structure_extract as se
from pdfflow.toc_rows import toc_rows

BODY = [("Introduction", 9), ("Chapter 1. Basics", 11), ("1.1. First steps", 13), ("1.2. More steps", 19),
        ("Chapter 2. Models", 23), ("2.1. Linear", 28), ("2.2. Trees", 30), ("Index", 175)]


def _page(doc, heading=None, rows=(), numbers_separate=True, header_number=None):
    page = doc.new_page()
    y = 60
    if heading:
        page.insert_text((72, y), heading, fontsize=14)
        if header_number:
            page.insert_text((500, y), str(header_number), fontsize=10)
        y += 30
    for title, number in rows:
        page.insert_text((72, y), title, fontsize=10)
        # отдельный вызов: номер попадает в другой блок
        page.insert_text((500, y), str(number), fontsize=10)
        y += 18
    return page


def _doc_with(pages_spec):
    doc = pymupdf.open()
    for spec in pages_spec:
        _page(doc, **spec)
    return doc


def test_toc_rows_joins_title_and_number():
    doc = _doc_with([dict(heading="Contents", rows=BODY)])
    rows = toc_rows(doc[0])
    assert any(r.startswith("Introduction") and r.endswith("9") for r in rows)
    assert not any(r.lower().startswith("contents") for r in rows)


def test_running_header_with_number_is_dropped():
    doc = _doc_with([dict(heading="Contents", header_number=7, rows=BODY)])
    assert all("Contents" not in r for r in toc_rows(doc[0]))


def test_find_text_toc_separate_number_blocks():
    doc = _doc_with([dict(), dict(heading="Contents", rows=BODY), dict(rows=BODY[:4])])
    pages = se._read_pages(doc)
    entries, toc_pages = se._find_text_toc(pages)
    assert len(entries) >= 6
    assert entries[0]["printed"] == 9
    assert toc_pages[0] == 1


def test_short_and_full_toc_prefers_full():
    short = [("Chapter 1. Basics", 11), ("Chapter 2. Models", 23), ("Chapter 3. Trees", 90),
             ("Chapter 4. Nets", 150), ("Index", 463)]
    full = [("Introduction", 9), ("1.1. First steps", 13), ("1.2. More steps", 19), ("1.3. Rest", 21),
            ("2.1. Linear", 28), ("2.2. Trees", 30), ("2.3. Nets", 40), ("Index", 463)]
    doc = _doc_with([dict(), dict(heading="Contents", rows=short),
                     dict(heading="Contents", header_number=7, rows=full)])
    entries, toc_pages = se._find_text_toc(se._read_pages(doc))
    assert len(entries) == len(full)
    assert entries[0]["title"].startswith("Introduction")
    assert toc_pages == [1, 2]


def test_split_runs_ignores_single_outlier():
    entries = [{"title": str(i), "printed": p, "level": 1} for i, p in enumerate([10, 20, 5, 30, 40])]
    assert len(se._split_runs(entries)) == 1


def test_split_runs_splits_on_reset():
    entries = [{"title": str(i), "printed": p, "level": 1} for i, p in enumerate([10, 200, 400, 11, 30, 60])]
    runs = se._split_runs(entries)
    assert [len(r) for r in runs] == [3, 3]


_BASE = Path("data/library")
_REAL = {
    "ec7ee82c5967": 120,
    "pdf_a89cfed11c88": 60,
    "pdf_bbd8b1b5b4f9": 60,
    "pdf_c76c60b1681d": 80,
    "pdf_cc043c2c5071": 100,
}


@pytest.mark.parametrize("prefix,minimum", sorted(_REAL.items()))
def test_real_books_toc_recovered(prefix, minimum):
    found = glob.glob(str(_BASE / f"*{prefix}*" / "source.pdf"))
    if not found:
        pytest.skip("нет книги в data/library")
    with pymupdf.open(found[0]) as doc:
        pages = se._read_pages(doc)
    entries, toc_pages = se._find_text_toc(pages)
    assert len(entries) >= minimum
    printed = [e["printed"] for e in entries]
    assert printed == sorted(printed)
