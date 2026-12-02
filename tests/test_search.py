import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import pytest
from akb import db, search

HITS = [
    {"book_title": "Книга А", "page_start": 10, "page_end": 10},
    {"book_title": "Книга Б", "page_start": 5, "page_end": 6},
]


def test_strip_think_closed_and_unclosed():
    assert search._strip_think("<think>рассуждения</think>Ответ") == "Ответ"
    assert search._strip_think("Начало<think>обрыв без конца") == "Начало"


def test_valid_citation_builds_sources_from_hits():
    out = search.postprocess_answer("<think>x</think>Это метод оптимизации [1].", HITS)
    assert "<think>" not in out
    assert "Источники:" in out
    assert "[1] Книга А, стр. 10" in out


def test_multi_citation_and_page_range():
    out = search.postprocess_answer("Факт [1, 2].", HITS)
    assert "[1] Книга А, стр. 10" in out
    assert "[2] Книга Б, стр. 5-6" in out


def test_urls_and_model_written_pages_removed():
    raw = "Ответ [1]. См. [Грокаем, стр. 139](https://example.com/139) и https://x.org/a"
    out = search.postprocess_answer(raw, HITS)
    assert "example.com" not in out
    assert "x.org" not in out
    assert "139" not in out


def test_invalid_citation_marked_unverified():
    out = search.postprocess_answer("Факт [7].", HITS)
    assert "[7]" not in out
    assert "не подтверждён" in out
    assert "Источники:" not in out


def test_no_answer_phrase_has_no_sources():
    out = search.postprocess_answer("В предоставленных фрагментах нет ответа", HITS)
    assert out.startswith(search.NO_ANSWER)
    assert "Источники" not in out


def test_page_label():
    assert search.page_label(5, 5) == "стр. 5"
    assert search.page_label(5, 6) == "стр. 5-6"
    assert search.page_label(None, None) == "стр. ?"


def test_sanitize_fts_query():
    assert search._sanitize_fts_query("") == ""
    assert search._sanitize_fts_query("?!") == ""
    q = search._sanitize_fts_query('градиентный спуск "x"')
    assert '"градиентный"' in q and " OR " in q


@pytest.fixture
def books_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db, "DB_PATH", tmp_path / "search_test.sqlite3")
    rows = [
        ("a", "indexed", "auto_confirmed", 0),
        ("b", "indexed", "auto_confirmed", 1),
        ("c", "indexed", "manual_confirmed", 1),
        ("d", "failed", "auto_confirmed", 0),
        ("e", "indexed", "draft", 0),
    ]
    with closing(db.connect()) as conn:
        for book_id, status, meta, review in rows:
            db.upsert_book(conn, {
                "book_id": book_id, "title": book_id, "authors": [], "pdf_path": "x.pdf",
                "status": status, "metadata_status": meta, "needs_review": bool(review),
            })


def test_allowed_books_default(books_db, monkeypatch):
    monkeypatch.setattr(search, "INCLUDE_UNREVIEWED", False)
    assert sorted(search.allowed_book_ids()) == ["a", "c"]


def test_allowed_books_include_unreviewed(books_db, monkeypatch):
    monkeypatch.setattr(search, "INCLUDE_UNREVIEWED", True)
    assert sorted(search.allowed_book_ids()) == ["a", "b", "c", "e"]