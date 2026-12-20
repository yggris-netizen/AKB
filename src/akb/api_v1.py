"""API /api/v1. Этап 1: книги, обложки, оглавление, страница, рендер страницы, поиск.
Этап 2: репетитор, вопросы, заметки и закладки, конспект, настройки, обзор обучения.

Основная база открывается только на чтение (через ReaderService). Кэши картинок
и данные пользователя лежат в data/learning/. Все адреса требуют токен
X-AKB-Token, если задан AKB_API_TOKEN; без токена работают только запросы
с локального адреса.
"""
from __future__ import annotations

import hashlib
import io
import logging
import os
import re
import secrets
import threading
from collections import Counter
from functools import lru_cache
from pathlib import Path

import json
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from starlette.concurrency import run_in_threadpool

from . import api_acquisition, api_builder, api_golden, api_intake, golden_llm, learning, programs, voice
from . import quarantine
from .config import resolve_path as _resolve_path
from .config import BASE_DIR, DATA_DIR, INBOX_DIR, PROGRAM_PATH
from .reader_service import BookInfo, PageBundle, ReaderService, SearchHit
from .tutor.export import page_summary
from .tutor.llm_cascade import AllProvidersFailed, CascadeLLMClient
from .tutor.service import MODES, PROMPT_VERSION, TutorError, TutorService
from .tutor.storage import TutorStorage
from .usage import DailyBudget, limit_from_env

log = logging.getLogger(__name__)

LOCAL_HOSTS = {"127.0.0.1", "::1", "localhost"}
LOCAL_ORIGINS = ["http://localhost:5173", "http://127.0.0.1:5173",
                 "http://localhost:8000", "http://127.0.0.1:8000"]
SAFE_ID = re.compile(r"^[A-Za-z0-9_.-]{1,64}$")
RENDER_CACHE_LIMIT = 300 * 1024 * 1024  # байт; старые рендеры страниц удаляются первыми
COVER_WIDTH = 360
PAGE_SCALES = (1.0, 1.5, 2.0, 2.5, 3.0)
DEFAULT_SCALE = 2.0
AUDIO_LIMIT = 25 * 1024 * 1024  # байт, одна запись голосового ответа

_warned_dev_mode = False


# ---------------------------------------------------------------- зависимости

def api_token() -> str:
    return (os.getenv("AKB_API_TOKEN") or "").strip()


def require_token(request: Request) -> None:
    global _warned_dev_mode
    expected = api_token()
    if expected:
        given = request.headers.get("x-akb-token", "")
        if not secrets.compare_digest(given.encode(), expected.encode()):
            raise HTTPException(401, "Нужен верный заголовок X-AKB-Token")
        return
    host = request.client.host if request.client else ""
    if host not in LOCAL_HOSTS:
        raise HTTPException(403, "Без AKB_API_TOKEN доступ только с локального адреса")
    if not _warned_dev_mode:
        _warned_dev_mode = True
        log.warning("AKB_API_TOKEN не задан: API открыто без токена, только для localhost. "
                    "Задайте токен в .env, если сервер доступен другим.")


@lru_cache(maxsize=1)
def get_reader() -> ReaderService:
    return ReaderService()


@lru_cache(maxsize=1)
def get_storage() -> TutorStorage:
    return TutorStorage()


@lru_cache(maxsize=1)
def get_llm() -> CascadeLLMClient:
    return CascadeLLMClient.from_env()


def get_tutor(reader: ReaderService = Depends(get_reader),
              storage: TutorStorage = Depends(get_storage),
              llm: CascadeLLMClient = Depends(get_llm)) -> TutorService:
    return TutorService(reader, storage, llm)


def get_cache_root() -> Path:
    return DATA_DIR / "learning"


def get_program_path() -> Path:
    return PROGRAM_PATH


def get_voice_root() -> Path:
    return DATA_DIR / "models" / "whisper"


def get_acquisition_root() -> Path:
    return DATA_DIR / "acquisition"


def get_pdfflow_dir() -> Path:
    return _resolve_path(os.getenv("AKB_PDFFLOW_WORK_DIR", str(DATA_DIR / "pdfflow_work")))


def get_inbox_dir() -> Path:
    return INBOX_DIR


def get_golden_dir() -> Path:
    return BASE_DIR / "learning" / "golden"


def get_golden_llm(llm: CascadeLLMClient = Depends(get_llm)):
    return golden_llm.make(llm)


def get_program_llm(llm: CascadeLLMClient = Depends(get_llm)):
    return golden_llm.make(llm, golden_llm.SYSTEM_PROGRAM)


def get_budget(cache_root: Path = Depends(get_cache_root)) -> DailyBudget:
    return DailyBudget(cache_root / "cloud_usage.json", limit_from_env())


def get_programs(cache_root: Path = Depends(get_cache_root),
                 program_path: Path = Depends(get_program_path)) -> programs.ProgramStore:
    return programs.ProgramStore(cache_root, program_path)


def _program_error(error: programs.ProgramError) -> HTTPException:
    return HTTPException(error.status, str(error))


def current_program(program: str | None = Query(None, description="id программы; без него активная"),
                    store: programs.ProgramStore = Depends(get_programs)) -> programs.ProgramPaths:
    """Пути выбранной программы: файл программы и её прогресса."""
    try:
        return store.resolve(program)[1]
    except programs.ProgramError as error:
        raise _program_error(error) from None


router = APIRouter(prefix="/api/v1", tags=["v1"], dependencies=[Depends(require_token)])


# ---------------------------------------------------------------- модели

class BookOut(BaseModel):
    book_id: str
    title: str
    authors: str
    year: int | None
    language: str
    quality_status: str
    has_defects: bool
    bookmarks: int = 0
    notes: int = 0


class BookList(BaseModel):
    total: int
    limit: int
    offset: int
    items: list[BookOut]


class TocItem(BaseModel):
    level: int
    title: str
    page: int


class TocOut(BaseModel):
    book_id: str
    items: list[TocItem]


class PageStateOut(BaseModel):
    note_md: str = ""
    bookmarked: bool = False
    updated_at: str | None = None


class CachedExplanation(BaseModel):
    mode: str
    style: str | None = None
    mode_label: str
    provider: str
    model_name: str
    updated_at: str


class PageOut(BaseModel):
    book: BookOut
    page_num: int
    page_count: int
    chapter_title: str
    text: str
    prev_tail: str
    next_head: str
    quality: str
    is_toc_or_index: bool
    state: PageStateOut
    cached_explanations: list[CachedExplanation]


class SearchIn(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    language: str | None = None
    book_id: str | None = None
    exclude_toc_and_index: bool = True
    top_k: int = Field(10, ge=1, le=50)


class HitOut(BaseModel):
    book_id: str
    book_title: str
    author: str
    page_num: int
    chapter_title: str
    snippet: str
    score: float
    is_toc_or_index: bool


class SearchOut(BaseModel):
    hits: list[HitOut]
    vector_used: bool
    hidden: int


# ---------------------------------------------------------------- вспомогательное

def _book_out(book: BookInfo, marks: Counter | None = None,
              notes: Counter | None = None) -> BookOut:
    return BookOut(book_id=book.book_id, title=book.title, authors=book.authors,
                   year=book.year, language=book.language,
                   quality_status=book.quality_status, has_defects=bool(book.quality_status),
                   bookmarks=(marks or {}).get(book.book_id, 0),
                   notes=(notes or {}).get(book.book_id, 0))


def _counters(storage: TutorStorage) -> tuple[Counter, Counter]:
    marks, notes = Counter(), Counter()
    for row in storage.list_marked():
        marks[row["book_id"]] += bool(row["bookmarked"])
        notes[row["book_id"]] += bool((row["note_md"] or "").strip())
    return marks, notes


def cache_name(book_id: str) -> str:
    """Имя для файлов кэша. Идентификаторы бывают с пробелами, запятыми, умлаутами и длиннее
    64 знаков, поэтому такие заменяются хешем; обычные остаются как есть."""
    if SAFE_ID.match(book_id) and book_id not in (".", ".."):
        return book_id
    return "h_" + hashlib.sha256(book_id.encode("utf-8")).hexdigest()[:32]


def known_book(book_id: str, reader: ReaderService) -> BookInfo:
    """Принимаются только книги каталога; в путь кэша идёт cache_name(), не сырой book_id."""
    try:
        return reader.book(book_id)
    except LookupError:
        raise HTTPException(404, "Книга не найдена") from None


def _pdf(reader: ReaderService, book_id: str) -> Path:
    try:
        return reader.pdf_path(book_id)
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from None


def _png_response(data: bytes, extra: dict | None = None) -> Response:
    return Response(data, media_type="image/png",
                    headers={"Cache-Control": "private, max-age=86400", **(extra or {})})


def _write_atomic(path: Path, data: bytes) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + f".{os.getpid()}.tmp")
    tmp.write_bytes(data)
    tmp.replace(path)


def _render(pdf: Path, page_index: int, width: float | None = None,
            scale: float | None = None) -> bytes:
    import pymupdf

    with pymupdf.open(pdf) as doc:
        page = doc[page_index]
        zoom = (width / page.rect.width) if width else (scale or 1.0)
        return page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), alpha=False).tobytes("png")


def _placeholder(title: str) -> bytes:
    """Обложка-заглушка, если PDF недоступен или не открывается."""
    import pymupdf

    with pymupdf.open() as doc:
        page = doc.new_page(width=300, height=420)
        page.draw_rect(page.rect, color=None, fill=(0.93, 0.93, 0.95))
        page.insert_textbox(pymupdf.Rect(20, 120, 280, 320), title[:120], fontsize=16,
                            fontname="helv", align=1, color=(0.25, 0.25, 0.3))
        return page.get_pixmap(alpha=False).tobytes("png")


def trim_cache(folder: Path, limit: int = RENDER_CACHE_LIMIT) -> None:
    """Удаляет самые старые файлы, пока размер папки больше предела."""
    files = [(p.stat().st_mtime, p.stat().st_size, p) for p in folder.rglob("*.png")]
    total = sum(size for _, size, _ in files)
    for _, size, path in sorted(files):
        if total <= limit:
            break
        path.unlink(missing_ok=True)
        total -= size


# ---------------------------------------------------------------- книги

@router.get("/books", response_model=BookList)
def list_books(q: str | None = None, language: str | None = None,
               exclude_defects: bool = False, limit: int = Query(50, ge=1, le=500),
               offset: int = Query(0, ge=0),
               reader: ReaderService = Depends(get_reader),
               storage: TutorStorage = Depends(get_storage)) -> BookList:
    needle = (q or "").strip().lower()
    books = [b for b in reader.books()
             if (not language or b.language == language)
             and not (exclude_defects and b.quality_status)
             and (not needle or needle in f"{b.title} {b.authors} {b.book_id}".lower())]
    marks, notes = _counters(storage)
    page = books[offset:offset + limit]
    return BookList(total=len(books), limit=limit, offset=offset,
                    items=[_book_out(b, marks, notes) for b in page])


@router.get("/books/{book_id}/cover")
def book_cover(book_id: str, reader: ReaderService = Depends(get_reader),
               cache_root: Path = Depends(get_cache_root)) -> Response:
    book = known_book(book_id, reader)
    cached = cache_root / "covers_cache" / f"{cache_name(book_id)}.png"
    if cached.is_file():
        return _png_response(cached.read_bytes())
    try:
        data = _render(reader.pdf_path(book_id), 0, width=COVER_WIDTH)
    except Exception as error:  # noqa: BLE001 - без обложки каталог всё равно работает
        log.warning("Обложка не построена (%s): %s", book_id, error)
        return _png_response(_placeholder(book.title), {"X-AKB-Cover": "placeholder",
                                                         "Cache-Control": "no-store"})
    _write_atomic(cached, data)
    return _png_response(data)


@router.get("/books/{book_id}/toc", response_model=TocOut)
def book_toc(book_id: str, reader: ReaderService = Depends(get_reader)) -> TocOut:
    known_book(book_id, reader)
    try:
        items = reader.toc(book_id)
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from None
    except Exception as error:  # noqa: BLE001
        log.warning("Оглавление недоступно (%s): %s", book_id, error)
        items = []
    return TocOut(book_id=book_id,
                  items=[TocItem(level=e.level, title=e.title, page=e.page) for e in items])


# ---------------------------------------------------------------- страницы

def _page_bundle(reader: ReaderService, book_id: str, page_num: int) -> PageBundle:
    known_book(book_id, reader)
    _pdf(reader, book_id)
    try:
        return reader.page(book_id, page_num)
    except ValueError as error:
        raise HTTPException(404, str(error)) from None


@router.get("/books/{book_id}/pages/{page_num}", response_model=PageOut)
def get_page(book_id: str, page_num: int, reader: ReaderService = Depends(get_reader),
             storage: TutorStorage = Depends(get_storage)) -> PageOut:
    bundle = _page_bundle(reader, book_id, page_num)
    marks, notes = _counters(storage)
    state = storage.get_page_state(book_id, page_num)
    cached = [CachedExplanation(mode=r["mode"], style=(r["prompt_version"].split(":") + [""])[1] or None,
                                mode_label=MODES.get(r["mode"], r["mode"]),
                                provider=r["provider"], model_name=r["model_name"],
                                updated_at=r["updated_at"])
              for r in storage.list_explanations(book_id, page_num)
              if r["prompt_version"].split(":")[0] == PROMPT_VERSION]
    return PageOut(
        book=_book_out(bundle.book, marks, notes), page_num=bundle.page_num,
        page_count=bundle.page_count, chapter_title=bundle.chapter_title, text=bundle.text,
        prev_tail=bundle.prev_tail, next_head=bundle.next_head, quality=bundle.quality,
        is_toc_or_index=bundle.is_toc_or_index,
        state=PageStateOut(note_md=state["note_md"], bookmarked=bool(state["bookmarked"]),
                           updated_at=state["updated_at"]),
        cached_explanations=cached)


@router.get("/books/{book_id}/pages/{page_num}/pdf-page")
def page_render(book_id: str, page_num: int,
                scale: float = Query(DEFAULT_SCALE, ge=1.0, le=3.0),
                reader: ReaderService = Depends(get_reader),
                cache_root: Path = Depends(get_cache_root)) -> Response:
    known_book(book_id, reader)
    pdf = _pdf(reader, book_id)
    scale = min(PAGE_SCALES, key=lambda s: abs(s - scale))
    name = f"p_{page_num}.png" if scale == DEFAULT_SCALE else f"p_{page_num}_x{scale}.png"
    cached = cache_root / "page_renders_cache" / cache_name(book_id) / name
    if cached.is_file():
        cached.touch()
        return _png_response(cached.read_bytes())
    try:
        import pymupdf

        with pymupdf.open(pdf) as doc:
            count = doc.page_count
    except Exception as error:  # noqa: BLE001
        raise HTTPException(500, f"PDF не открывается: {error}") from None
    if not 1 <= page_num <= count:
        raise HTTPException(404, f"В книге {count} страниц, страницы {page_num} нет")
    data = _render(pdf, page_num - 1, scale=scale)
    _write_atomic(cached, data)
    trim_cache(cache_root / "page_renders_cache")
    return _png_response(data)


# ---------------------------------------------------------------- поиск

def _hit_out(hit: SearchHit) -> HitOut:
    return HitOut(book_id=hit.book_id, book_title=hit.book_title, author=hit.author,
                  page_num=hit.page_num, chapter_title=hit.chapter_title,
                  snippet=hit.snippet, score=hit.score, is_toc_or_index=hit.is_toc_or_index)


@router.post("/search", response_model=SearchOut)
def search(body: SearchIn, reader: ReaderService = Depends(get_reader)) -> SearchOut:
    if body.book_id:
        known_book(body.book_id, reader)
    try:
        result = reader.search(body.query, language=body.language, book_id=body.book_id,
                               exclude_toc_and_index=body.exclude_toc_and_index,
                               top_k=body.top_k)
    except Exception as error:  # noqa: BLE001
        log.warning("Поиск не выполнен: %s", error)
        raise HTTPException(503, "Поиск сейчас недоступен") from None
    return SearchOut(hits=[_hit_out(h) for h in result.hits],
                     vector_used=result.vector_used, hidden=result.hidden)


# ================================================================ этап 2

Mode = Literal["simple", "formulas_code", "self_check"]
Style = Literal["concise", "analogies", "rigorous"]
Language = Literal["ru", "en"]


def _tutor_call(action):
    """Вызов репетитора с понятными кодами ошибок. Заметки и ключи в ответ не попадают."""
    try:
        return action()
    except TutorError as error:
        raise HTTPException(422, str(error)) from None
    except ValueError as error:
        raise HTTPException(404 if "страниц" in str(error) else 422, str(error)) from None
    except AllProvidersFailed as error:
        raise HTTPException(502, {"message": "Ни одна модель не ответила",
                                  "errors": error.errors}) from None


class ExplainIn(BaseModel):
    book_id: str
    page_num: int = Field(ge=1)
    mode: Mode
    force_refresh: bool = False
    style_hint: Style | None = None
    local_only: bool = False
    language: Language = "ru"


class TutorOut(BaseModel):
    content: str
    provider: str
    model_name: str
    cached: bool
    updated_at: str | None = None
    skipped: list[str] = []
    pages: list[int] = []
    mode: str | None = None
    style: str | None = None


def _tutor_out(result, mode: str | None = None, style: str | None = None) -> TutorOut:
    return TutorOut(content=result.content, provider=result.provider,
                    model_name=result.model_name, cached=result.cached,
                    updated_at=result.updated_at, skipped=list(result.skipped),
                    pages=list(result.pages), mode=mode, style=style)


@router.post("/tutor/explain", response_model=TutorOut)
def tutor_explain(body: ExplainIn, reader: ReaderService = Depends(get_reader),
                  tutor: TutorService = Depends(get_tutor)) -> TutorOut:
    """Запрос к модели только по этому вызову; страница сама ничего не запускает."""
    known_book(body.book_id, reader)
    _pdf(reader, body.book_id)
    result = _tutor_call(lambda: tutor.explain(
        body.book_id, body.page_num, body.mode, force_refresh=body.force_refresh,
        local_only=body.local_only, style=body.style_hint, language=body.language))
    return _tutor_out(result, body.mode, body.style_hint)


class AskIn(BaseModel):
    book_id: str
    page_num: int = Field(ge=1)
    question: str = Field(min_length=1, max_length=2000)
    local_only: bool = False
    language: Language = "ru"


class QaItem(BaseModel):
    id: int
    question: str
    answer_md: str
    provider: str
    model_name: str
    created_at: str


class AskOut(BaseModel):
    answer: TutorOut
    history: list[QaItem]


def _qa(storage: TutorStorage, book_id: str, page_num: int) -> list[QaItem]:
    return [QaItem(**{k: r[k] for k in QaItem.model_fields}) for r in storage.list_qa(book_id, page_num)]


@router.post("/tutor/ask", response_model=AskOut)
def tutor_ask(body: AskIn, reader: ReaderService = Depends(get_reader),
              storage: TutorStorage = Depends(get_storage),
              tutor: TutorService = Depends(get_tutor)) -> AskOut:
    known_book(body.book_id, reader)
    _pdf(reader, body.book_id)
    result = _tutor_call(lambda: tutor.ask_on_page(
        body.book_id, body.page_num, body.question, local_only=body.local_only,
        language=body.language))
    return AskOut(answer=_tutor_out(result), history=_qa(storage, body.book_id, body.page_num))


@router.get("/books/{book_id}/pages/{page_num}/qa", response_model=list[QaItem])
def page_qa(book_id: str, page_num: int, reader: ReaderService = Depends(get_reader),
            storage: TutorStorage = Depends(get_storage)) -> list[QaItem]:
    known_book(book_id, reader)
    return _qa(storage, book_id, page_num)


class CompareItem(BaseModel):
    book_id: str
    page_num: int = Field(ge=1)


class CompareIn(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    items: list[CompareItem] = Field(min_length=2, max_length=3)
    local_only: bool = False
    language: Language = "ru"


@router.post("/tutor/compare", response_model=TutorOut)
def tutor_compare(body: CompareIn, reader: ReaderService = Depends(get_reader),
                  tutor: TutorService = Depends(get_tutor)) -> TutorOut:
    """Тексты берутся с сервера по (книга, страница), а не из запроса. Результат не сохраняется."""
    hits = []
    for item in body.items:
        bundle = _page_bundle(reader, item.book_id, item.page_num)
        hits.append(SearchHit(
            bundle.book.book_id, bundle.book.title, bundle.book.authors, bundle.page_num,
            bundle.chapter_title, " ".join(bundle.text.split())[:320], 0.0,
            bundle.is_toc_or_index, bundle.text))
    return _tutor_out(_tutor_call(lambda: tutor.compare_sources(
        body.query, hits, local_only=body.local_only, language=body.language)))


# ---------------------------------------------------------------- заметки, закладки, конспект

class StateIn(BaseModel):
    note_md: str | None = Field(None, max_length=50_000)
    bookmarked: bool | None = None  # None — не менять


@router.put("/books/{book_id}/pages/{page_num}/state", response_model=PageStateOut)
def put_state(book_id: str, page_num: int, body: StateIn,
              reader: ReaderService = Depends(get_reader),
              storage: TutorStorage = Depends(get_storage)) -> PageStateOut:
    known_book(book_id, reader)
    try:
        count = reader.page_count(book_id)
    except FileNotFoundError as error:
        raise HTTPException(404, str(error)) from None
    if not 1 <= page_num <= count:
        raise HTTPException(404, f"В книге {count} страниц, страницы {page_num} нет")
    storage.upsert_page_state(book_id, page_num, note_md=body.note_md, bookmarked=body.bookmarked)
    state = storage.get_page_state(book_id, page_num)
    return PageStateOut(note_md=state["note_md"], bookmarked=bool(state["bookmarked"]),
                        updated_at=state["updated_at"])


class MarkedOut(BaseModel):
    book_id: str
    book_title: str
    authors: str
    page_num: int
    bookmarked: bool
    note_md: str
    updated_at: str | None


@router.get("/bookmarks", response_model=list[MarkedOut])
def bookmarks(book_id: str | None = None, reader: ReaderService = Depends(get_reader),
              storage: TutorStorage = Depends(get_storage)) -> list[MarkedOut]:
    if book_id:
        known_book(book_id, reader)
    info: dict[str, BookInfo | None] = {}
    out = []
    for row in storage.list_marked():
        if book_id and row["book_id"] != book_id:
            continue
        if row["book_id"] not in info:
            try:
                info[row["book_id"]] = reader.book(row["book_id"])
            except LookupError:
                info[row["book_id"]] = None
        book = info[row["book_id"]]
        out.append(MarkedOut(
            book_id=row["book_id"], book_title=book.title if book else row["book_id"],
            authors=book.authors if book else "", page_num=row["page_num"],
            bookmarked=bool(row["bookmarked"]), note_md=row["note_md"],
            updated_at=row["updated_at"]))
    return out


@router.get("/books/{book_id}/pages/{page_num}/export.md")
def export_md(book_id: str, page_num: int, reader: ReaderService = Depends(get_reader),
              storage: TutorStorage = Depends(get_storage)) -> Response:
    bundle = _page_bundle(reader, book_id, page_num)
    return Response(
        page_summary(bundle, storage), media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{book_id}_p{page_num}.md"'})


# ---------------------------------------------------------------- голосовые ответы

VoiceModel = Literal["base", "small", "medium"]
VoiceLanguage = Literal["ru", "en", "auto"]

# Распознавание грузит процессор: записи обрабатываются по одной.
_voice_lock = threading.Lock()


class VoiceStatus(BaseModel):
    installed: bool


class TranscriptOut(BaseModel):
    text: str


@router.get("/voice", response_model=VoiceStatus)
def voice_status() -> VoiceStatus:
    return VoiceStatus(installed=voice.installed())


def _transcribe(audio: bytes, model: str, root: str, language: str | None) -> str:
    with _voice_lock:
        try:
            loaded = voice.load_model(model, root)
        except Exception as error:  # noqa: BLE001 - нет сети при первой загрузке и т.п.
            log.warning("модель распознавания не загрузилась: %s", error)
            raise HTTPException(503, "Модель распознавания не загрузилась. "
                                     "Для первой загрузки нужен интернет") from None
        try:
            return voice.transcribe(audio, model, root, language, loader=lambda *_: loaded)
        except Exception as error:  # noqa: BLE001 - битая или неподдерживаемая запись
            log.warning("запись не распознана: %s", error)
            raise HTTPException(422, "Запись не удалось разобрать") from None


@router.post("/voice/transcribe", response_model=TranscriptOut)
async def voice_transcribe(request: Request, model: VoiceModel = "small",
                           language: VoiceLanguage = "ru",
                           root: Path = Depends(get_voice_root)) -> TranscriptOut:
    """Тело запроса: сама запись. Она остаётся в памяти и никуда не отправляется."""
    if not voice.installed():
        raise HTTPException(503, "Модуль распознавания не установлен: пакет faster-whisper")
    audio = io.BytesIO()
    async for part in request.stream():
        audio.write(part)
        if audio.tell() > AUDIO_LIMIT:
            raise HTTPException(413, "Запись слишком большая")
    if not audio.tell():
        raise HTTPException(422, "Запись пустая")
    text = await run_in_threadpool(_transcribe, audio.getvalue(), model, str(root),
                                   None if language == "auto" else language)
    return TranscriptOut(text=text)


# ---------------------------------------------------------------- настройки оформления

class UiPrefs(BaseModel):
    """Значения по умолчанию совпадают со сбросом. Лишние поля при чтении отбрасываются."""
    model_config = ConfigDict(extra="ignore")

    theme: Literal["dark", "light", "sepia"] = "dark"
    font_family: Literal["sans", "serif", "mono"] = "sans"
    font_size: int = Field(16, ge=14, le=22)
    line_height: float = Field(1.6, ge=1.2, le=2.2)
    text_max_width: int = Field(760, ge=480, le=1200)
    split: Literal["65/35", "55/45", "50/50"] = "55/45"
    focus_reading: bool = False
    button_size: int = Field(100, ge=80, le=180)
    border_width: int = Field(1, ge=0, le=4)
    field_height: int = Field(0, ge=0, le=500)
    hide_toc_in_search: bool = True
    default_mode: Mode = "simple"
    default_style: Style | None = None
    show_provider: bool = True
    local_only: bool = False
    voice_model: VoiceModel = "small"
    voice_language: VoiceLanguage = "ru"
    ui_language: Language = "ru"


def _prefs_path(cache_root: Path) -> Path:
    return cache_root / "ui_prefs.json"


@router.get("/prefs", response_model=UiPrefs)
def get_prefs(cache_root: Path = Depends(get_cache_root)) -> UiPrefs:
    path = _prefs_path(cache_root)
    if not path.is_file():
        return UiPrefs()
    try:
        return UiPrefs.model_validate(json.loads(path.read_text(encoding="utf-8-sig")))
    except (ValueError, ValidationError) as error:
        log.warning("ui_prefs.json повреждён, взяты значения по умолчанию: %s", error)
        return UiPrefs()


@router.put("/prefs", response_model=UiPrefs)
def put_prefs(body: UiPrefs, cache_root: Path = Depends(get_cache_root)) -> UiPrefs:
    _write_atomic(_prefs_path(cache_root),
                  json.dumps(body.model_dump(), ensure_ascii=False, indent=1).encode("utf-8"))
    return body


@router.delete("/prefs", response_model=UiPrefs)
def reset_prefs(cache_root: Path = Depends(get_cache_root)) -> UiPrefs:
    """Сброс оформления: возвращает значения по умолчанию, не трогая заметки и прогресс."""
    return put_prefs(UiPrefs(), cache_root)


# ---------------------------------------------------------------- программа и прогресс

GRADES = learning.GRADES


class ReadingOut(BaseModel):
    book_code: str
    book_name: str
    book_id: str | None
    page_from: int
    page_to: int
    kind: str


class LessonProgress(BaseModel):
    read: int
    pages: int
    graded: int
    questions: int
    score: int
    hours: float
    practice_done: bool
    verdict: str
    updated: str | None


class LessonOut(BaseModel):
    id: str
    group: str
    title: str
    hours: float
    practice: str
    questions: int
    readings: list[ReadingOut]
    progress: LessonProgress | None


class OverviewOut(BaseModel):
    version: str | None
    has_program: bool
    has_progress: bool
    lessons: list[LessonOut]


def _load_json(path: Path, what: str) -> dict:
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError) as error:
        raise HTTPException(500, f"{what} не читается: {error}") from None


def _lesson_progress(lesson: dict, state: dict) -> LessonProgress:
    s = learning.summary(lesson, state)
    return LessonProgress(read=s["read"], pages=s["pages"], graded=s["graded"], questions=s["questions"],
                          score=s["score"], hours=float(state.get("hours") or 0),
                          practice_done=bool(state.get("practice_done")), verdict=s["verdict"],
                          updated=state.get("updated"))


def _lesson_out(lesson: dict, books: dict, book_id_of, state: dict | None) -> LessonOut:
    return LessonOut(
        id=lesson["id"], group=lesson.get("group", ""), title=lesson["title"],
        hours=lesson.get("hours", 0), practice=lesson.get("practice", ""),
        questions=len(lesson.get("questions", [])),
        readings=[ReadingOut(book_code=r["book"], book_name=books.get(r["book"], ("", r["book"]))[1],
                             book_id=book_id_of(r["book"]), page_from=r["from"],
                             page_to=r["to"], kind=r["kind"])
                  for r in lesson.get("readings", [])],
        progress=_lesson_progress(lesson, state) if state is not None else None)


def _book_resolver(program: dict, reader: ReaderService):
    """(код книги → (sha, название)), функция «код книги → book_id или None»."""
    books = {code: (value[0], value[1]) for code, value in program.get("books", {}).items()}
    direct = {code: value[2] for code, value in program.get("books", {}).items()
              if len(value) > 2 and isinstance(value[2], str) and value[2]}  # черновики по книгам базы
    resolved: dict[str, str | None] = {}

    def book_id_of(code: str) -> str | None:
        if code not in resolved:
            sha = books.get(code, ("", ""))[0]
            if sha:
                resolved[code] = reader.book_id_by_sha(sha)
            else:
                resolved[code] = direct.get(code)
        return resolved[code]

    return books, book_id_of


class ProgramOut(BaseModel):
    id: str
    title: str
    domain: str
    level: str
    status: str
    created_at: str | None
    available: bool
    active: bool


class ProgramsOut(BaseModel):
    active: str
    items: list[ProgramOut]


def _programs_out(store: programs.ProgramStore) -> ProgramsOut:
    try:
        active = store.active_id()
        items = [ProgramOut(**info.as_dict(), active=info.id == active) for info in store.list()]
    except programs.ProgramError as error:
        raise _program_error(error) from None
    return ProgramsOut(active=active, items=items)


@router.get("/programs", response_model=ProgramsOut)
def list_programs(store: programs.ProgramStore = Depends(get_programs)) -> ProgramsOut:
    """Список программ и активная. Без реестра есть одна программа ai_ml."""
    return _programs_out(store)


@router.delete("/programs/{program_id}", response_model=ProgramsOut)
def delete_program(program_id: str, request: Request,
                   store: programs.ProgramStore = Depends(get_programs),
                   quarantine_dir: Path = Depends(quarantine.get_quarantine_dir)) -> ProgramsOut:
    """Убирает программу: папка переносится в карантин, файлы не удаляются."""
    actor = request.client.host if request.client else ""
    try:
        store.remove(program_id, lambda folder: quarantine.move(
            folder, "programs", quarantine_dir, actor=actor, note="программа"))
    except programs.ProgramError as error:
        raise _program_error(error) from None
    except quarantine.QuarantineError as error:
        raise HTTPException(500, str(error)) from None
    return _programs_out(store)


@router.post("/programs/{program_id}/activate", response_model=ProgramsOut)
def activate_program(program_id: str,
                     store: programs.ProgramStore = Depends(get_programs)) -> ProgramsOut:
    """Делает программу активной (запись в data/learning/programs.json)."""
    try:
        store.activate(program_id)
    except programs.ProgramError as error:
        raise _program_error(error) from None
    return _programs_out(store)


@router.get("/learning/overview", response_model=OverviewOut)
def learning_overview(reader: ReaderService = Depends(get_reader),
                      paths: programs.ProgramPaths = Depends(current_program)) -> OverviewOut:
    """Только чтение program.json и progress.json выбранной программы (?program=, иначе активная)."""
    if not paths.program.is_file():
        return OverviewOut(version=None, has_program=False, has_progress=False, lessons=[])
    program = _load_json(paths.program, "program.json")
    progress_path = paths.progress
    has_progress = progress_path.is_file()
    done = _load_json(progress_path, "progress.json").get("lessons", {}) if has_progress else {}
    books, book_id_of = _book_resolver(program, reader)
    lessons = [_lesson_out(lesson, books, book_id_of, done.get(lesson["id"]))
               for lesson in program.get("lessons", [])]
    return OverviewOut(version=program.get("version"), has_program=True,
                       has_progress=has_progress, lessons=lessons)


class QuestionOut(BaseModel):
    index: int
    text: str
    reference: str
    pages: str
    note: str


class LessonStateOut(BaseModel):
    read: list[str]
    answers: dict[str, str]
    grades: dict[str, str]
    hours: float
    practice_done: bool
    notes: str
    updated: str | None


class LessonDetailOut(BaseModel):
    lesson: LessonOut
    questions: list[QuestionOut]
    state: LessonStateOut


class LessonStateIn(BaseModel):
    """Изменения урока. Передаются только те поля, которые меняются."""
    model_config = ConfigDict(extra="forbid")
    pages: dict[str, bool] | None = None
    answers: dict[str, str] | None = None
    grades: dict[str, Literal["верно", "частично", "неверно"] | None] | None = None
    hours: float | None = Field(default=None, ge=0, le=100)
    practice_done: bool | None = None
    notes: str | None = None


TEXT_LIMIT = 20000


def _lesson_of(program_path: Path, lesson_id: str) -> tuple[dict, dict]:
    if not program_path.is_file():
        raise HTTPException(404, "Файл программы learning/program.json не найден")
    program = _load_json(program_path, "program.json")
    for lesson in program.get("lessons", []):
        if lesson["id"] == lesson_id:
            return program, lesson
    raise HTTPException(404, "Урок не найден")


def _state_out(state: dict) -> LessonStateOut:
    return LessonStateOut(
        read=sorted(state.get("read", [])),
        answers={str(k): str(v) for k, v in state.get("answers", {}).items()},
        grades={str(k): v for k, v in state.get("grades", {}).items() if v in GRADES},
        hours=float(state.get("hours") or 0), practice_done=bool(state.get("practice_done")),
        notes=str(state.get("notes") or ""), updated=state.get("updated"))


def _lesson_detail(program: dict, lesson: dict, state: dict, reader: ReaderService) -> LessonDetailOut:
    books, book_id_of = _book_resolver(program, reader)
    return LessonDetailOut(
        lesson=_lesson_out(lesson, books, book_id_of, state),
        questions=[QuestionOut(index=i, text=q["text"], reference=q.get("answer", ""),
                               pages=q.get("pages", ""), note=q.get("note", ""))
                   for i, q in enumerate(lesson.get("questions", []))],
        state=_state_out(state))


def _read_progress(path: Path) -> dict:
    return _load_json(path, "progress.json") if path.is_file() else {}


@router.get("/learning/lessons/{lesson_id}", response_model=LessonDetailOut)
def lesson_detail(lesson_id: str, reader: ReaderService = Depends(get_reader),
                  paths: programs.ProgramPaths = Depends(current_program)) -> LessonDetailOut:
    """Урок с вопросами, эталонами и сохранённым состоянием. Файлы только читаются."""
    program, lesson = _lesson_of(paths.program, lesson_id)
    state = _read_progress(paths.progress).get("lessons", {}).get(lesson_id, {})
    return _lesson_detail(program, lesson, state, reader)


@router.put("/learning/lessons/{lesson_id}/state", response_model=LessonDetailOut)
def save_lesson_state(lesson_id: str, body: LessonStateIn,
                      reader: ReaderService = Depends(get_reader),
                      paths: programs.ProgramPaths = Depends(current_program)) -> LessonDetailOut:
    """Записывает отметки урока в прогресс выбранной программы (основная: data/learning/progress.json)."""
    program, lesson = _lesson_of(paths.program, lesson_id)
    valid_pages = {f"{r['book']}:{n}" for r in lesson.get("readings", [])
                   for n in range(r["from"], r["to"] + 1)}
    valid_questions = {str(i) for i in range(len(lesson.get("questions", [])))}
    errors = []
    errors += [f"нет такой страницы в уроке: {k}" for k in (body.pages or {}) if k not in valid_pages]
    errors += [f"нет такого вопроса: {k}" for k in (body.answers or {}) if k not in valid_questions]
    errors += [f"нет такого вопроса: {k}" for k in (body.grades or {}) if k not in valid_questions]
    if any(len(text) > TEXT_LIMIT for text in (body.answers or {}).values()) or len(body.notes or "") > TEXT_LIMIT:
        errors.append(f"текст длиннее {TEXT_LIMIT} знаков")
    if errors:
        raise HTTPException(422, {"message": "Некорректные изменения", "errors": errors})
    try:
        state = learning.apply_changes(
            paths.progress, lesson_id, pages=body.pages, answers=body.answers,
            grades=body.grades, hours=body.hours, practice_done=body.practice_done, notes=body.notes)
    except ValueError as error:
        raise HTTPException(500, f"progress.json не читается, файл не изменён: {error}") from None
    return _lesson_detail(program, lesson, state, reader)


class ReportOut(BaseModel):
    text: str


@router.get("/learning/report", response_model=ReportOut)
def learning_report(paths: programs.ProgramPaths = Depends(current_program)) -> ReportOut:
    """Отчёт об обучении для вставки в чат (выбранная программа)."""
    if not paths.program.is_file():
        raise HTTPException(404, "Файл программы не найден")
    program = _load_json(paths.program, "program.json")
    progress = _read_progress(paths.progress) or {"lessons": {}}
    progress.setdefault("lessons", {})
    return ReportOut(text=learning.report(program, progress))


@router.get("/books/{book_id}/pages/{page_num}/explanations/{mode}", response_model=TutorOut | None)
def cached_explanation(book_id: str, page_num: int, mode: Mode, style: Style | None = None,
                       language: Language = "ru",
                       reader: ReaderService = Depends(get_reader),
                       tutor: TutorService = Depends(get_tutor)) -> TutorOut | None:
    """Сохранённый разбор страницы. Модель не вызывается: нет разбора, нет и ответа (null)."""
    known_book(book_id, reader)
    saved = tutor.cached(book_id, page_num, mode, style, language)
    return _tutor_out(saved, mode, style) if saved else None


# ---------------------------------------------------------------- ручная загрузка (отдельный модуль)

router.include_router(api_acquisition.build_router(get_reader, get_acquisition_root, get_inbox_dir,
                                               quarantine.get_quarantine_dir))
router.include_router(api_golden.build_router(get_reader, get_golden_dir, get_golden_llm, get_budget))
router.include_router(api_builder.build_router(get_reader, get_program_llm, get_budget, get_programs))
router.include_router(api_intake.build_router(get_pdfflow_dir, get_reader, api_intake.get_quarantine_dir,
                                             get_acquisition_root, get_inbox_dir))
