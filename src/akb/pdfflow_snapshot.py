"""Адаптер pdfflow: снимок известных книг из основной базы.

Базу открывает только на чтение (`mode=ro`). Результат читает pdfflow
(`Config.known_books_file`, формат описан в `pdfflow/known_books.py`).
"""

from __future__ import annotations

import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote

SCHEMA = 1


def _connect_readonly(db_path: str | Path) -> sqlite3.Connection:
    uri = "file:" + quote(Path(db_path).resolve().as_posix(), safe="/:") + "?mode=ro"
    return sqlite3.connect(uri, uri=True)


def build_snapshot(db_path: str | Path) -> dict:
    con = _connect_readonly(db_path)
    try:
        rows = con.execute("SELECT book_id, title, authors, sha256, quality_status FROM books").fetchall()
        try:
            pages = {book_id: count for book_id, count in con.execute("SELECT book_id, MAX(page_end) FROM chunks GROUP BY book_id")}
        except sqlite3.Error:  # нет таблицы pages или другая схема: число страниц неизвестно
            pages = {}
    finally:
        con.close()

    books = []
    for book_id, title, authors, sha256, quality_status in rows:
        books.append(
            {
                "book_id": book_id,
                "sha256": sha256 or "",
                "title": title or "",
                "authors": authors or "",
                "pages": pages.get(book_id),
                "flags": [quality_status] if quality_status else [],
            }
        )
    return {
        "schema": SCHEMA,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "books": books,
    }
