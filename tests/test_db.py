import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

import pytest
from akb import db

@pytest.fixture
def temp_db(tmp_path, monkeypatch):
    """Фикстура: создаёт временную БД в tmp_path и подменяет DB_PATH."""
    test_db_path = tmp_path / "test_knowledge_base.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", test_db_path)
    with db.connect() as conn:
        yield conn

def test_upsert_book_insert(temp_db):
    """Тест: upsert_book должен вставлять новую книгу."""
    book = {
        "book_id": "test_book_001",
        "title": "Test Book",
        "authors": ["Author A"],
        "year": 2024,
        "language": "ru",
        "topics": ["test"],
        "level": "beginner",
        "book_type": "textbook",
        "confidence": 0.95,
        "needs_review": False,
        "pdf_path": "/tmp/test.pdf",
        "markdown_path": "/tmp/test.md",
        "json_path": "/tmp/test.json",
        "status": "clean",
    }
    db.upsert_book(temp_db, book)
    
    row = temp_db.execute("SELECT * FROM books WHERE book_id = ?", ("test_book_001",)).fetchone()
    assert row is not None
    assert row["title"] == "Test Book"
    assert row["authors"] == "Author A"
    assert row["confidence"] == 0.95

def test_upsert_book_update(temp_db):
    """Тест: upsert_book должен обновлять существующую книгу."""
    book_v1 = {
        "book_id": "test_book_002",
        "title": "Old Title",
        "authors": [],
        "year": 2020,
        "language": "en",
        "topics": [],
        "level": "unknown",
        "book_type": "unknown",
        "confidence": 0.5,
        "needs_review": True,
        "pdf_path": "/tmp/old.pdf",
        "markdown_path": "/tmp/old.md",
        "json_path": "/tmp/old.json",
        "status": "new",
    }
    db.upsert_book(temp_db, book_v1)
    
    book_v2 = book_v1.copy()
    book_v2["title"] = "New Title"
    book_v2["confidence"] = 0.99
    book_v2["status"] = "clean"
    db.upsert_book(temp_db, book_v2)
    
    row = temp_db.execute("SELECT * FROM books WHERE book_id = ?", ("test_book_002",)).fetchone()
    assert row["title"] == "New Title"
    assert row["confidence"] == 0.99
    assert row["status"] == "clean"

def test_insert_chunks(temp_db):
    """Тест: insert_chunks должен вставлять чанки в основную таблицу и FTS5."""
    # Сначала создаём книгу
    book = {
        "book_id": "test_book_003",
        "title": "Chunks Test",
        "authors": [],
        "year": 2024,
        "language": "ru",
        "topics": [],
        "level": "unknown",
        "book_type": "unknown",
        "confidence": 1.0,
        "needs_review": False,
        "pdf_path": "/tmp/chunks.pdf",
        "markdown_path": "/tmp/chunks.md",
        "json_path": "/tmp/chunks.json",
        "status": "clean",
    }
    db.upsert_book(temp_db, book)
    
    # Вставляем чанки
    chunks = [
        {"chunk_id": "test_book_003:abc123", "book_id": "test_book_003", "text": "Первый тестовый чанк про градиентный спуск.", "page_start": 1, "page_end": 1, "chapter": None, "section": None},
        {"chunk_id": "test_book_003:def456", "book_id": "test_book_003", "text": "Второй тестовый чанк про нейронные сети.", "page_start": 2, "page_end": 2, "chapter": None, "section": None},
    ]
    db.insert_chunks(temp_db, chunks)
    
    # Проверяем основную таблицу
    count = temp_db.execute("SELECT count(*) FROM chunks WHERE book_id = ?", ("test_book_003",)).fetchone()[0]
    assert count == 2
    
    # Проверяем FTS5-индекс
    fts_count = temp_db.execute("SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH ?", ("градиентный",)).fetchone()[0]
    assert fts_count == 1

def test_idempotency(temp_db):
    """Тест: повторная вставка тех же чанков не создаёт дубликаты."""
    book = {
        "book_id": "test_book_004",
        "title": "Idempotency Test",
        "authors": [],
        "year": 2024,
        "language": "ru",
        "topics": [],
        "level": "unknown",
        "book_type": "unknown",
        "confidence": 1.0,
        "needs_review": False,
        "pdf_path": "/tmp/idem.pdf",
        "markdown_path": "/tmp/idem.md",
        "json_path": "/tmp/idem.json",
        "status": "clean",
    }
    db.upsert_book(temp_db, book)
    
    chunks = [
        {"chunk_id": "test_book_004:xyz789", "book_id": "test_book_004", "text": "Идемпотентный чанк.", "page_start": 1, "page_end": 1, "chapter": None, "section": None},
    ]
    
    # Вставляем дважды
    db.insert_chunks(temp_db, chunks)
    db.insert_chunks(temp_db, chunks)
    
    # Должен остаться только 1 чанк (не 2)
    count = temp_db.execute("SELECT count(*) FROM chunks WHERE chunk_id = ?", ("test_book_004:xyz789",)).fetchone()[0]
    assert count == 1