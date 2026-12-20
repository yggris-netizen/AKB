"""Составление списка литературы по теме моделью с проверкой на выдуманные книги.

Модель только предлагает кандидатов. Каждый кандидат проверяется: по открытым каталогам
(`booksearch`) и по вашей базе (`golden.find_book`). Недостоверное не скрывается, а помечается.
Облачный запрос расходует дневной лимит; локальная модель лимитом не ограничена.
"""
from __future__ import annotations

import json
import re
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from datetime import date
from typing import Any, Callable, Iterable

from . import booksearch, golden
from .programs import valid_id

MIN_COUNT, MAX_COUNT = 5, 20
LEVELS = {"beginner": "начинающий", "intermediate": "средний уровень", "advanced": "продвинутый"}
TOPIC_MIN, TOPIC_MAX = 3, 200


class GenerationError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class LlmReply:
    text: str
    provider: str
    cloud: bool


# llm(prompt, allow_cloud) -> LlmReply; реализация подключается в api_v1
Llm = Callable[[str, bool], LlmReply]


def build_prompt(topic: str, level: str, count: int) -> str:
    return (
        f"Составь список из {count} книг и стандартов для самостоятельного изучения темы «{topic}». "
        f"Читатель: {LEVELS[level]}. Нужны книги разных ролей: core (основа), deepening (углубление), "
        "reference (справочник).\n"
        "Строгие правила:\n"
        "- Включай только книги, в существовании которых ты уверен. Лучше меньше, чем с выдумкой.\n"
        "- Не указывай ISBN, ссылки и номера страниц.\n"
        "- authors: фамилии и имена авторов латиницей, как в оригинале; original_title: название "
        "в оригинале; title: название в том виде, в каком книга обычно доступна читателю (русское "
        "издание, если оно есть).\n"
        "- year: год первого издания, целое число, если не уверен — null.\n"
        "- Ответь только JSON без пояснений в формате: "
        '{"books":[{"title":"","original_title":"","authors":[""],"year":0,"language":"ru или en",'
        '"role":"core|deepening|reference","topic":"раздел темы","why":"одна фраза: зачем читать"}]}'
    )


def _salvage(text: str, key: str = "books") -> dict | None:
    """Ответ оборван по длине: берём полные объекты книг до места обрыва."""
    marker = text.find(f'"{key}"')
    start = text.find("[", marker) if marker >= 0 else -1
    if start < 0:
        return None
    decoder, position, books = json.JSONDecoder(), start + 1, []
    while True:
        while position < len(text) and text[position] in " \n\r\t,":
            position += 1
        if position >= len(text) or text[position] != "{":
            break
        try:
            item, position = decoder.raw_decode(text, position)
        except ValueError:
            break
        books.append(item)
    return {key: books} if books else None


def _json_block(text: str, key: str = "books") -> Any:
    text = re.sub(r"```(?:json)?", "", text or "").strip()
    start, end = text.find("{"), text.rfind("}")
    if start < 0:
        raise GenerationError("Модель вернула ответ не в формате JSON", 502)
    if end > start:
        try:
            return json.loads(text[start:end + 1])
        except ValueError:
            pass
    salvaged = _salvage(text[start:], key)
    if salvaged is None:
        raise GenerationError("Модель вернула повреждённый JSON", 502)
    return salvaged


def _slug(text: str, used: set[str]) -> str:
    base = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:30] or "book"
    candidate, number = base, 2
    while candidate in used or not valid_id(candidate):
        candidate = f"{base[:26]}-{number}"
        number += 1
    used.add(candidate)
    return candidate


def parse_reply(text: str, limit: int, this_year: int) -> tuple[list[dict], int]:
    """Возвращает (кандидаты, число отброшенных записей). Отбрасываются неполные и дубли."""
    books = _json_block(text).get("books")
    if not isinstance(books, list):
        raise GenerationError("В ответе модели нет списка books", 502)
    result, dropped, seen, ids = [], 0, set(), set()
    for raw in books:
        if not isinstance(raw, dict):
            dropped += 1
            continue
        title = str(raw.get("title") or "").strip()
        original = str(raw.get("original_title") or "").strip()
        authors = [str(a).strip() for a in raw.get("authors") or [] if str(a).strip()] if isinstance(raw.get("authors"), list) else []
        key = booksearch._norm(original or title)
        role = raw.get("role")
        if not (title or original) or not authors or role not in golden.ROLES or key in seen:
            dropped += 1
            continue
        seen.add(key)
        year = raw.get("year")
        year = year if isinstance(year, int) and not isinstance(year, bool) and 1900 <= year <= this_year + 1 else None
        language = str(raw.get("language") or "").strip().lower()
        result.append({
            "id": _slug(original or title, ids), "title": title or original, "original_title": original,
            "authors": ", ".join(authors), "authors_list": authors, "year": year,
            "language": language if language in ("ru", "en") else "", "role": role,
            "topic": str(raw.get("topic") or "").strip()[:80], "why": str(raw.get("why") or "").strip()[:300]})
        if len(result) >= limit:
            break
    return result, dropped


def _words(text: str) -> list[str]:
    return [w for w in booksearch._norm(text).split() if len(w) >= 4][:4]


def auto_match(title: str, original_title: str) -> list[dict]:
    """Слова для поиска книги в базе по названию (русскому и оригинальному)."""
    alts: list[dict] = []
    for words in (_words(title), _words(original_title)):
        alt = {"title": words, "authors": []}
        if len(words) >= 2 and alt not in alts:
            alts.append(alt)
    return alts


def generate(topic: str, level: str, count: int, books: Iterable[Any], llm: Llm, allow_cloud: bool,
             fetch: booksearch.Fetch = booksearch.http_json, today: date | None = None) -> dict:
    topic = " ".join(str(topic).split())
    if not TOPIC_MIN <= len(topic) <= TOPIC_MAX:
        raise GenerationError(f"Тема: от {TOPIC_MIN} до {TOPIC_MAX} знаков")
    if level not in LEVELS:
        raise GenerationError("Уровень: beginner, intermediate или advanced")
    if not MIN_COUNT <= count <= MAX_COUNT:
        raise GenerationError(f"Число книг: от {MIN_COUNT} до {MAX_COUNT}")
    today = today or date.today()
    reply = llm(build_prompt(topic, level, count), allow_cloud)
    candidates, dropped = parse_reply(reply.text, count, today.year)
    books = list(books)

    def check(item: dict) -> dict:
        titles = [item["original_title"], item["title"]] if item["language"] != "ru" else [item["original_title"] or item["title"], item["title"]]
        verdict = booksearch.verify(titles, item["authors_list"], fetch)
        entry = {k: v for k, v in item.items() if k != "authors_list"}
        entry.update(check=verdict.check, source=verdict.source, source_url=verdict.source_url,
                     check_note=verdict.note, found_title=verdict.found_title, found_year=verdict.found_year)
        match = auto_match(entry["title"], entry["original_title"])
        book = golden.find_book({"match": match}, books)
        entry.update(in_base=bool(book), book_id=book.book_id if book else None,
                     base_title=book.title if book else None, match=match)
        return entry

    with ThreadPoolExecutor(max_workers=4) as pool:
        entries = list(pool.map(check, candidates))
    summary = {name: sum(1 for e in entries if e["check"] == name) for name in ("confirmed", "weak", "not_found", "unchecked")}
    summary["in_base"] = sum(1 for e in entries if e["in_base"])
    return {"topic": topic, "level": level, "provider": reply.provider, "cloud": reply.cloud,
            "dropped": dropped, "summary": summary, "entries": entries}


def draft_data(topic: str, level: str, provider: str, entries: list[dict], today: date) -> dict:
    """Содержимое файла списка-черновика из подтверждённых вами записей."""
    saved = []
    for item in entries:
        saved.append({
            "id": item["id"], "title": item["title"], "original_title": item.get("original_title", ""),
            "authors": item.get("authors", ""), "year": item.get("year"), "language": item.get("language", ""),
            "role": item["role"], "topic": item.get("topic", ""), "why": item.get("why", ""),
            "availability": "need_get", "license_note": "Лицензия и доступность не проверялись.",
            "check": item.get("check", ""), "source": item.get("source", ""), "source_url": item.get("source_url", ""),
            "match": auto_match(item["title"], item.get("original_title", ""))})
    return {"title": topic, "audience": LEVELS[level], "status": "draft",
            "note": f"Составлен моделью ({provider}) {today.isoformat()}, сверен с каталогами и отобран вручную. "
                    "Статус «подтверждено» значит только, что книга существует в каталоге; пригодность проверьте сами.",
            "entries": saved}
