import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from akb.chunking import split_text, make_chunks
from akb.config import CHUNK_SIZE, CHUNK_OVERLAP

def test_split_text_short():
    text = "Короткий текст для проверки."
    chunks = split_text(text)
    assert len(chunks) == 1
    assert chunks[0] == text

def test_split_text_long():
    long_paragraph = "Слово " * (CHUNK_SIZE // 6)
    text = f"Начало.\n\n{long_paragraph}\n\nКонец."
    chunks = split_text(text)
    assert len(chunks) > 1
    for chunk in chunks:
        assert len(chunk) <= CHUNK_SIZE + CHUNK_OVERLAP + 50

def test_make_chunks_with_page_markers():
    book_id = "test_book_sha256_123456"
    markdown = "<!-- PAGE 1 -->\n\nЭто текст первой страницы.\n\n<!-- PAGE 2 -->\n\nЭто текст второй страницы.\n\n<!-- PAGE 3 -->\n\nТретья страница."
    chunks = make_chunks(book_id, markdown)
    assert len(chunks) >= 3
    assert chunks[0].book_id == book_id
    assert chunks[0].page_start == 1
    assert chunks[0].page_end == 1
    assert chunks[1].page_start == 2
    assert chunks[1].page_end == 2

def test_make_chunks_generates_valid_ids():
    book_id = "test_book_abc"
    markdown = "<!-- PAGE 1 -->\n\nТекст для генерации ID."
    chunks = make_chunks(book_id, markdown)
    assert len(chunks) == 1
    assert chunks[0].chunk_id.startswith(f"{book_id}:")
    assert len(chunks[0].chunk_id.split(":")[1]) == 12