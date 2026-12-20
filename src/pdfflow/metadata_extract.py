"""Извлечение метаданных книги из самого PDF правилами (без моделей). Только чтение.

Поля: title, authors, year, edition, language, isbn, publisher. У каждого поля:
value, source (откуда взято) и confidence (high / medium / low). Чего не нашли, то None:
ничего не выдумывается. Решения владельца (metadata_override.json в папке задачи) имеют
приоритет: effective_metadata() накладывает их на найденное.
"""

from __future__ import annotations

import datetime
import json
import re
from pathlib import Path

try:
    import pymupdf
except ImportError:  # PyMuPDF до 1.24.3 импортируется как fitz
    import fitz as pymupdf  # type: ignore[no-redef]

from .known_books import normalize_tokens, title_similarity

SCHEMA = 1
FIELDS = ("title", "authors", "year", "edition", "language", "isbn", "publisher")
OVERRIDE_NAME = "metadata_override.json"

FRONT_PAGES = 12  # первые страницы: титул, оборот титула с ISBN и годом
BACK_PAGES = 6  # последние страницы: выходные данные иногда в конце
TITLE_PAGES = 4  # на каких страницах искать название

DASH = "‐-―"
_SEP = "[-" + DASH + " ]?"
_NOT_NEXT_DIGIT = "(?![-" + DASH + " ]?\\d)"
_ISBN13 = re.compile(r"(?<!\d)97[89](?:" + _SEP + r"\d){10}" + _NOT_NEXT_DIGIT)
_ISBN10 = re.compile(r"(?<!\d)\d(?:" + _SEP + r"\d){8}" + _SEP + r"[\dXx]" + _NOT_NEXT_DIGIT)
_ISBN_LABEL = re.compile(r"(?i)isbn(?:[-\s]?1[03])?\s*[:№]?")

_YEAR = r"(?:19[0-9]{2}|20[0-3][0-9])"
_YEAR_RE = re.compile(r"(?<!\d)(" + _YEAR + r")(?!\d)")
_COPYRIGHT_MARK = re.compile(r"(?i)©|\(c\)|copyright|авторские права")
_OTHER_YEAR_MARK = re.compile(r"(?i)издание|издательство|edition|published|год издания|издано")

_EDITION_NUM = re.compile(
    r"(?i)(?<!\d)(\d{1,2})\s*[-‐]?\s*(?:е|ое|st|nd|rd|th)?\s*(?:изд(?:ание|\.)|edition|ed\.)"
)
_EDITION_WORD = re.compile(
    r"(?i)\b(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth)\s+edition"
    r"|издание\s+(?:второе|третье|четвёртое|четвертое|пятое|шестое)"
    r"|(?:второе|третье|четвёртое|четвертое|пятое|шестое)\s+издание"
)
_PUBLISHER = re.compile(r"(?i)(?:издательство|publisher|published by|издатель)\s*[:«\"]?\s*([^\n\r]{3,60})")

_NAME_WORD = r"(?:[A-ZА-ЯЁ][a-zа-яё\-']+|[A-ZА-ЯЁ]\.)"
_NAME = re.compile(r"^" + _NAME_WORD + r"(?:\s+" + _NAME_WORD + r"){1,3}$")
_NOT_NAME_WORDS = frozenset(
    "edition издание press publishing publisher издательство volume том часть vol part "
    "second third fourth fifth first издательский дом learning machine guide "
    "york francisco boston monolith neural networks solutions modeling object language build "
    "intelligent systems your thinkers reveal interdisciplinary approach with leading sebastopol farnham cambridge london "
    "beijing москва санкт-петербург минск питер серия перевод перевел научный редактор "
    "руководитель заведующий предисловие foreword by".split()
)
_JUNK_AUTHOR = re.compile(r"(?i)^(admin|administrator|user|author|unknown|owner|pc|home|customer|windows user|\S+-pc)$")
_JUNK_TITLE_EXT = re.compile(r"(?i)\.(pdf|docx?|dotx?|indd|tex|odt|rtf|txt|qxd|ps|dvi|book|fm|pmd|mif|pptx?|xlsx?)$")
_AGE_MARK = re.compile(r"\s*\d{1,2}\+\s*\(В соответствии.*$|\s*\d{1,2}\+\s*$")
_INDEX_CODE = re.compile(r"^[А-ЯA-Z]\d{1,3}\s+|\s+[А-ЯA-Z]\d{1,3}$")
_INITIALS_PREFIX = re.compile(r"^(?:[А-ЯЁ][а-я]?\.\s?)+[А-ЯЁ][а-яё]+(?:,\s*(?:[А-ЯЁ][а-я]?\.\s?)+[А-ЯЁ][а-яё]+)*\s+(?=\S+\s+\S)")
_CITY_WORDS = (r"boston|farnham|sebastopol|beijing|cambridge|tokyo|new york|san francisco|london|москва|"
               r"санкт-петербург|минск|киев|харьков|екатеринбург|нижний новгород|воронеж|ростов-на-дону|самара")
_CITY_LINE = re.compile(r"(?i)^(?:(?:" + _CITY_WORDS + r")|[\s;,.\-–])+$")
_JUNK_LINE = re.compile(
    r"(?i)436-ФЗ|\b(ббк|удк)\b|^(посвящается|посвящаю|моей|моему|моим|dedicated|for my|to my)\b"
    r"|^(версия\s+от|перевел|перевод|заведующий|руководитель|научный|редактор|серия|original title|"
    r"издательство|рецензент|художник|translated|edited by|copyright|"
    r"оглавление|содержание|contents|table of contents|acknowledg|благодарност|"
    r"ведущий|художественный|главный|литературный)\b"
    r"|^(предисловие|введение|preface|foreword|глава|chapter|часть|part|указатель|index)\s*[\d.:]*$"
    r"|\bавтор книги\b|посвятивш|\b\d{2}\.\d{2}\.\d{4}\b|^и\s+(папе|маме|родителям)\b"
)
_BIBLIO = re.compile(
    r"[А-ЯA-Z]\d{1,3}\s+(?P<t>[^\n]{4,160}?)\.?\s+[—–-]\s+(?:СПб|М\.|Москва|Санкт-Петербург|Минск|Киев)"
)
_CUT_BIBLIO = re.compile(r"\s+/\s+|\s+:\s+(?:учебник|учебное пособие|пособие|монография)")
_ROLE_LINE = re.compile(
    r"(?i)перевод|перевел|редактор|корректор|верстк|дизайн|руководитель|заведующий|художник|"
    r"translat|edited|technical|reviewer|illustrat|cover design|предисловие|foreword"
)
_CYR = re.compile(r"[А-Яа-яЁё]")


def _field(value=None, source=None, confidence=None) -> dict:
    return {"value": value, "source": source, "confidence": confidence}


# --- ISBN -----------------------------------------------------------------------------

def isbn_valid(digits: str) -> bool:
    digits = digits.upper()
    if len(digits) == 10:
        if not re.fullmatch(r"\d{9}[\dX]", digits):
            return False
        total = sum((10 - i) * (10 if c == "X" else int(c)) for i, c in enumerate(digits))
        return total % 11 == 0
    if len(digits) == 13 and digits.isdigit() and digits[:3] in ("978", "979"):
        total = sum(int(c) * (1 if i % 2 == 0 else 3) for i, c in enumerate(digits))
        return total % 10 == 0
    return False


def _digits(text: str) -> str:
    return re.sub(r"[^0-9Xx]", "", text).upper()


def find_isbns(text: str) -> list[tuple[str, bool]]:
    """ISBN из текста в порядке появления: (цифры без разделителей, найден ли после слова ISBN)."""
    found: dict[str, bool] = {}
    for label in _ISBN_LABEL.finditer(text):
        tail = text[label.end(): label.end() + 40]
        for rx in (_ISBN13, _ISBN10):
            match = rx.search(tail)
            if match:
                digits = _digits(match.group())
                if isbn_valid(digits):
                    found[digits] = True
                    break
    for match in _ISBN13.finditer(text):
        digits = _digits(match.group())
        if isbn_valid(digits) and digits not in found:
            found[digits] = False
    return list(found.items())


def _isbn_pool(found: list[tuple[str, bool]], language: str | None) -> list[tuple[str, bool]]:
    """У русской книги в тексте бывает ISBN оригинала (978-0, 978-1...) и русского издания (978-5, 5-...).
    Для текста на русском берём сначала российские."""
    if language == "ru":
        local = [(d, flag) for d, flag in found if d.startswith("9785") or (len(d) == 10 and d[0] == "5")]
        if local:
            return local
    return found


def _pick_isbn(found: list[tuple[str, bool]], language: str | None = None) -> tuple[dict, list[str]]:
    if not found:
        return _field(), []
    pool = _isbn_pool(found, language)
    labeled = [d for d, flag in pool if flag]
    bare = [d for d, flag in pool if not flag]
    if labeled:
        confidence = "high" if len(set(labeled)) == 1 and not bare else "medium"
        value, source = labeled[0], "isbn_label"
    else:
        confidence = "medium" if len(bare) == 1 else "low"
        value, source = bare[0], "isbn_bare"
    alternatives = [d for d, _ in found if d != value]
    return _field(value, source, confidence), alternatives


# --- язык, год, издание, издатель ------------------------------------------------------

def detect_language_text(text: str) -> dict:
    cyr = len(re.findall(r"[А-Яа-яЁё]", text))
    lat = len(re.findall(r"[A-Za-z]", text))
    total = cyr + lat
    if total < 200:
        return _field()
    ratio = cyr / total
    if ratio >= 0.5:
        return _field("ru", "letter_ratio", "high" if ratio >= 0.8 else "medium")
    if ratio < 0.15:
        return _field("en", "letter_ratio", "high" if ratio < 0.05 else "medium")
    return _field("unknown", "letter_ratio", "low")


def find_year(text: str) -> dict:
    limit = datetime.date.today().year + 1
    marked: list[int] = []
    other: list[int] = []
    for line in text.splitlines():
        years = [int(y) for y in _YEAR_RE.findall(line) if int(y) <= limit]
        if not years:
            continue
        if _COPYRIGHT_MARK.search(line):
            marked += years
        elif _OTHER_YEAR_MARK.search(line):
            other += years
    if marked:
        return _field(max(marked), "copyright_line", "medium")
    if other:
        return _field(max(other), "edition_line", "low")
    return _field()


def find_edition(text: str) -> dict:
    match = _EDITION_NUM.search(text) or _EDITION_WORD.search(text)
    if match:
        return _field(" ".join(match.group().split()), "edition_text", "medium")
    return _field()


def find_publisher(text: str) -> dict:
    match = _PUBLISHER.search(text)
    if match:
        value = match.group(1).strip(" .,:;«»\"")
        if len(value) >= 3:
            return _field(value, "publisher_line", "low")
    return _field()


# --- название и авторы -----------------------------------------------------------------

def _meta_title_ok(title: str, file_stem: str) -> bool:
    title = (title or "").strip()
    if len(title) < 4 or title.isdigit():
        return False
    if re.fullmatch(r"<[0-9A-Fa-f\s]{8,}>", title):
        return False  # hex-строка из метаданных, не название
    low = title.lower()
    if low in {"untitled", "document", "title", "без названия"} or low.startswith("microsoft word"):
        return False
    if _JUNK_TITLE_EXT.search(title) or _JUNK_LINE.search(title) or _CITY_LINE.match(title):
        return False
    if file_stem and low == file_stem.lower():
        return False
    return True


def _meta_author_ok(author: str) -> bool:
    author = (author or "").strip()
    if len(author) < 4 or "@" in author or not re.search(r"[A-Za-zА-Яа-яЁё]", author):
        return False
    return not _JUNK_AUTHOR.match(author)


def _looks_like_title(text: str) -> bool:
    low = text.lower()
    if not 4 <= len(text) <= 140 or text.isdigit():
        return False
    letters = sum(ch.isalpha() for ch in text)
    if letters < 0.6 * len(text.replace(" ", "")):
        return False
    if "isbn" in low or "©" in text or "http" in low or "www." in low:
        return False
    return bool(re.search(r"[A-Za-zА-Яа-яЁё]{3}", text))


def _name_line(text: str) -> bool:
    parts = [p.strip() for p in re.split(r",|;|\sи\s|\sand\s|&", text) if p.strip()]
    if not parts:
        return False
    for part in parts:
        if not _NAME.match(part):
            return False
        if any(word.lower().strip(".'") in _NOT_NAME_WORDS for word in part.split()):
            return False
    return True


def _clean_line(text: str) -> str:
    """Убирает возрастную метку, индекс (Р56), инициалы авторов в начале строки."""
    biblio = _BIBLIO.search(text)
    if biblio:
        text = biblio.group("t")
    text = _CUT_BIBLIO.split(text)[0]
    text = _AGE_MARK.sub("", text).strip()
    text = _INDEX_CODE.sub("", text).strip()
    text = _INITIALS_PREFIX.sub("", text).strip()
    return text


def _title_line_ok(text: str) -> bool:
    if len(text) < 2 or _JUNK_LINE.search(text) or _CITY_LINE.match(text):
        return False
    if text[0] in "«\"\u201c" and len(text) > 60:  # цитата из рецензии
        return False
    if len(_ROLE_LINE.findall(text)) >= 2:
        return False  # перечень ролей выходных данных
    if _CYR.search(text) and not re.search(r"[A-Za-z]", text) and _name_line(text):
        return False  # строка с именем автора, а не названием
    if re.search(r"\b(and|with)\b", text) and _name_line(re.sub(r"\bwith\b", "and", text)):
        return False  # «Harold Abelson and Gerald Jay Sussman with Julie Sussman»
    return True


def _page_lines(page) -> list[tuple[float, str, float, float]]:
    lines = []
    for block in page.get_text("dict").get("blocks", []):
        if block.get("type") != 0:
            continue
        for line in block.get("lines", []):
            spans = line.get("spans", [])
            text = "".join(s.get("text", "") for s in spans).strip()
            if len(text) >= 2 and spans:
                size = max(s.get("size", 0) for s in spans)
                lines.append((size, text, line["bbox"][1], line["bbox"][3]))
    lines.sort(key=lambda item: item[2])
    return lines


def _page_candidate(lines, index: int) -> dict | None:
    """Название = группа соседних самых крупных строк; авторы = имена рядом (ниже, иначе выше)."""
    cleaned = []
    for size, text, top, bottom in lines:
        text = _clean_line(text)
        if text:
            cleaned.append((size, text, top, bottom))
    if sum(len(t) for _, t, _, _ in cleaned) < 15:
        return None
    usable = [item for item in cleaned if _title_line_ok(item[1])]
    if not usable:
        return None
    biggest = max(item[0] for item in usable)
    big = [item for item in usable if item[0] >= biggest * 0.85]
    anchor = next(item for item in big if item[0] == biggest)
    # соседние по вертикали крупные строки вокруг самой крупной
    run = [anchor]
    position = big.index(anchor)
    for item in big[position + 1:]:
        if item[2] - run[-1][3] <= 1.2 * biggest and len(run) < 4:
            run.append(item)
        else:
            break
    for item in reversed(big[:position]):
        if run[0][2] - item[3] <= 1.2 * biggest and len(run) < 4:
            run.insert(0, item)
        else:
            break
    title = " ".join(item[1] for item in run).strip(" .,;:-")
    if not _looks_like_title(title):
        return None
    first_top, last_bottom = run[0][2], run[-1][3]
    run_ids = {id(item) for item in run}
    below = [item for item in cleaned if item[2] >= last_bottom - 1 and id(item) not in run_ids]
    above = [item for item in cleaned if item[3] <= first_top + 1 and id(item) not in run_ids]
    authors = _name_lines(below[:8]) or _name_lines(above[-3:])
    return {"page": index + 1, "title": title, "authors": "; ".join(authors) if authors else None}


def _name_lines(items) -> list[str]:
    result, skip_next = [], False
    for size, text, _, _ in items:
        if _ROLE_LINE.search(text):
            skip_next = True
            continue
        if skip_next:
            skip_next = False
            continue
        if _name_line(text):
            result.append(text)
    return result[:3]


def find_biblio_title(text: str) -> str | None:
    """«Плас Дж. Вандер П37 Python для сложных задач. — СПб.: Питер, 2018» -> название."""
    match = _BIBLIO.search(text or "")
    if not match:
        return None
    title = match.group("t").strip(" .,;:-")
    return title if _looks_like_title(title) and len(normalize_tokens(title)) >= 2 else None


def _title_candidates(doc) -> list[dict]:
    result = []
    for index in range(min(doc.page_count, TITLE_PAGES)):
        candidate = _page_candidate(_page_lines(doc[index]), index)
        if candidate:
            result.append(candidate)
    return result


def _title_page_candidate(doc) -> dict | None:
    """Совместимость: лучший кандидат с учётом соседних страниц (см. _choose_candidate)."""
    return _choose_candidate(_title_candidates(doc))


def _choose_candidate(candidates: list[dict]) -> dict | None:
    """Первый кандидат по умолчанию. Заменяется только более полным названием с другой страницы,
    которое содержит все слова первого (обрывок «на Python» -> «Математика на Python»).
    agree=True, когда другая страница повторяет то же название."""
    if not candidates:
        return None
    best = dict(candidates[0])
    best_tokens = normalize_tokens(best["title"])
    for other in candidates[1:]:
        tokens = normalize_tokens(other["title"])
        if best_tokens and best_tokens < tokens and len(other["title"].split()) <= 14:
            best, best_tokens = dict(other), tokens
    agree = False
    alternatives = []
    for other in candidates:
        if other["title"] == best["title"]:
            continue
        sim = title_similarity(normalize_tokens(other["title"]), best_tokens)
        if sim >= 0.7:
            agree = True
        elif other["title"] not in alternatives and len(alternatives) < 2:
            alternatives.append(other["title"])
    if not best.get("authors"):
        for other in candidates:
            if other.get("authors") and title_similarity(normalize_tokens(other["title"]), best_tokens) >= 0.5:
                best["authors"] = other["authors"]
                break
    repeated = agree or sum(1 for c in candidates if c["title"] == best["title"]) > 1
    best["agree"] = bool(repeated and len(best_tokens) >= 3)
    best["alternatives"] = alternatives
    return best


def _pick_title(meta_title: str, file_stem: str, candidate: dict | None) -> tuple[dict, list[str]]:
    meta_ok = _meta_title_ok(meta_title, file_stem)
    cand = candidate["title"] if candidate else None
    if meta_ok and cand:
        similar = title_similarity(normalize_tokens(meta_title), normalize_tokens(cand)) >= 0.5
        if similar:
            return _field(meta_title.strip(), "pdf_meta+title_page", "high"), []
        return _field(meta_title.strip(), "pdf_meta", "medium"), [cand]
    if meta_ok:
        return _field(meta_title.strip(), "pdf_meta", "medium"), []
    if cand:
        confidence = "high" if candidate.get("agree") else "medium"
        return _field(cand, "title_page", confidence), []
    return _field(), []


def _pick_authors(meta_author: str, candidate: dict | None) -> dict:
    page_authors = candidate["authors"] if candidate else None
    if _meta_author_ok(meta_author):
        meta_tokens = {t for t in re.findall(r"\w+", meta_author.lower()) if len(t) >= 3}
        if page_authors:
            page_tokens = {t for t in re.findall(r"\w+", page_authors.lower()) if len(t) >= 3}
            if meta_tokens & page_tokens:
                return _field(meta_author.strip(), "pdf_meta+title_page", "high")
        return _field(meta_author.strip(), "pdf_meta", "medium")
    if page_authors:
        return _field(page_authors, "title_page", "low")
    return _field()


# --- главная функция -------------------------------------------------------------------

def _sample_text(doc) -> tuple[str, list[int]]:
    total = doc.page_count
    indexes = list(range(min(total, FRONT_PAGES)))
    indexes += [i for i in range(max(FRONT_PAGES, total - BACK_PAGES), total)]
    parts = []
    for index in indexes:
        try:
            parts.append(doc[index].get_text("text"))
        except Exception:
            continue
    return "\n".join(parts), [i + 1 for i in indexes]


def extract_metadata(path) -> dict:
    path = Path(path)
    result: dict = {"schema": SCHEMA, "fields": {name: _field() for name in FIELDS}, "isbn_alternatives": [],
                    "title_alternatives": [], "pages_scanned": [], "needs_review": True, "review_reasons": []}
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
        meta = doc.metadata or {}
        text, scanned = _sample_text(doc)
        candidate = _title_page_candidate(doc)

    fields = result["fields"]
    fields["title"], result["title_alternatives"] = _pick_title(meta.get("title") or "", path.stem, candidate)
    if not result["title_alternatives"] and candidate:
        result["title_alternatives"] = candidate.get("alternatives", [])
    biblio = find_biblio_title(text)
    current = fields["title"]
    if biblio and (current["value"] is None or len(normalize_tokens(current["value"])) < 2):
        if current["value"]:
            result["title_alternatives"] = [current["value"]] + result["title_alternatives"]
        fields["title"] = _field(biblio, "biblio_record", "medium")
    fields["authors"] = _pick_authors(meta.get("author") or "", candidate)
    fields["language"] = detect_language_text(text)
    isbns = find_isbns(text)
    fields["isbn"], result["isbn_alternatives"] = _pick_isbn(isbns, fields["language"]["value"])
    isbn_ambiguous = len({d for d, _ in _isbn_pool(isbns, fields["language"]["value"])}) > 1
    fields["year"] = find_year(text)
    fields["edition"] = find_edition(text)
    fields["publisher"] = find_publisher(text)
    result["pages_scanned"] = scanned

    reasons = []
    if len(text.strip()) < 50:
        reasons.append("text:none")
    if fields["title"]["confidence"] != "high":
        reasons.append("title:" + (fields["title"]["confidence"] or "none"))
    if fields["authors"]["value"] is None:
        reasons.append("authors:none")
    if isbn_ambiguous:
        reasons.append("isbn:multiple")
    if fields["language"]["value"] in (None, "unknown"):
        reasons.append("language:unknown")
    result["review_reasons"] = reasons
    result["needs_review"] = bool(reasons)
    return result


# --- решения владельца -----------------------------------------------------------------

def read_override(job_dir) -> dict:
    path = Path(job_dir) / OVERRIDE_NAME
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{OVERRIDE_NAME}: неверный JSON ({exc})") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{OVERRIDE_NAME}: ожидается объект {{\"поле\": значение}}")
    return data


def effective_metadata(job) -> dict:
    """Метаданные задачи с решениями владельца: {поле: {value, source, confidence}}."""
    artifact = job.read_artifact("metadata") or {}
    fields = {name: dict(value) for name, value in (artifact.get("fields") or {}).items()}
    for name, value in read_override(job.dir).items():
        if name in FIELDS:
            fields[name] = _field(value, "override", "high")
    return fields
