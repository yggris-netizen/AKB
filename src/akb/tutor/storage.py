"""Хранилище репетитора: отдельная база data/learning/tutor_notes.sqlite3.

Основная база здесь не открывается и не меняется.
"""
from __future__ import annotations

import os
import sqlite3
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from ..config import DATA_DIR, DB_PATH, resolve_path

DEFAULT_PATH = resolve_path(os.getenv("AKB_TUTOR_DB_PATH")
                            or DATA_DIR / "learning" / "tutor_notes.sqlite3")

SCHEMA = """
CREATE TABLE IF NOT EXISTS page_explanations (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id TEXT NOT NULL, page_num INTEGER NOT NULL, mode TEXT NOT NULL,
    prompt_version TEXT NOT NULL, provider TEXT NOT NULL, model_name TEXT NOT NULL,
    content_md TEXT NOT NULL, created_at TEXT NOT NULL, updated_at TEXT NOT NULL,
    UNIQUE (book_id, page_num, mode, prompt_version)
);
CREATE TABLE IF NOT EXISTS page_qa_history (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    book_id TEXT NOT NULL, page_num INTEGER NOT NULL,
    question TEXT NOT NULL, answer_md TEXT NOT NULL,
    provider TEXT NOT NULL, model_name TEXT NOT NULL, created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_qa_page ON page_qa_history(book_id, page_num);
CREATE TABLE IF NOT EXISTS page_notes (
    book_id TEXT NOT NULL, page_num INTEGER NOT NULL,
    note_md TEXT NOT NULL DEFAULT '', bookmarked INTEGER NOT NULL DEFAULT 0
        CHECK (bookmarked IN (0, 1)),
    updated_at TEXT NOT NULL,
    PRIMARY KEY (book_id, page_num)
);
"""


def _now() -> str:
    return datetime.now().isoformat(timespec="seconds")


class TutorStorage:
    def __init__(self, path: Path = DEFAULT_PATH, main_db: Path = DB_PATH):
        self.path = Path(path)
        if self.path.resolve() == Path(main_db).resolve():
            raise ValueError("База репетитора не может совпадать с основной базой")
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with self._connect() as conn:
            conn.execute("PRAGMA journal_mode=WAL")
            conn.executescript(SCHEMA)

    @contextmanager
    def _connect(self):
        conn = sqlite3.connect(self.path, timeout=15)
        conn.row_factory = sqlite3.Row
        try:
            with conn:  # фиксация или откат
                yield conn
        finally:
            conn.close()

    def _all(self, sql: str, args: tuple = ()) -> list[dict]:
        with self._connect() as conn:
            return [dict(r) for r in conn.execute(sql, args).fetchall()]

    # --- объяснения ---
    def get_explanation(self, book_id: str, page_num: int, mode: str, prompt_version: str):
        rows = self._all(
            "SELECT * FROM page_explanations WHERE book_id=? AND page_num=? AND mode=? "
            "AND prompt_version=?", (book_id, page_num, mode, prompt_version))
        return rows[0] if rows else None

    def save_explanation(self, book_id: str, page_num: int, mode: str, prompt_version: str,
                         provider: str, model_name: str, content_md: str) -> None:
        now = _now()
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO page_explanations (book_id, page_num, mode, prompt_version, "
                "provider, model_name, content_md, created_at, updated_at) "
                "VALUES (?,?,?,?,?,?,?,?,?) "
                "ON CONFLICT (book_id, page_num, mode, prompt_version) DO UPDATE SET "
                "provider=excluded.provider, model_name=excluded.model_name, "
                "content_md=excluded.content_md, updated_at=excluded.updated_at",
                (book_id, page_num, mode, prompt_version, provider, model_name,
                 content_md, now, now))

    def delete_explanation(self, book_id: str, page_num: int, mode: str,
                           prompt_version: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "DELETE FROM page_explanations WHERE book_id=? AND page_num=? AND mode=? "
                "AND prompt_version=?", (book_id, page_num, mode, prompt_version))

    # --- вопросы ---
    def add_qa(self, book_id: str, page_num: int, question: str, answer_md: str,
               provider: str, model_name: str) -> None:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO page_qa_history (book_id, page_num, question, answer_md, "
                "provider, model_name, created_at) VALUES (?,?,?,?,?,?,?)",
                (book_id, page_num, question, answer_md, provider, model_name, _now()))

    def list_qa(self, book_id: str, page_num: int) -> list[dict]:
        return self._all("SELECT * FROM page_qa_history WHERE book_id=? AND page_num=? "
                         "ORDER BY id", (book_id, page_num))

    # --- заметки и закладки ---
    def upsert_page_state(self, book_id: str, page_num: int, note_md: str | None = None,
                          bookmarked: bool | None = None) -> None:
        """None означает «не менять»."""
        flag = None if bookmarked is None else int(bool(bookmarked))
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO page_notes (book_id, page_num, note_md, bookmarked, updated_at) "
                "VALUES (?1, ?2, COALESCE(?3, ''), COALESCE(?4, 0), ?5) "
                "ON CONFLICT (book_id, page_num) DO UPDATE SET "
                "note_md=COALESCE(?3, note_md), bookmarked=COALESCE(?4, bookmarked), "
                "updated_at=?5", (book_id, page_num, note_md, flag, _now()))

    def get_page_state(self, book_id: str, page_num: int) -> dict:
        rows = self._all("SELECT note_md, bookmarked, updated_at FROM page_notes "
                         "WHERE book_id=? AND page_num=?", (book_id, page_num))
        return rows[0] if rows else {"note_md": "", "bookmarked": 0, "updated_at": None}

    def list_marked(self) -> list[dict]:
        """Страницы с закладкой или непустой заметкой."""
        return self._all("SELECT * FROM page_notes WHERE bookmarked=1 OR TRIM(note_md) <> '' "
                         "ORDER BY book_id, page_num")

    def list_explanations(self, book_id: str, page_num: int) -> list[dict]:
        """Сохранённые разборы страницы: по одному, самому свежему, на режим."""
        rows = self._all("SELECT * FROM page_explanations WHERE book_id=? AND page_num=? "
                         "ORDER BY updated_at, id", (book_id, page_num))
        return list({r["mode"]: r for r in rows}.values())

    def list_bookmarks(self, book_id: str | None = None) -> list[dict]:
        where, args = ("AND book_id=?", (book_id,)) if book_id else ("", ())
        return self._all(f"SELECT * FROM page_notes WHERE bookmarked=1 {where} "
                         "ORDER BY book_id, page_num", args)
