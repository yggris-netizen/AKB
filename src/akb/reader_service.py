"""Единая точка доступа к страницам книг, оглавлению и поиску. Только чтение."""
from __future__ import annotations

import logging
import re
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from . import search as search_module
from .config import BASE_DIR, DB_PATH
from .db import connect_readonly

log = logging.getLogger(__name__)

CONTEXT_CHARS = 600
SNIPPET_CHARS = 320

# ---------------------------------------------------------------- качество текста

_LEADERS = re.compile(r"(?:\.[ \t]?){5,}|…{2,}")
_HEADING = re.compile(
    r"^\W{0,5}(?:\d{1,4}\W+)?(?:оглавление|содержание|краткое содержание|предметный указатель|"
    r"алфавитный указатель|список литературы|библиография|литература|"
    r"table of contents|contents|index|references|bibliography)\b", re.IGNORECASE)
_INDEX_ENTRY = re.compile(r"[A-Za-zА-Яа-яЁё)»\"]\s?,\s?\d{1,4}(?=$|[\s,;–-])", re.MULTILINE)
_SECTION_ENTRY = re.compile(r"(?<![\d.])\d{1,2}(?:\.\d{1,2}){1,3}\.?\s+[A-ZА-ЯЁ]")
_YEAR = re.compile(r"(?:\(|[,.:]\s)(?:19|20)\d\d[a-zа-я]?(?=[).,;:])")
_BIBLIO_MARK = re.compile(
    r"\bpp?\.\s?\d|\bС\.\s?\d|\bPress\b|\bProceedings\b|\bJournal\b|\bConference\b|"
    r"arXiv|doi|https?://|—\s?М\.|—\s?СПб", re.IGNORECASE)
_WORD = re.compile(r"[A-Za-zА-Яа-яЁё]{2,}")
_LATIN = re.compile(r"[A-Za-z]")
_CYRILLIC = re.compile(r"[А-Яа-яЁё]")


def is_toc_or_index(text: str) -> bool:
    """Оценка по признакам: оглавление, указатель или список литературы."""
    text = (text or "").strip()
    words = len(_WORD.findall(text))
    if not text:
        return False
    leaders = len(_LEADERS.findall(text))
    index_entries = len(_INDEX_ENTRY.findall(text))
    sections = len(_SECTION_ENTRY.findall(text))
    years = len(_YEAR.findall(text))
    marks = len(_BIBLIO_MARK.findall(text))
    if leaders >= 4:
        return True
    if _HEADING.match(text) and (leaders >= 2 or index_entries >= 5 or sections >= 4 or years >= 3):
        return True
    if index_entries >= 10 and index_entries * 100 >= 12 * max(words, 1):
        return True
    if sections >= 8 and sections * 100 >= 10 * max(words, 1):
        return True
    return years >= 5 and marks >= 4


def text_quality(text: str) -> str:
    """"empty" — текста почти нет, "garbled" — похоже на брак слоя, иначе "ok"."""
    stripped = (text or "").strip()
    if len(stripped) < 40:
        return "empty"
    visible = [c for c in stripped if not c.isspace()]
    broken = sum(c == "�" or "" <= c <= "" or ord(c) < 32 for c in visible)
    words = _WORD.findall(stripped)
    mixed = sum(bool(_LATIN.search(w) and _CYRILLIC.search(w)) for w in words)
    if broken / len(visible) > 0.02 or (words and mixed / len(words) > 0.05):
        return "garbled"
    return "ok"


# ---------------------------------------------------------------- данные

@dataclass(frozen=True)
class BookInfo:
    book_id: str
    title: str
    authors: str
    year: int | None
    language: str
    pdf_path: str
    quality_status: str


@dataclass(frozen=True)
class TocEntry:
    level: int
    title: str
    page: int


@dataclass(frozen=True)
class SearchHit:
    book_id: str
    book_title: str
    author: str
    page_num: int
    chapter_title: str
    snippet: str
    score: float
    is_toc_or_index: bool
    text: str = ""  # фрагмент целиком, для репетитора


@dataclass(frozen=True)
class SearchResult:
    hits: list[SearchHit]
    vector_used: bool
    hidden: int  # сколько фрагментов убрал фильтр оглавлений и указателей


@dataclass(frozen=True)
class PageBundle:
    book: BookInfo
    page_num: int
    page_count: int
    chapter_title: str
    text: str
    prev_tail: str
    next_head: str
    quality: str
    is_toc_or_index: bool


def chapter_index(toc: list[TocEntry], page_num: int) -> int:
    """Номер самого близкого пункта оглавления не дальше страницы, иначе -1."""
    best, best_page = -1, 0
    for i, entry in enumerate(toc):
        if best_page <= entry.page <= page_num and entry.page >= 1:
            best, best_page = i, entry.page
    return best


def make_snippet(text: str, query: str, size: int = SNIPPET_CHARS) -> str:
    flat = " ".join((text or "").split())
    if len(flat) <= size:
        return flat
    low = flat.lower()
    # Основы слов: у русских слов отбрасываем окончание.
    stems = [w[:max(4, len(w) - 2)] for w in _WORD.findall((query or "").lower()) if len(w) > 2]
    found = [p for p in (low.find(s) for s in stems) if p >= 0]
    start = max(0, min(found) - size // 4) if found else 0
    start = min(start, len(flat) - size)
    return ("…" if start else "") + flat[start:start + size] + ("…" if start + size < len(flat) else "")


def _open_pdf(path: Path):
    import pymupdf

    return pymupdf.open(path)


# ---------------------------------------------------------------- сервис

class ReaderService:
    def __init__(self, db_path: Path = DB_PATH, root: Path = BASE_DIR,
                 search_fn=None, open_pdf=None):
        self.db_path = Path(db_path)
        self.root = Path(root)
        self._search = search_fn or search_module.search_hybrid
        self._open_pdf = open_pdf or _open_pdf
        self._toc: dict[str, list[TocEntry]] = {}

    # --- книги ---
    def _rows(self, where: str = "", args: tuple = ()) -> list[BookInfo]:
        with closing(connect_readonly(self.db_path)) as conn:
            columns = {r[1] for r in conn.execute("PRAGMA table_info(books)")}
            quality = "quality_status" if "quality_status" in columns else "''"
            rows = conn.execute(
                f"SELECT book_id, title, authors, year, language, pdf_path, {quality} "
                f"FROM books {where}", args).fetchall()
        return [BookInfo(r[0], r[1] or r[0], r[2] or "", r[3], r[4] or "", r[5] or "", r[6] or "")
                for r in rows]

    def books(self) -> list[BookInfo]:
        """Книги, допустимые для поиска, по алфавиту."""
        with closing(connect_readonly(self.db_path)) as conn:
            allowed = set(search_module.allowed_book_ids(conn))
        return sorted((b for b in self._rows() if b.book_id in allowed),
                      key=lambda b: b.title.lower())

    def book(self, book_id: str) -> BookInfo:
        rows = self._rows("WHERE book_id = ?", (book_id,))
        if not rows:
            raise LookupError(f"Книга не найдена: {book_id}")
        return rows[0]

    def book_id_by_sha(self, prefix: str) -> str | None:
        """book_id по началу контрольной суммы PDF (так книги названы в программе)."""
        rows = self._rows("WHERE sha256 LIKE ?", (prefix + "%",))
        return rows[0].book_id if len(rows) == 1 else None

    def pdf_path(self, book_id: str) -> Path:
        value = self.book(book_id).pdf_path
        path = Path(value) if Path(value).is_absolute() else self.root / value
        if not value or not path.is_file():
            raise FileNotFoundError(f"Файл книги не найден: {value or book_id}")
        return path

    # --- оглавление ---
    def toc(self, book_id: str) -> list[TocEntry]:
        """Оглавление из закладок PDF. Таблицы глав в базе пусты."""
        if book_id not in self._toc:
            with self._open_pdf(self.pdf_path(book_id)) as doc:
                self._toc[book_id] = [
                    TocEntry(level, " ".join(str(title).split()), page)
                    for level, title, page, *_ in doc.get_toc()
                    if 1 <= page <= doc.page_count]
        return self._toc[book_id]

    def chapter_title(self, book_id: str, page_num: int) -> str:
        try:
            toc = self.toc(book_id)
        except Exception as exc:  # noqa: BLE001 - без оглавления читать можно
            log.warning("Оглавление недоступно (%s): %s", book_id, exc)
            return ""
        i = chapter_index(toc, page_num)
        return toc[i].title if i >= 0 else ""

    # --- страница ---
    def page_count(self, book_id: str) -> int:
        with self._open_pdf(self.pdf_path(book_id)) as doc:
            return doc.page_count

    def page(self, book_id: str, page_num: int) -> PageBundle:
        book = self.book(book_id)
        with self._open_pdf(self.pdf_path(book_id)) as doc:
            count = doc.page_count
            if not 1 <= page_num <= count:
                raise ValueError(f"В книге {count} страниц, страницы {page_num} нет")

            def text_of(n: int) -> str:
                return doc[n - 1].get_text("text").strip() if 1 <= n <= count else ""

            text, before, after = text_of(page_num), text_of(page_num - 1), text_of(page_num + 1)
        return PageBundle(
            book=book, page_num=page_num, page_count=count,
            chapter_title=self.chapter_title(book_id, page_num), text=text,
            prev_tail=before[-CONTEXT_CHARS:], next_head=after[:CONTEXT_CHARS],
            quality=text_quality(text), is_toc_or_index=is_toc_or_index(text))

    # --- поиск ---
    def search(self, query: str, language: str | None = None, book_id: str | None = None,
               exclude_toc_and_index: bool = True, top_k: int = 10) -> SearchResult:
        query = (query or "").strip()
        if not query:
            return SearchResult([], True, 0)
        books = {b.book_id: b for b in self.books()
                 if (not language or b.language == language)
                 and (not book_id or b.book_id == book_id)}
        if not books:
            return SearchResult([], True, 0)
        status: dict = {}
        raw = self._search(query, top_k=top_k * 3, book_ids=list(books), status=status)
        hits, seen, hidden = [], set(), 0
        for item in raw:
            book = books.get(item["book_id"])
            try:
                page = int(item["page_start"])
            except (TypeError, ValueError):
                continue
            if book is None or (book.book_id, page) in seen:
                continue
            service_page = is_toc_or_index(item["text"])
            if service_page and exclude_toc_and_index:
                hidden += 1
                continue
            seen.add((book.book_id, page))
            hits.append((book, page, item, service_page))
            if len(hits) == top_k:
                break
        return SearchResult(
            [SearchHit(book.book_id, book.title, book.authors, page,
                       self.chapter_title(book.book_id, page),
                       make_snippet(item["text"], query), item["rrf_score"], service_page,
                       item["text"])
             for book, page, item, service_page in hits],
            status.get("vector", True), hidden)
