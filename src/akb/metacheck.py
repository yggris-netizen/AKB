"""M3: проверка метаданных книги по её тексту (без доверия самооценке модели).

verify_metadata(meta, markdown) -> (status, reasons)
  status: 'auto_confirmed' - ВСЕ проверки пройдены;
          'needs_review'   - хотя бы одна не пройдена (reasons объясняет какая).
"""
from __future__ import annotations

import re

HEAD_CHARS = 30000          # где ищем титульные данные (начало книги)
TITLE_MIN_COVERAGE = 0.75   # доля значимых слов названия, найденных в тексте
MIN_WORD = 3
TITLE_PAGES = 5             # титул ищем на первых непустых страницах
TITLE_WINDOW = 2            # слова названия должны стоять рядом: окно = 2 * длина названия
YEAR_MIN, YEAR_MAX = 1950, 2030

_WORD = re.compile(r"[^\W\d_]+", re.UNICODE)
_PAGE = re.compile(r"<!-- PAGE \d+ -->")
_CYR = re.compile(r"[А-Яа-яЁё]")
_LAT = re.compile(r"[A-Za-z]")
_TOC_HEAD = re.compile(r"(?im)^[\s#*]*(содержание|оглавление|contents|table of contents)[\s*:]*$")
_TOC_LINE = re.compile(r"(?m)(?:\.\s?){4,}\s*\d+\s*$")


def _norm(s: str) -> str:
    return s.lower().replace("ё", "е")


def _words(s: str) -> list[str]:
    return [w for w in _WORD.findall(_norm(s)) if len(w) >= MIN_WORD]


def _stem(w: str) -> str:
    """Грубая основа для русских окончаний: сравниваем по первым 5 буквам."""
    return w[:5] if len(w) > 5 else w


def _script_share(text: str) -> tuple[int, int]:
    return len(_CYR.findall(text)), len(_LAT.findall(text))


def detect_language(text: str) -> str:
    c, l = _script_share(text)
    if c + l < 200:
        return "unknown"
    return "ru" if c >= l else "en"


def is_placeholder_title(title) -> bool:
    t = (title or "").strip()
    return (not t) or t.startswith("Неизвестно") or t.startswith("FAILED:")


def _title_pages(markdown: str) -> list[str]:
    """Первые непустые страницы без оглавления."""
    pages = [p for p in _PAGE.split(markdown[:HEAD_CHARS]) if p.strip()][:TITLE_PAGES]
    return [p for p in pages if not (_TOC_HEAD.search(p) or len(_TOC_LINE.findall(p)) >= 3)]


def _title_on_page(title_words: list[str], page: str) -> bool:
    """Слова названия идут по порядку и близко друг к другу."""
    want = [_stem(w) for w in title_words]
    have = [_stem(w) for w in _words(page)]
    size = len(want) * TITLE_WINDOW
    need = TITLE_MIN_COVERAGE * len(want)
    for start in range(len(have)):
        # длина общей подпоследовательности названия и окна
        row = [0] * (len(want) + 1)
        for h in have[start:start + size]:
            prev = 0
            for j, w in enumerate(want, 1):
                cur = row[j]
                row[j] = prev + 1 if h == w else max(row[j], row[j - 1])
                prev = cur
        if row[-1] >= need:
            return True
    return False


def _page_confirms(page: str, meta) -> bool:
    """На странице с названием есть фамилия хотя бы одного автора или год книги."""
    stems = {_stem(w) for w in _words(page)}
    for a in getattr(meta, "authors", None) or []:
        ws = _words(a or "")
        if ws and _stem(ws[-1]) in stems:
            return True
    year = getattr(meta, "year", None)
    return year is not None and bool(re.search(rf"(?<!\d){int(year)}(?!\d)", page))


def verify_metadata(meta, markdown: str) -> tuple[str, list[str]]:
    reasons: list[str] = []
    head = _PAGE.sub(" ", markdown[:HEAD_CHARS])
    head_n = _norm(head)
    head_words = set(_words(head))
    head_stems = {_stem(w) for w in head_words}

    title = getattr(meta, "title", "") or ""
    if is_placeholder_title(title):
        return "needs_review", ["title_placeholder"]

    # 1. Название: слова есть в начале книги и стоят вместе на одной из титульных страниц.
    tw = _words(title)
    if not tw:
        reasons.append("title_no_words")
    else:
        found = sum(1 for w in tw if _stem(w) in head_stems)
        if found / len(tw) < TITLE_MIN_COVERAGE:
            reasons.append(f"title_not_in_text({found}/{len(tw)})")
        else:
            pages = [p for p in _title_pages(markdown) if _title_on_page(tw, p)]
            if not pages:
                reasons.append("title_not_on_title_pages")
            elif not any(_page_confirms(p, meta) for p in pages):
                # реклама курса или другой книги: рядом нет ни автора, ни года
                reasons.append("title_page_without_author_or_year")

    # 2. Алфавит названия должен совпадать с языком текста книги.
    c, l = _script_share(head)
    book_lang = detect_language(head)
    t_cyr, t_lat = _script_share(title)
    if book_lang == "ru" and t_cyr == 0 and t_lat > 0:
        reasons.append("title_latin_in_russian_book")
    if book_lang == "en" and t_lat == 0 and t_cyr > 0:
        reasons.append("title_cyrillic_in_english_book")

    # 3. Язык в метаданных, если указан, не противоречит тексту.
    lang = (getattr(meta, "language", "") or "unknown").lower()
    if lang in ("ru", "en") and book_lang in ("ru", "en") and lang != book_lang:
        reasons.append(f"language_mismatch({lang}!={book_lang})")

    # 4. Авторы: у каждого фамилия (последнее слово) найдена в тексте.
    authors = [a for a in (getattr(meta, "authors", None) or []) if a and a.strip()]
    if not authors:
        reasons.append("authors_missing")
    else:
        for a in authors:
            ws = _words(a)
            if not ws or _stem(ws[-1]) not in head_stems:
                reasons.append(f"author_not_in_text({a})")
                break
        # латинские авторы в русской книге: фамилия на кириллице должна быть в тексте
        if book_lang == "ru" and all(_script_share(a)[0] == 0 for a in authors):
            reasons.append("authors_latin_in_russian_book")

    # 5. Год: задан, правдоподобен и встречается в тексте как отдельное число.
    year = getattr(meta, "year", None)
    if year is None:
        reasons.append("year_missing")
    elif not (YEAR_MIN <= int(year) <= YEAR_MAX):
        reasons.append(f"year_implausible({year})")
    elif not re.search(rf"(?<!\d){int(year)}(?!\d)", head_n):
        reasons.append(f"year_not_in_text({year})")

    return ("needs_review", reasons) if reasons else ("auto_confirmed", [])
