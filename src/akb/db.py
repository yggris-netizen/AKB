import json
import sqlite3
from pathlib import Path

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS books (
    book_id TEXT PRIMARY KEY, title TEXT, authors TEXT, year INTEGER,
    language TEXT, topics TEXT, level TEXT, book_type TEXT, confidence REAL,
    needs_review INTEGER DEFAULT 0, pdf_path TEXT, markdown_path TEXT,
    json_path TEXT, status TEXT DEFAULT 'new', created_at TEXT DEFAULT CURRENT_TIMESTAMP,
    updated_at TEXT DEFAULT CURRENT_TIMESTAMP,
    sha256 TEXT, isbn TEXT, metadata_status TEXT DEFAULT 'draft',
    status_reason TEXT, facts_json TEXT
);

-- Последняя линия защиты от дублей: один sha256 = одна книга.
CREATE UNIQUE INDEX IF NOT EXISTS ux_books_sha256
    ON books(sha256) WHERE sha256 IS NOT NULL AND sha256 <> '';

CREATE TABLE IF NOT EXISTS chunks (
    chunk_id TEXT PRIMARY KEY, book_id TEXT, text TEXT, page_start INTEGER,
    page_end INTEGER, chapter TEXT, section TEXT,
    FOREIGN KEY(book_id) REFERENCES books(book_id)
);

-- Автономная FTS5-таблица (как в рабочей БД): без external content.
CREATE VIRTUAL TABLE IF NOT EXISTS chunks_fts USING fts5(
    chunk_id UNINDEXED,
    book_id UNINDEXED,
    text,
    tokenize = "unicode61 remove_diacritics 2"
);

CREATE INDEX IF NOT EXISTS idx_chunks_book ON chunks(book_id);

-- Журнал стадий импорта.
CREATE TABLE IF NOT EXISTS ingest_jobs (
    job_id INTEGER PRIMARY KEY AUTOINCREMENT,
    sha256 TEXT NOT NULL,
    book_id TEXT,
    source_path TEXT,
    stage TEXT,
    status TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 1,
    error_code TEXT,
    error_message TEXT,
    retryable INTEGER,
    started_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_sha ON ingest_jobs(sha256);
CREATE INDEX IF NOT EXISTS idx_jobs_status ON ingest_jobs(status, stage);
"""

# Поля, которые автоматика не вправе менять у книги со статусом manual_confirmed.
_MANUAL_PROTECTED = (
    "title", "authors", "year", "language", "topics",
    "level", "book_type", "confidence", "needs_review",
)
_PROTECTED_SQL = ",\n            ".join(
    f"{c}=CASE WHEN books.metadata_status = 'manual_confirmed' "
    f"THEN books.{c} ELSE excluded.{c} END"
    for c in _MANUAL_PROTECTED
)

_UPSERT_SQL = f"""
    INSERT INTO books (
        book_id, title, authors, year, language, topics, level, book_type,
        confidence, needs_review, pdf_path, markdown_path, json_path, status,
        sha256, isbn, metadata_status
    )
    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(book_id) DO UPDATE SET
        {_PROTECTED_SQL},
        pdf_path=excluded.pdf_path,
        markdown_path=excluded.markdown_path,
        json_path=excluded.json_path,
        status=excluded.status,
        updated_at=CURRENT_TIMESTAMP,
        sha256=COALESCE(excluded.sha256, books.sha256),
        isbn=COALESCE(excluded.isbn, books.isbn),
        metadata_status=CASE
            WHEN books.metadata_status = 'manual_confirmed' THEN books.metadata_status
            ELSE COALESCE(excluded.metadata_status, books.metadata_status)
        END
"""


# Колонки, добавленные после первого выпуска схемы (для уже существующих БД).
_ADDED_COLUMNS = (("status_reason", "TEXT"), ("facts_json", "TEXT"))


def _ensure_columns(conn: sqlite3.Connection) -> None:
    have = {r["name"] for r in conn.execute("PRAGMA table_info(books)")}
    for name, ddl in _ADDED_COLUMNS:
        if name not in have:
            conn.execute(f"ALTER TABLE books ADD COLUMN {name} {ddl}")
    conn.commit()


def connect() -> sqlite3.Connection:
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    conn.executescript(SCHEMA)
    _ensure_columns(conn)
    return conn


def connect_readonly(path: Path | None = None) -> sqlite3.Connection:
    """Соединение только для чтения: схему не создаёт и ничего не меняет."""
    uri = Path(path or DB_PATH).resolve().as_uri() + "?mode=ro"
    conn = sqlite3.connect(uri, uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def upsert_book(conn: sqlite3.Connection, book: dict) -> None:
    """
    Вставляет или обновляет книгу.
    - sha256/isbn: при обновлении сохраняется старое значение, если пришёл None.
    - manual_confirmed: статус и поля из _MANUAL_PROTECTED автоматикой не меняются.
    """
    conn.execute(_UPSERT_SQL, (
        book["book_id"],
        book["title"],
        ", ".join(book.get("authors", []) or []),
        book.get("year"),
        book.get("language", "unknown"),
        ", ".join(book.get("topics", []) or []),
        book.get("level", "unknown"),
        book.get("book_type", "unknown"),
        book.get("confidence", 0),
        int(book.get("needs_review", False)),
        book["pdf_path"],
        book.get("markdown_path"),
        book.get("json_path"),
        book.get("status", "new"),
        book.get("sha256"),
        book.get("isbn"),
        book.get("metadata_status", "draft"),
    ))
    conn.commit()


def register_unprocessed(conn: sqlite3.Connection, book_id: str, sha256: str,
                         pdf_path: str, status: str, reason: str, decision: dict) -> None:
    """Регистрирует PDF, который не идёт в индекс (нет текста / нужна проверка).

    Чанков не создаёт, markdown не трогает. Поиск такие книги не видит:
    он берёт только status='indexed'. Факты из PDF сохраняются в facts_json
    вместе с источником каждого факта (поле facts.sources).
    """
    facts = (decision or {}).get("facts") or {}
    title = facts.get("title") or facts.get("title_guess") or Path(pdf_path).stem
    author = facts.get("author") or facts.get("author_guess")
    year = None
    raw_year = facts.get("year") or ""
    if str(raw_year).isdigit():
        year = int(raw_year)
    isbns = facts.get("isbn_candidates") or []
    upsert_book(conn, {
        "book_id": book_id,
        "title": title,
        "authors": [author] if author else [],
        "year": year,
        "pdf_path": pdf_path,
        "status": status,
        "sha256": sha256,
        "isbn": isbns[0] if isbns else None,
        "needs_review": True,
        "metadata_status": "draft",
    })
    conn.execute(
        "UPDATE books SET status_reason = ?, facts_json = ? WHERE book_id = ?",
        (reason, json.dumps(decision, ensure_ascii=False), book_id),
    )
    conn.commit()


def find_book_by_sha(conn: sqlite3.Connection, sha256: str):
    return conn.execute(
        "SELECT book_id, status, title, metadata_status FROM books WHERE sha256 = ?",
        (sha256,),
    ).fetchone()


def count_chunks(conn: sqlite3.Connection, book_id: str) -> int:
    return conn.execute(
        "SELECT COUNT(*) FROM chunks WHERE book_id = ?", (book_id,)
    ).fetchone()[0]


def set_book_state(conn: sqlite3.Connection, book_id: str, status: str,
                   pdf_path=None, markdown_path=None, json_path=None) -> None:
    """Меняет только статус и пути. Метаданные не трогает."""
    conn.execute(
        "UPDATE books SET status = ?, "
        "pdf_path = COALESCE(?, pdf_path), "
        "markdown_path = COALESCE(?, markdown_path), "
        "json_path = COALESCE(?, json_path), "
        "updated_at = CURRENT_TIMESTAMP WHERE book_id = ?",
        (status, pdf_path, markdown_path, json_path, book_id),
    )
    conn.commit()


def insert_chunks(conn: sqlite3.Connection, chunks: list[dict]) -> None:
    # Повторы chunk_id внутри пачки схлопываем: побеждает последний,
    # как и в INSERT OR REPLACE для таблицы chunks.
    unique: dict[str, dict] = {}
    for c in chunks:
        unique[c["chunk_id"]] = c
    rows = list(unique.values())
    if not rows:
        return

    conn.executemany("""
        INSERT OR REPLACE INTO chunks (chunk_id, book_id, text, page_start, page_end, chapter, section)
        VALUES (?, ?, ?, ?, ?, ?, ?)
    """, [(c["chunk_id"], c["book_id"], c["text"], c["page_start"], c["page_end"],
           c.get("chapter"), c.get("section")) for c in rows])

    # FTS5 не имеет уникального ключа: старые строки удаляем явно.
    conn.executemany(
        "DELETE FROM chunks_fts WHERE chunk_id = ?",
        [(c["chunk_id"],) for c in rows],
    )
    conn.executemany("""
        INSERT INTO chunks_fts (chunk_id, book_id, text)
        VALUES (?, ?, ?)
    """, [(c["chunk_id"], c["book_id"], c["text"]) for c in rows])

    conn.commit()
