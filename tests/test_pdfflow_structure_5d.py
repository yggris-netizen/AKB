"""Шаг 5d: подробное текстовое оглавление против закладок глав не даёт ложного toc:mismatch."""
import glob
from pathlib import Path

import pytest

from pdfflow import structure_extract as se


def _entries(n, step=10):
    return [{"level": 1, "title": f"Chapter number {i}", "page": 10 + i * step} for i in range(n)]


def test_compare_from_short_list_agrees():
    bookmarks = _entries(10)
    detailed = bookmarks + [{"level": 2, "title": f"Section {i}", "page": 11 + i} for i in range(90)]
    cmp = se.compare_toc(bookmarks, detailed)
    assert cmp["matched"] == 10 and cmp["pages_ok"] == 10


def test_compare_from_long_list_is_low():
    """Так считалось раньше: 10 из 100, то есть ложное расхождение."""
    bookmarks = _entries(10)
    detailed = bookmarks + [{"level": 2, "title": f"Section {i}", "page": 11 + i} for i in range(90)]
    cmp = se.compare_toc(detailed, bookmarks)
    assert cmp["matched"] / cmp["total"] < 0.5


def test_real_book_8736_no_mismatch():
    found = glob.glob(str(Path("data/library") / "pdf_8736b95a*" / "source.pdf"))
    if not found:
        pytest.skip("нет книги в data/library")
    result = se.extract_structure(found[0])
    assert result["toc"]["agree"] is True
    assert "toc:mismatch" not in result["review_reasons"]
