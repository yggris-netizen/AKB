"""Логика страницы обучения. Основная база открывается только на чтение.

Прогресс хранится отдельно: data/learning/progress.json.
"""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from akb.learning import (  # noqa: F401  (общий код прогресса, имена остаются доступными)
    GRADES, apply_changes, lesson_state, load_progress, pages_of, report, save_progress,
    set_read, summary, update,
)


def load_program(path: Path) -> dict:
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))


def find_pdf(db_path: Path, root: Path, sha_prefix: str):
    """Путь к PDF книги или None."""
    uri = Path(db_path).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        row = conn.execute("SELECT pdf_path FROM books WHERE sha256 LIKE ?",
                           (sha_prefix + "%",)).fetchone()
    if not row or not row[0]:
        return None
    path = Path(root) / row[0]
    return path if path.is_file() else None


def load_settings(path: Path) -> dict:
    """Настройки интерфейса. Испорченный файл не мешает работе: берём умолчания."""
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def save_setting(path: Path, name: str, value) -> None:
    path = Path(path)
    settings = load_settings(path)
    if settings.get(name) == value:
        return
    settings[name] = value
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(settings, ensure_ascii=False, indent=1), encoding="utf-8")
    os.replace(tmp, path)


def pick(value, allowed, default):
    """Сохранённое значение, если оно всё ещё допустимо."""
    return value if value in allowed else default


def clamp(value, low: int, high: int, default: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return default
    return int(min(max(value, low), high))


def append_text(old: str, new: str) -> str:
    old, new = old.rstrip(), new.strip()
    return f"{old} {new}".strip() if new else old
