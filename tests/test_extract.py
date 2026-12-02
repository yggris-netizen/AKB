import sys
from pathlib import Path
import hashlib

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from akb.extract import make_book_id, _is_garbage_char, _assess_quality

def test_make_book_id_consistency():
    """Тест: make_book_id должен возвращать одинаковый ID для одного и того же пути."""
    pdf_path = Path("test_book.pdf")
    # Создаем временный файл для теста
    pdf_path.write_bytes(b"dummy pdf content")
    
    id1 = make_book_id(pdf_path)
    id2 = make_book_id(pdf_path)
    
    assert id1 == id2, "ID должен быть одинаковым для одного файла"
    assert id1.startswith("test_book_"), "ID должен начинаться с имени файла"
    
    # Хэш находится после последнего подчеркивания
    hash_part = id1.split("_")[-1]
    assert len(hash_part) == 12, f"Хэш в ID должен быть длиной 12 символов, получено: {len(hash_part)}"
    
    # Очистка
    pdf_path.unlink()

def test_is_garbage_char_detects_bad_unicode():
    """Тест: _is_garbage_char должен определять мусорные символы."""
    assert _is_garbage_char("\ufffd") is True  # U+FFFD (Replacement Character)
    assert _is_garbage_char("\u0300") is True  # U+0300 (Combining Grave Accent)
    
    assert _is_garbage_char("А") is False
    assert _is_garbage_char("A") is False
    assert _is_garbage_char("1") is False
    assert _is_garbage_char(" ") is False

def test_assess_quality_clean_text():
    """Тест: _assess_quality должен признавать чистый текст чистым."""
    clean_text = "Это хороший, чистый текст на русском языке. " * 10
    result = _assess_quality(clean_text, pages_total=1)
    
    assert result["is_clean"] is True
    assert result["garbage_ratio"] == 0.0
    assert result["total_chars"] > 0

def test_assess_quality_garbage_text():
    """Тест: _assess_quality должен определять текст с высоким процентом мусора."""
    garbage_chars = "\ufffd\u0300" * 10
    clean_chars = "А" * 20
    mixed_text = garbage_chars + clean_chars
    
    result = _assess_quality(mixed_text, pages_total=1)
    
    assert result["is_clean"] is False
    assert result["garbage_ratio"] > 0.20