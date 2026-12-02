"""
Модуль унификации и генерации имён файлов и каталогов.
Правила: транслитерация (щ=sch, й/ы=y), раздельные лимиты для автора (30) и названия (80).
"""
import re
import unicodedata
from typing import Dict, Any, List

# Таблица транслитерации (Вариант A: щ=sch, й/ы=y)
CYRILLIC_TO_LATIN = {
    'а': 'a', 'б': 'b', 'в': 'v', 'г': 'g', 'д': 'd', 'е': 'e', 'ё': 'yo', 'ж': 'zh',
    'з': 'z', 'и': 'i', 'й': 'y', 'к': 'k', 'л': 'l', 'м': 'm', 'н': 'n', 'о': 'o',
    'п': 'p', 'р': 'r', 'с': 's', 'т': 't', 'у': 'u', 'ф': 'f', 'х': 'h', 'ц': 'ts',
    'ч': 'ch', 'ш': 'sh', 'щ': 'sch', 'ъ': '', 'ы': 'y', 'ь': '', 'э': 'e', 'ю': 'yu', 'я': 'ya'
}

def _base_slugify(text: str, max_length: int) -> str:
    """Базовая функция слагования с транслитерацией."""
    if not text:
        return "unknown"
    
    text = unicodedata.normalize("NFC", str(text)).lower()
    transliterated = "".join(CYRILLIC_TO_LATIN.get(char, char) for char in text)
    
    # Заменяем всё, что не буквы, цифры или дефис, на дефис
    slug = re.sub(r'[^a-z0-9\-]', '-', transliterated)
    # Схлопываем множественные дефисы
    slug = re.sub(r'-+', '-', slug).strip('-')
    
    return slug[:max_length] if slug else "unknown"

def slugify_author(text: str, max_length: int = 30) -> str:
    """Слаг для имени автора (короткий)."""
    return _base_slugify(text, max_length)

def slugify_title(text: str, max_length: int = 80) -> str:
    """Слаг для названия книги (длинный)."""
    return _base_slugify(text, max_length)

def generate_display_title(book: Dict[str, Any]) -> str:
    """Генерирует читаемое название для интерфейса (кириллица разрешена)."""
    title = book.get("title") or "Без названия"
    edition = book.get("edition")
    volume = book.get("volume")
    
    parts = [str(title)]
    if volume:
        parts.append(f"Том {volume}")
    if edition and str(edition).isdigit() and int(edition) > 1:
        parts.append(f"{edition}-е изд.")
        
    return ". ".join(parts)

def _get_authors_list(book: Dict[str, Any]) -> List[str]:
    """Безопасно извлекает список авторов из строки или списка."""
    authors = book.get("authors") or []
    if isinstance(authors, str):
        return [a.strip() for a in authors.split(",") if a.strip()]
    return [str(a).strip() for a in authors if a]

def normalize_book_dirname(book: Dict[str, Any], hash12: str, current_dirname: str = "") -> str:
    """
    Генерирует стандартизированное имя папки книги.
    Формат: {author_slug}__{title_slug}__{year}__{lang}__{hash12}
    """
    authors = _get_authors_list(book)
    first_author = authors[0] if authors else "unknown-author"
    author_slug = slugify_author(first_author)

    # Умный фолбэк: если title нет в book, пытаемся извлечь его из текущего имени папки
    title = book.get("title")
    if not title and current_dirname:
        title = re.sub(r'_[a-f0-9]{12}$', '', current_dirname).replace("_", " ").strip()

    title_slug = slugify_title(title or "untitled")

    year_val = book.get("year")
    year = str(year_val) if year_val and str(year_val).lower() not in ["unknown", "none", ""] else "xxxx"

    lang_val = book.get("language")
    lang = lang_val if lang_val and str(lang_val).lower() not in ["unknown", "und", ""] else "und"

    basename = f"{author_slug}__{title_slug}__{year}__{lang}__{hash12}"
    
    # Жёсткий лимит на длину имени папки в Windows
    if len(basename) > 175:
        basename = basename[:175].rstrip('-')
        
    return basename

def generate_export_name(book: Dict[str, Any], full_sha256: str) -> str:
    """Генерирует имя файла для экспорта PDF."""
    hash12 = full_sha256[:12] if full_sha256 else "000000000000"
    basename = normalize_book_dirname(book, hash12)
    return f"{basename}.pdf"