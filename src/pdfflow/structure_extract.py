"""Оглавление и разметка страниц книги правилами (без моделей). Только чтение.

Результат (`artifacts/structure.json`):
  toc    - выбранное оглавление и оба источника: закладки PDF (`bookmarks`) и разбор страниц
           «Оглавление» (`text`); у записи level, title, page (номер страницы PDF, с 1);
  page_offset - смещение «номер страницы PDF минус напечатанный номер» и откуда оно взято;
  pages  - тип каждой страницы (cover, title, copyright, toc, preface, body, index,
           bibliography, blank) и напечатанный номер, если найден;
  running_headers - повторяющиеся колонтитулы (текст страниц не меняется).
Этап не останавливает задачу: сомнения записываются в `needs_review` и `review_reasons`.
Решения владельца: `structure_override.json` в папке задачи (ключи toc, page_offset, kinds),
накладываются при чтении `effective_structure()`.
"""

from __future__ import annotations

import json
import re
from collections import Counter
from pathlib import Path

try:
    import pymupdf
except ImportError:  # PyMuPDF до 1.24.3 импортируется как fitz
    import fitz as pymupdf  # type: ignore[no-redef]

from .known_books import normalize_tokens
from .toc_rows import toc_rows

SCHEMA = 1
OVERRIDE_NAME = "structure_override.json"
OVERRIDE_KEYS = ("toc", "page_offset", "kinds")
KINDS = ("cover", "title", "copyright", "toc", "preface", "body", "index", "bibliography", "blank")

TOC_SCAN_FRONT = 30  # где искать страницы оглавления: начало книги
TOC_SCAN_BACK = 15  # и конец
MIN_TOC_ENTRIES = 3
ZONE = 0.09  # верхняя и нижняя доля страницы под колонтитулы

_TOC_HEADING = re.compile(
    r"(?i)^\s*(оглавление|содержание|краткое содержание|contents|table of contents|brief contents)\s*$")
_ENTRY = re.compile(
    r"^(?P<title>\S.{1,160}?)(?:\s*(?:\.\s?){2,}|\s*[…·_]{2,}|\s{2,}|\s)(?P<page>\d{1,4})\s*$")
_NUMBERING = re.compile(r"^(\d+(?:\.\d+){0,5})\.?\s")
_LEVEL1_WORD = re.compile(r"(?i)^(глава|chapter|часть|part|раздел|section|приложение|appendix)\b")
_COPYRIGHT = re.compile(
    r"(?i)isbn|©|\bcopyright\b|\bУДК\b|\bББК\b|library of congress|все права защищены|all rights reserved")
_PREFACE = re.compile(
    r"(?i)^(предисловие|введение|от автора|вступление|от издательства|благодарности|preface|foreword|"
    r"introduction|acknowledg\w*)\b")
_INDEX = re.compile(r"(?i)^(предметный указатель|алфавитный указатель|указатель|index|subject index)\b")
_BIBLIO = re.compile(
    r"(?i)^(список литературы|литература|библиография|рекомендуемая литература|bibliography|references|"
    r"further reading)\s*$")
_BACK_CHAPTER = re.compile(r"(?i)^(приложение|appendix|глава|chapter|часть|part)\b")
_SOFT = re.compile("[\u00ad\u200b\u200c\u200d\ufeff]")
_INDEX_TITLE = re.compile(r"(?:[,;]|,\s*\d[\d;,\s]*)$")


# --- чтение страниц ---------------------------------------------------------------------

def _read_pages(doc) -> list[dict]:
    pages = []
    for index in range(doc.page_count):
        page = doc[index]
        height = page.rect.height or 1.0
        lines, top, bottom = [], [], []
        try:
            blocks = page.get_text("blocks")
        except Exception:
            blocks = []
        blocks = sorted((b for b in blocks if len(b) >= 7 and b[6] == 0), key=lambda b: (round(b[1]), b[0]))
        for block in blocks:
            y0, y1, text = block[1], block[3], block[4]
            parts = [p.strip() for p in str(text).splitlines() if p.strip()]
            lines.extend(parts)
            if y1 <= height * ZONE:
                top.extend(parts)
            elif y0 >= height * (1 - ZONE):
                bottom.extend(parts)
        chars = sum(len(p) for p in lines)
        pages.append({"lines": lines, "top": top, "bottom": bottom, "chars": chars,
                      "text": " ".join(lines) if index < 12 else "",
                      "rows": toc_rows(page) if (index < TOC_SCAN_FRONT or index >= doc.page_count - TOC_SCAN_BACK) else []})
    return pages


def _printed_candidates(page: dict) -> set[int]:
    result = set()
    for line in page["top"] + page["bottom"]:
        s = line.strip()
        if re.fullmatch(r"\d{1,4}", s):
            result.add(int(s))
        elif len(s) <= 80:
            m = re.match(r"^(\d{1,4})\s+\S", s) or re.search(r"\S\s+(\d{1,4})$", s)
            if m:
                result.add(int(m.group(1)))
    return {n for n in result if 0 < n < 5000}


# --- оглавление: закладки ----------------------------------------------------------------

def _repair_levels(entries: list[dict]) -> list[dict]:
    previous = 0
    for entry in entries:
        level = max(1, int(entry["level"]))
        if level > previous + 1:
            level = previous + 1
        entry["level"] = previous = level
    return entries


def _bookmarks(doc) -> tuple[list[dict], int]:
    try:
        raw = doc.get_toc(simple=True)
    except Exception:
        raw = []
    entries = []
    for item in raw:
        if len(item) < 3:
            continue
        level, title, page = item[0], _SOFT.sub("", str(item[1])).strip(), item[2]
        if title and isinstance(page, int) and 1 <= page <= doc.page_count:
            entries.append({"level": level, "title": title, "page": page})
    return _repair_levels(entries), len(raw)


# --- оглавление: страницы «Оглавление» -----------------------------------------------------

def _level_of(title: str) -> int:
    match = _NUMBERING.match(title)
    if match:
        return match.group(1).count(".") + 1
    return 1


def _parse_toc_lines(lines: list[str]) -> list[dict]:
    entries, pending = [], None
    for line in lines:
        match = _ENTRY.match(line.strip())
        if not match:
            pending = line.strip() if 3 <= len(line.strip()) <= 100 else None
            continue
        title = re.sub(r"[\s.…·_]+$", "", _SOFT.sub("", match.group("title"))).strip()
        if len(title) < 2 or re.fullmatch(r"[\d\s.]+", title):
            pending = None
            continue
        if pending and title[0].islower():
            title = pending + " " + title
        pending = None
        entries.append({"level": _level_of(title), "title": title, "printed": int(match.group("page"))})
    return entries


def _monotone(entries: list[dict], key: str) -> list[dict]:
    """Оглавление идёт по возрастанию страниц: записи, нарушающие порядок, отбрасываются."""
    result, last = [], 0
    for entry in entries:
        if entry[key] >= last:
            result.append(entry)
            last = entry[key]
    return result


def _page_entries(page: dict) -> list[dict]:
    """Записи оглавления страницы. Строки по y берутся, только если обычный разбор не нашёл ничего."""
    entries = _parse_toc_lines(page["lines"])
    if len(entries) < 3 and page.get("rows"):
        alt = _parse_toc_lines(page["rows"])
        if len(alt) > len(entries):
            return alt
    return entries


def _split_runs(entries: list[dict], drop: int = 10) -> list[list[dict]]:
    """Краткое и подробное оглавление идут подряд: номера страниц возвращаются к началу книги."""
    runs: list[list[dict]] = [[]]
    for k, entry in enumerate(entries):
        if runs[-1]:
            prev = runs[-1][-1]["printed"]
            if entry["printed"] < prev - drop:
                nxt = entries[k + 1]["printed"] if k + 1 < len(entries) else None
                if nxt is None or nxt < prev - drop:
                    runs.append([])
        runs[-1].append(entry)
    return [r for r in runs if r]


def _find_text_toc(pages: list[dict]) -> tuple[list[dict], list[int]]:
    total = len(pages)
    scan = list(range(min(total, TOC_SCAN_FRONT))) + list(range(max(TOC_SCAN_FRONT, total - TOC_SCAN_BACK), total))
    counts = {i: len(_page_entries(pages[i])) for i in scan}
    start = None
    for i in scan:
        if any(_TOC_HEADING.match(line) for line in pages[i]["lines"][:4]):
            nxt = counts.get(i + 1, 0)
            if counts[i] >= 2 or nxt >= 3:
                start = i
                break
    if start is None:
        start = next((i for i in scan if counts[i] >= 8), None)
    if start is None:
        return [], []
    toc_pages = [start]
    j = start + 1
    while j < total and len(_page_entries(pages[j])) >= 3:
        toc_pages.append(j)
        j += 1
    entries = [e for i in toc_pages for e in _page_entries(pages[i])]
    runs = _split_runs(entries)
    best = max(range(len(runs)), key=lambda k: (len(runs[k]), k))
    return _monotone(runs[best], "printed"), toc_pages


def _junk_bookmarks(entries: list[dict]) -> bool:
    """Закладки-мусор: имена файлов вида `vvedenie_v_tehnologiu` вместо названий глав."""
    if len(entries) < MIN_TOC_ENTRIES:
        return False
    names = sum(1 for e in entries if " " not in e["title"] and "_" in e["title"])
    return names / len(entries) >= 0.5


def _text_toc_problem(entries: list[dict], toc_pages: list[int], total: int) -> str | None:
    """Разобранное «оглавление» на деле предметный указатель, листинг или мусор."""
    if len(entries) < MIN_TOC_ENTRIES:
        return None
    if toc_pages and total and toc_pages[0] >= 0.5 * total:
        return "index"
    index_like = sum(1 for e in entries if _INDEX_TITLE.search(e["title"]))
    if index_like / len(entries) >= 0.4:
        return "index"
    if len(entries) >= 5:
        top_page = Counter(e["printed"] for e in entries).most_common(1)[0][1]
        if top_page / len(entries) >= 0.4:
            return "same_page"
        if len({e["title"].lower() for e in entries}) / len(entries) < 0.7:
            return "repeated"
    return None


def _calibrate_offset(entries: list[dict], bookmarks: list[dict]) -> dict | None:
    """Смещение по закладкам: страница закладки минус напечатанный номер у одноимённых записей."""
    votes = Counter()
    for entry in entries:
        found = [b for b in bookmarks if _same_title(entry["title"], b["title"])]
        if len(found) == 1:
            votes[found[0]["page"] - entry["printed"]] += 1
    total = sum(votes.values())
    if total < 3:
        return None
    value, count = votes.most_common(1)[0]
    if count / total >= 0.5:
        return {"value": value, "source": "toc_match", "votes": count}
    return None


def _heading_on_page(page: dict, tokens: frozenset) -> bool:
    for line in page["lines"][:6]:
        line_tokens = normalize_tokens(line)
        if tokens and len(line_tokens) <= len(tokens) + 3 and len(tokens & line_tokens) / len(tokens) >= 0.8:
            return True
    return False


def _page_offset(pages: list[dict], entries: list[dict], toc_pages: list[int]) -> dict:
    pairs = Counter()
    total_pairs = 0
    for index, page in enumerate(pages):
        for number in _printed_candidates(page):
            pairs[(index + 1) - number] += 1
            total_pairs += 1
    if pairs:
        value, votes = pairs.most_common(1)[0]
        if votes >= max(3, 0.3 * len({i for i, p in enumerate(pages) if _printed_candidates(p)})):
            return {"value": value, "source": "printed_numbers", "votes": votes}
    votes = Counter()
    skip = set(toc_pages)
    for entry in entries[:25]:
        tokens = normalize_tokens(entry["title"])
        if not tokens:
            continue
        for delta in range(-3, 80):
            number = entry["printed"] + delta
            if 1 <= number <= len(pages) and (number - 1) not in skip and _heading_on_page(pages[number - 1], tokens):
                votes[delta] += 1
    if votes:
        value, count = votes.most_common(1)[0]
        if count >= 3:
            return {"value": value, "source": "title_match", "votes": count}
    return {"value": None, "source": None, "votes": 0}


def _same_title(a: str, b: str) -> bool:
    ta, tb = normalize_tokens(a), normalize_tokens(b)
    if not ta or not tb:
        return a.strip().lower() == b.strip().lower()
    return len(ta & tb) / min(len(ta), len(tb)) >= 0.7


def compare_toc(first: list[dict], second: list[dict], page_tolerance: int = 1) -> dict:
    """Сколько записей первого списка нашлось во втором по названию и на той же странице."""
    matched = pages_ok = 0
    for entry in first:
        candidates = [e for e in second if _same_title(entry["title"], e["title"])]
        if not candidates:
            continue
        other = min(candidates, key=lambda e: abs(int(entry["page"]) - int(e["page"])))
        matched += 1
        if abs(int(entry["page"]) - int(other["page"])) <= page_tolerance:
            pages_ok += 1
    return {"total": len(first), "matched": matched, "pages_ok": pages_ok}


# --- разметка страниц -------------------------------------------------------------------

def _running_headers(pages: list[dict]) -> list[dict]:
    texted = sum(1 for p in pages if p["chars"] >= 200)
    if texted < 8:
        return []
    counter, sample = Counter(), {}
    for page in pages:
        seen = set()
        for zone, lines in (("top", page["top"]), ("bottom", page["bottom"])):
            for line in lines:
                key = re.sub(r"\d+", "#", re.sub(r"\s+", " ", line.strip().lower()))
                if len(key) < 3 or not re.search(r"[^\W\d_]{3}", key) or (zone, key) in seen:
                    continue
                seen.add((zone, key))
                counter[(zone, key)] += 1
                sample.setdefault((zone, key), line.strip())
    threshold = max(5, int(0.3 * texted))
    found = [{"zone": zone, "text": sample[(zone, key)], "count": count}
             for (zone, key), count in counter.most_common(10) if count >= threshold]
    return found


def _classify(pages: list[dict], toc_pages: list[int], entries: list[dict]) -> list[str]:
    total = len(pages)
    kinds = ["body"] * total
    for i, page in enumerate(pages):
        if page["chars"] < 20:
            kinds[i] = "blank"
    if total and kinds[0] != "blank" and pages[0]["chars"] < 400:
        kinds[0] = "cover"
    for i in toc_pages:
        kinds[i] = "toc"
    for i in range(min(total, 12)):
        if kinds[i] == "body" and _COPYRIGHT.search(pages[i]["text"]):
            kinds[i] = "copyright"
    first_content = min((e["page"] - 1 for e in entries if not _PREFACE.match(e["title"])), default=None)
    for i in range(1, min(total, 8)):
        if kinds[i] == "body" and pages[i]["chars"] < 700 and (first_content is None or i < first_content):
            kinds[i] = "title"
    for i in range(min(total, 40)):
        if kinds[i] != "body" or not any(_PREFACE.match(line) for line in pages[i]["lines"][:3]):
            continue
        kinds[i] = "preface"
        if first_content is not None:
            j = i + 1
            while j < first_content and j < total and kinds[j] == "body":
                kinds[j] = "preface"
                j += 1
    mode = None
    for i in range(total // 2, total):
        head = pages[i]["lines"][:3]
        if any(_INDEX.match(line) for line in head):
            mode = "index"
        elif any(_BIBLIO.match(line) for line in head):
            mode = "bibliography"
        elif any(_BACK_CHAPTER.match(line) for line in head):
            mode = None
        if mode and kinds[i] == "body":
            kinds[i] = mode
    return kinds


# --- главная функция ---------------------------------------------------------------------

def extract_structure(path) -> dict:
    path = Path(path)
    result: dict = {
        "schema": SCHEMA, "pages_total": 0,
        "toc": {"source": None, "entries": [], "bookmarks": [], "text": [], "agree": None},
        "page_offset": {"value": None, "source": None, "votes": 0},
        "pages": [], "running_headers": [], "needs_review": True, "review_reasons": [],
    }
    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        result["error"] = f"не открывается: {exc}"
        result["review_reasons"] = ["file:unreadable"]
        return result
    with doc:
        if doc.needs_pass or doc.page_count <= 0:
            result["error"] = "зашифрован или пуст"
            result["review_reasons"] = ["file:unreadable"]
            return result
        total = doc.page_count
        bookmarks, bookmarks_raw = _bookmarks(doc)
        pages = _read_pages(doc)
    result["pages_total"] = total
    reasons: list[str] = []

    if _junk_bookmarks(bookmarks):
        bookmarks, bookmarks_raw = [], 0
        reasons.append("bookmarks:junk")

    has_text = sum(p["chars"] for p in pages) >= 200
    text_entries, toc_pages = ([], []) if not has_text else _find_text_toc(pages)
    problem = _text_toc_problem(text_entries, toc_pages, total)
    if problem:
        text_entries = []
    offset = _page_offset(pages, text_entries, toc_pages) if has_text else result["page_offset"]
    if text_entries and len(bookmarks) >= MIN_TOC_ENTRIES:
        calibrated = _calibrate_offset(text_entries, bookmarks)
        if calibrated:
            offset = calibrated
    result["page_offset"] = offset

    text_toc = []
    if text_entries and offset["value"] is not None:
        for entry in text_entries:
            page = entry["printed"] + offset["value"]
            if 1 <= page <= total:
                text_toc.append({"level": entry["level"], "title": entry["title"], "page": page})
        text_toc = _repair_levels(_monotone(text_toc, "page"))
    elif text_entries:
        reasons.append("offset:unknown")

    chosen, source = [], None
    if len(bookmarks) >= MIN_TOC_ENTRIES and bookmarks_raw and len(bookmarks) / bookmarks_raw >= 0.8:
        chosen, source = bookmarks, "bookmarks"
    elif len(text_toc) >= MIN_TOC_ENTRIES:
        chosen, source = text_toc, "text"
    elif len(bookmarks) >= MIN_TOC_ENTRIES:
        chosen, source = bookmarks, "bookmarks"
        reasons.append("toc:partial")
    agree = None
    if len(bookmarks) >= MIN_TOC_ENTRIES and len(text_toc) >= MIN_TOC_ENTRIES:
        short, long_ = (bookmarks, text_toc) if len(bookmarks) <= len(text_toc) else (text_toc, bookmarks)
        cmp = compare_toc(short, long_)  # доля от короткого списка: подробный текст против закладок глав
        agree = cmp["matched"] / cmp["total"] >= 0.5 and cmp["matched"] > 0 and cmp["pages_ok"] / cmp["matched"] >= 0.7
        if not agree:
            reasons.append("toc:mismatch")
    result["toc"] = {"source": source, "entries": chosen, "bookmarks": bookmarks, "text": text_toc, "agree": agree}
    if not chosen:
        reasons.append("toc:none")

    if has_text:
        kinds = _classify(pages, toc_pages, chosen)
        result["running_headers"] = _running_headers(pages)
        value = offset["value"]
        for index, page in enumerate(pages):
            printed = None
            if value is not None:
                wanted = (index + 1) - value
                if wanted in _printed_candidates(page):
                    printed = wanted
            result["pages"].append({"page": index + 1, "kind": kinds[index], "printed": printed})
    else:
        reasons.append("text:none")
        result["pages"] = [{"page": i + 1, "kind": "blank", "printed": None} for i in range(total)]
    result["review_reasons"] = reasons
    result["needs_review"] = bool(reasons)
    return result


# --- решения владельца ---------------------------------------------------------------------

def read_override(job_dir) -> dict:
    path = Path(job_dir) / OVERRIDE_NAME
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{OVERRIDE_NAME}: неверный JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{OVERRIDE_NAME}: ожидается объект с ключами {', '.join(OVERRIDE_KEYS)}")
    return data


def effective_structure(job) -> dict:
    """Оглавление, смещение и типы страниц задачи с решениями владельца."""
    artifact = job.read_artifact("structure") or {}
    toc = dict(artifact.get("toc") or {})
    offset = dict(artifact.get("page_offset") or {})
    pages = [dict(p) for p in artifact.get("pages") or []]
    override = read_override(job.dir)
    if isinstance(override.get("toc"), list):
        entries = [{"level": int(e.get("level", 1)), "title": str(e["title"]), "page": int(e["page"])}
                   for e in override["toc"] if isinstance(e, dict) and "title" in e and "page" in e]
        toc["entries"], toc["source"] = entries, "override"
    if isinstance(override.get("page_offset"), int):
        offset = {"value": override["page_offset"], "source": "override", "votes": 0}
    if isinstance(override.get("kinds"), dict):
        for page in pages:
            kind = override["kinds"].get(str(page["page"]))
            if kind in KINDS:
                page["kind"] = kind
    return {"toc": toc, "page_offset": offset, "pages": pages}
