"""Проверка существования книги по открытым библиографическим каталогам (Open Library, Crossref).

Модель может выдумать книгу, поэтому каждая запись сверяется с каталогом: совпадают ли название
и фамилия автора. Результат: confirmed (название и автор найдены), weak (найдено только название),
not_found (каталоги ответили, но такой книги нет), unchecked (каталоги недоступны, проверка не
выполнена). Недоступность каталога никогда не выдаётся за «не найдено».
Сетевой вызов передаётся параметром `fetch`, чтобы тесты шли без интернета.
"""
from __future__ import annotations

import difflib
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import asdict, dataclass
from typing import Any, Callable

Fetch = Callable[[str], Any]
USER_AGENT = "AKB-local-learning-base/1.0 (personal study project)"
CONFIRMED, WEAK, NOT_FOUND, UNCHECKED = "confirmed", "weak", "not_found", "unchecked"


@dataclass(frozen=True)
class Verdict:
    check: str
    source: str = ""
    source_url: str = ""
    found_title: str = ""
    found_authors: str = ""
    found_year: int | None = None
    note: str = ""

    def as_dict(self) -> dict:
        return asdict(self)


def http_json(url: str, timeout: float = 8.0) -> Any:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Accept": "application/json"})
    with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 (только https-адреса каталогов)
        return json.loads(response.read().decode("utf-8"))


def _norm(text: object) -> str:
    text = str(text or "").lower().replace("ё", "е")
    return re.sub(r"\s+", " ", re.sub(r"[^\w]+", " ", text)).strip()


def title_matches(wanted: str, found: str) -> bool:
    a, b = _norm(wanted), _norm(found)
    if not a or not b:
        return False
    if a == b:
        return True
    short, long_ = (a, b) if len(a) <= len(b) else (b, a)
    if len(short.split()) >= 2 and long_.startswith(short):  # подзаголовок в каталоге
        return True
    return difflib.SequenceMatcher(None, a, b).ratio() >= 0.88


def surnames(authors: list[str]) -> list[str]:
    result = []
    for author in authors:
        parts = _norm(author).split()
        if parts:
            result.append(parts[-1])
    return result


def authors_match(wanted: list[str], found: list[str]) -> bool:
    """Хотя бы одна фамилия из ответа модели есть среди авторов каталога."""
    haystack = " ".join(_norm(name) for name in found)
    return any(name and name in haystack.split() for name in surnames(wanted))


def _openlibrary(title: str, authors: list[str], fetch: Fetch) -> list[dict]:
    query = {"title": title, "limit": "6", "fields": "key,title,author_name,first_publish_year"}
    data = None
    if authors:  # сначала с автором, при пустом ответе — только по названию (написание имени бывает разным)
        data = fetch("https://openlibrary.org/search.json?" + urllib.parse.urlencode({**query, "author": authors[0]}))
    if not (data or {}).get("docs"):
        data = fetch("https://openlibrary.org/search.json?" + urllib.parse.urlencode(query))
    items = []
    for doc in (data or {}).get("docs", []):
        key = str(doc.get("key") or "")
        items.append({"title": str(doc.get("title") or ""), "authors": [str(a) for a in doc.get("author_name") or []],
                      "year": doc.get("first_publish_year") if isinstance(doc.get("first_publish_year"), int) else None,
                      "url": f"https://openlibrary.org{key}" if key.startswith("/") else ""})
    return items


def _crossref(title: str, authors: list[str], fetch: Fetch) -> list[dict]:
    text = " ".join([title, *authors[:1]])
    query = {"query.bibliographic": text, "rows": "6", "select": "title,author,issued,DOI"}
    data = fetch("https://api.crossref.org/works?" + urllib.parse.urlencode(query))
    items = []
    for doc in ((data or {}).get("message") or {}).get("items", []):
        names = [" ".join(filter(None, [a.get("given"), a.get("family")])) for a in doc.get("author") or [] if isinstance(a, dict)]
        parts = ((doc.get("issued") or {}).get("date-parts") or [[None]])[0]
        doi = str(doc.get("DOI") or "")
        items.append({"title": " ".join(doc.get("title") or []), "authors": names,
                      "year": parts[0] if parts and isinstance(parts[0], int) else None,
                      "url": f"https://doi.org/{doi}" if doi else ""})
    return items


SOURCES: tuple[tuple[str, Callable[[str, list[str], Fetch], list[dict]]], ...] = (
    ("Open Library", _openlibrary), ("Crossref", _crossref))


def verify(titles: list[str], authors: list[str], fetch: Fetch = http_json) -> Verdict:
    """titles — названия для поиска (оригинальное и переведённое); authors — авторы латиницей."""
    titles = [t for t in dict.fromkeys(t.strip() for t in titles) if t]
    if not titles:
        return Verdict(NOT_FOUND, note="не указано название")
    best_weak: Verdict | None = None
    answered, failed = 0, 0
    for source, search in SOURCES:
        try:
            batches = [search(title, authors, fetch) for title in titles[:2]]
        except (urllib.error.URLError, TimeoutError, OSError, ValueError):
            failed += 1
            continue
        answered += 1
        for item in (i for batch in batches for i in batch):
            if not any(title_matches(t, item["title"]) for t in titles):
                continue
            verdict = Verdict(CONFIRMED if authors and authors_match(authors, item["authors"]) else WEAK,
                              source, item["url"], item["title"], ", ".join(item["authors"]), item["year"],
                              "" if authors and authors_match(authors, item["authors"]) else "автор не совпал или не указан")
            if verdict.check == CONFIRMED:
                return verdict
            best_weak = best_weak or verdict
    if best_weak:
        return best_weak
    if answered == 0:
        return Verdict(UNCHECKED, note="каталоги недоступны, проверка не выполнена")
    return Verdict(NOT_FOUND, note="в каталогах не найдено, возможно выдумка" if not failed
                   else "найдено не везде: часть каталогов недоступна")
