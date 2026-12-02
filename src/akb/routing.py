"""Маршрутизация PDF при приёме: есть ли текстовый слой.

Только чтение. Ни БД, ни файлов, ни сети, ни OCR.
Маршруты:
  ready_text        текстовый слой есть -> полная обработка
  mixed_check       текст есть не везде -> очередь ручной проверки
  deferred_no_text  текста нет -> собрать факты и отложить (OCR не запускаем)
  unreadable        не открывается или зашифрован -> отчёт, без обработки
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from pathlib import Path

# --- пороги (меняются только осознанно, с тестами) ---
SAMPLE_PAGES = 30          # сколько страниц смотрим (равномерно)
MIN_CHARS_TEXT_PAGE = 50   # страница считается текстовой, если символов >= этого
READY_MIN_RATIO = 0.80     # доля текстовых страниц для ready_text
READY_MIN_MEAN_CHARS = 300 # средняя длина текстовых страниц для ready_text
NO_TEXT_MAX_RATIO = 0.10   # доля текстовых страниц для deferred_no_text

ROUTE_READY = "ready_text"
ROUTE_MIXED = "mixed_check"
ROUTE_DEFERRED = "deferred_no_text"
ROUTE_UNREADABLE = "unreadable"

ISBN_RE = re.compile(r"(?<![\dA-Za-z])(97[89][\d\- ]{10,16}\d|\d[\d\- ]{8,12}[\dXx])(?![\dA-Za-z])")


@dataclass
class RouteDecision:
    route: str
    reason: str
    pages: int = 0
    sampled: int = 0
    text_pages: int = 0
    text_ratio: float = 0.0
    mean_chars: float = 0.0
    facts: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


def sample_indices(n_pages: int, k: int = SAMPLE_PAGES) -> list[int]:
    """Равномерная выборка индексов страниц (включая первую и последнюю)."""
    if n_pages <= 0:
        return []
    if n_pages <= k:
        return list(range(n_pages))
    return sorted({round(i * (n_pages - 1) / (k - 1)) for i in range(k)})


def decide(page_texts: list[str], total_pages: int) -> RouteDecision:
    """Чистая функция: решение по тексту выбранных страниц."""
    sampled = len(page_texts)
    if total_pages <= 0 or sampled == 0:
        return RouteDecision(ROUTE_UNREADABLE, "в файле нет страниц", pages=total_pages)

    lengths = [len((t or "").strip()) for t in page_texts]
    text_lengths = [x for x in lengths if x >= MIN_CHARS_TEXT_PAGE]
    text_pages = len(text_lengths)
    ratio = text_pages / sampled
    mean_chars = (sum(text_lengths) / text_pages) if text_pages else 0.0

    common = dict(
        pages=total_pages, sampled=sampled, text_pages=text_pages,
        text_ratio=round(ratio, 3), mean_chars=round(mean_chars, 1),
    )
    if ratio >= READY_MIN_RATIO and mean_chars >= READY_MIN_MEAN_CHARS:
        return RouteDecision(ROUTE_READY, "текстовый слой есть на большинстве страниц", **common)
    if ratio <= NO_TEXT_MAX_RATIO:
        return RouteDecision(ROUTE_DEFERRED, "текстового слоя нет (страницы-изображения)", **common)
    return RouteDecision(ROUTE_MIXED, "текст есть не везде или страницы очень короткие", **common)


# ---------------- факты о файле без текста ----------------

def _parse_filename(stem: str) -> dict:
    """Осторожный разбор имени файла. Это догадка, помечается как filename_guess."""
    s = re.sub(r"[_]+", " ", stem).strip()
    out: dict = {}
    year = re.search(r"(?<!\d)(19[5-9]\d|20[0-3]\d)(?!\d)", s)
    if year:
        out["year"] = year.group(1)
    if " - " in s:
        left, right = s.split(" - ", 1)
        out["author_guess"], out["title_guess"] = left.strip(), right.strip()
    elif ". " in s and len(s.split(". ", 1)[0]) <= 40:
        left, right = s.split(". ", 1)
        out["author_guess"], out["title_guess"] = left.strip(), right.strip()
    else:
        out["title_guess"] = s
    return out


def find_isbns(*chunks: str) -> list[str]:
    found = []
    for chunk in chunks:
        for m in ISBN_RE.finditer(chunk or ""):
            digits = re.sub(r"[^0-9Xx]", "", m.group(1))
            if len(digits) in (10, 13) and digits not in found:
                found.append(digits)
    return found


def collect_facts(doc, path: Path) -> dict:
    """Факты из PDF без OCR. Каждый факт с источником (provenance)."""
    facts: dict = {"file_name": path.name, "size_bytes": path.stat().st_size, "sources": {}}
    meta = doc.metadata or {}
    for key in ("title", "author", "subject", "keywords", "creator", "producer", "creationDate"):
        val = (meta.get(key) or "").strip()
        if val:
            facts[key] = val
            facts["sources"][key] = "pdf_info"
    try:
        xmp = (doc.get_xml_metadata() or "").strip()
    except Exception:
        xmp = ""
    if xmp:
        facts["xmp_present"] = True
    try:
        toc = doc.get_toc() or []
    except Exception:
        toc = []
    facts["toc_entries"] = len(toc)
    if toc:
        facts["toc_first"] = [t[1] for t in toc[:5]]
    if len(doc):
        r = doc[0].rect
        facts["page1_size"] = [round(r.width), round(r.height)]
    for key, val in _parse_filename(path.stem).items():
        facts[key] = val
        facts["sources"][key] = "filename_guess"
    isbns = find_isbns(path.stem, meta.get("title", ""), meta.get("subject", ""), meta.get("keywords", ""), xmp)
    if isbns:
        facts["isbn_candidates"] = isbns
        facts["sources"]["isbn_candidates"] = "pdf_info_or_filename"
    return facts


def classify_pdf(path: str | Path, with_facts: bool = True) -> RouteDecision:
    """Открывает PDF только на чтение и возвращает решение маршрута."""
    try:
        import pymupdf as fitz  # type: ignore
    except ImportError:  # pragma: no cover
        import fitz  # type: ignore

    path = Path(path)
    try:
        doc = fitz.open(str(path))
    except Exception as exc:
        return RouteDecision(ROUTE_UNREADABLE, f"не открылся: {type(exc).__name__}")
    try:
        if doc.needs_pass or doc.is_encrypted:
            return RouteDecision(ROUTE_UNREADABLE, "файл зашифрован")
        total = len(doc)
        texts = []
        for idx in sample_indices(total):
            try:
                texts.append(doc[idx].get_text("text"))
            except Exception:
                texts.append("")
        decision = decide(texts, total)
        if with_facts and decision.route in (ROUTE_DEFERRED, ROUTE_MIXED):
            decision.facts = collect_facts(doc, path)
        return decision
    finally:
        doc.close()
