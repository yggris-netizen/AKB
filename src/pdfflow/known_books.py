"""Снимок известных книг для сверки дубликатов.

Формат known_books.json (schema 1):
    {"schema": 1, "generated_at": "...", "books": [
        {"book_id": "...", "sha256": "...", "title": "...", "authors": "...",
         "pages": 123, "flags": ["text_defects"]}]}

`pages` и `flags` необязательны. Файл готовит адаптер конкретного проекта,
ядро его только читает.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

SCHEMA = 1

_TOKEN = re.compile(r"[^\W_]+", re.UNICODE)
_STOP = frozenset({"издание", "изд", "edition", "ed", "the", "and", "of", "an", "to", "для", "по", "на", "что", "как"})


def normalize_tokens(text: str) -> frozenset[str]:
    """Слова названия без регистра, ё/е, коротких слов и служебных слов."""
    words = (w.lower().replace("ё", "е") for w in _TOKEN.findall(text or ""))
    return frozenset(w for w in words if len(w) >= 2 and w not in _STOP)


def title_similarity(a: frozenset[str], b: frozenset[str]) -> float:
    """Сходство Жаккара; у слишком коротких названий (меньше двух слов) оно равно 0."""
    if len(a) < 2 or len(b) < 2:
        return 0.0
    return len(a & b) / len(a | b)


@dataclass(frozen=True)
class KnownBook:
    book_id: str
    sha256: str
    title: str
    authors: str
    pages: int | None
    flags: tuple[str, ...]

    @property
    def title_tokens(self) -> frozenset[str]:
        return normalize_tokens(self.title)

    def brief(self) -> dict:
        return {
            "book_id": self.book_id,
            "title": self.title,
            "authors": self.authors,
            "pages": self.pages,
            "flags": list(self.flags),
        }


def load_known_books(path: str | Path) -> list[KnownBook]:
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if data.get("schema") != SCHEMA:
        raise ValueError(f"снимок известных книг: схема {data.get('schema')!r}, ожидалась {SCHEMA}")
    books: list[KnownBook] = []
    for item in data.get("books", []):
        pages = item.get("pages")
        books.append(
            KnownBook(
                book_id=str(item["book_id"]),
                sha256=(item.get("sha256") or "").lower(),
                title=item.get("title") or "",
                authors=item.get("authors") or "",
                pages=int(pages) if pages else None,
                flags=tuple(item.get("flags") or ()),
            )
        )
    return books
