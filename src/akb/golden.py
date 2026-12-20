"""«Золотой список»: рекомендованные книги для учебной программы (рекомендатель, без скачивания).

Список лежит в файле `learning/golden/<id>.json`. Для каждой книги указано, как найти её в базе
(`match`) и как её получить, если в базе нет (`availability`). Статус «есть в базе» определяется
сверкой с каталогом основной базы, которая только читается. Файл списка помечается `draft`,
пока владелец его не проверил.
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Iterable

from .programs import valid_id

ROLES = ("core", "deepening", "reference")
AVAILABILITY = ("open_check", "need_get")
LIST_STATUSES = ("draft", "reviewed")
IN_BASE = "in_base"
CHECKS = ("", "confirmed", "weak", "not_found", "unchecked")


class GoldenError(Exception):
    """Ошибка списка; `status` — код для HTTP-ответа."""

    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


def _norm(text: object) -> str:
    return str(text or "").lower().replace("ё", "е")


def _text(value: object, field: str, where: str, required: bool = False) -> str:
    if value is None or value == "":
        if required:
            raise GoldenError(f"{where}: нет поля «{field}»", 500)
        return ""
    if not isinstance(value, str):
        raise GoldenError(f"{where}: поле «{field}» должно быть строкой", 500)
    return value.strip()


def _alternatives(raw: object, where: str) -> list[dict[str, list[str]]]:
    if raw in (None, []):
        return []
    if not isinstance(raw, list):
        raise GoldenError(f"{where}: «match» должен быть списком", 500)
    result = []
    for alt in raw:
        if not isinstance(alt, dict):
            raise GoldenError(f"{where}: вариант «match» должен быть объектом", 500)
        item = {}
        for key in ("title", "authors"):
            words = alt.get(key, [])
            if not isinstance(words, list) or not all(isinstance(w, str) and w.strip() for w in words):
                raise GoldenError(f"{where}: «match.{key}» должен быть списком слов", 500)
            item[key] = [_norm(w).strip() for w in words]
        if not item["title"] and not item["authors"]:
            raise GoldenError(f"{where}: пустой вариант «match»", 500)
        result.append(item)
    return result


def _check(value: object, where: str) -> str:
    value = _text(value, "check", where)
    if value not in CHECKS:
        raise GoldenError(f"{where}: проверка должна быть одна из: {', '.join(c for c in CHECKS if c)}", 500)
    return value


def parse(data: Any, list_id: str) -> dict:
    """Проверяет содержимое файла списка и приводит записи к единому виду."""
    if not isinstance(data, dict):
        raise GoldenError("Список: ожидался объект", 500)
    where = f"Список {list_id}"
    status = _text(data.get("status"), "status", where) or "draft"
    if status not in LIST_STATUSES:
        raise GoldenError(f"{where}: статус должен быть один из: {', '.join(LIST_STATUSES)}", 500)
    raw_entries = data.get("entries")
    if not isinstance(raw_entries, list) or not raw_entries:
        raise GoldenError(f"{where}: нет записей «entries»", 500)
    entries, seen = [], set()
    for number, raw in enumerate(raw_entries, 1):
        if not isinstance(raw, dict):
            raise GoldenError(f"{where}: запись {number} должна быть объектом", 500)
        entry_id = _text(raw.get("id"), "id", f"{where}, запись {number}", required=True)
        spot = f"{where}, запись «{entry_id}»"
        if not valid_id(entry_id):
            raise GoldenError(f"{spot}: некорректный id", 500)
        if entry_id in seen:
            raise GoldenError(f"{spot}: повторяющийся id", 500)
        seen.add(entry_id)
        role = _text(raw.get("role"), "role", spot, required=True)
        availability = _text(raw.get("availability"), "availability", spot, required=True)
        if role not in ROLES:
            raise GoldenError(f"{spot}: роль должна быть одна из: {', '.join(ROLES)}", 500)
        if availability not in AVAILABILITY:
            raise GoldenError(f"{spot}: доступность должна быть одна из: {', '.join(AVAILABILITY)}", 500)
        entries.append({
            "id": entry_id,
            "title": _text(raw.get("title"), "title", spot, required=True),
            "authors": _text(raw.get("authors"), "authors", spot),
            "language": _text(raw.get("language"), "language", spot),
            "role": role, "topic": _text(raw.get("topic"), "topic", spot),
            "why": _text(raw.get("why"), "why", spot),
            "availability": availability,
            "license_note": _text(raw.get("license_note"), "license_note", spot),
            "original_title": _text(raw.get("original_title"), "original_title", spot),
            "year": raw["year"] if isinstance(raw.get("year"), int) and not isinstance(raw.get("year"), bool) else None,
            "check": _check(raw.get("check"), spot),
            "source": _text(raw.get("source"), "source", spot),
            "source_url": _text(raw.get("source_url"), "source_url", spot),
            "match": _alternatives(raw.get("match"), spot),
        })
    return {"id": list_id, "title": _text(data.get("title"), "title", where, required=True),
            "audience": _text(data.get("audience"), "audience", where),
            "note": _text(data.get("note"), "note", where), "status": status, "entries": entries}


def load(path: Path, list_id: str) -> dict:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8-sig"))
    except FileNotFoundError:
        raise GoldenError("Список не найден", 404) from None
    except (OSError, ValueError) as error:
        raise GoldenError(f"Файл списка не читается: {error}", 500) from None
    return parse(data, list_id)


def list_path(folder: Path, list_id: str) -> Path:
    if not valid_id(list_id):
        raise GoldenError("Некорректный id списка")
    return Path(folder) / f"{list_id}.json"


def new_draft_id(folder: Path, today: str) -> str:
    """Свободный id черновика: gen-ГГГГММДД-N."""
    for number in range(1, 1000):
        candidate = f"gen-{today}-{number}"
        if not (Path(folder) / f"{candidate}.json").exists():
            return candidate
    raise GoldenError("Слишком много черновиков за день", 409)


def save(folder: Path, list_id: str, data: dict) -> dict:
    """Записывает новый список (существующий не перезаписывается). Данные проверяются разбором."""
    path = list_path(folder, list_id)
    parsed = parse(data, list_id)
    Path(folder).mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8", newline="\n") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=1)
    except FileExistsError:
        raise GoldenError("Список с таким id уже есть", 409) from None
    return parsed


def available(folder: Path) -> list[str]:
    folder = Path(folder)
    if not folder.is_dir():
        return []
    return sorted(p.stem for p in folder.glob("*.json") if valid_id(p.stem))


def find_book(entry: dict, books: Iterable[Any]) -> Any | None:
    """Первая книга базы, подходящая под любой вариант `match` (слова ищутся внутри названия и авторов)."""
    books = [b for b in books if getattr(b, "quality_status", "") != "excluded"]
    for alt in entry["match"]:
        for book in books:
            title, authors = _norm(book.title), _norm(book.authors)
            if all(w in title for w in alt.get("title", [])) and all(w in authors for w in alt.get("authors", [])):
                return book
    return None


def resolve(golden: dict, books: Iterable[Any]) -> dict:
    """Добавляет к записям статус: in_base, open_check или need_get, и найденную книгу."""
    books = list(books)
    summary = {IN_BASE: 0, "open_check": 0, "need_get": 0}
    entries = []
    for entry in golden["entries"]:
        book = find_book(entry, books)
        status = IN_BASE if book else entry["availability"]
        summary[status] += 1
        item = {k: v for k, v in entry.items() if k not in ("match", "availability")}
        item.update(status=status, book_id=book.book_id if book else None,
                    base_title=book.title if book else None,
                    base_authors=book.authors if book else None)
        entries.append(item)
    summary["total"] = len(entries)
    return {**{k: v for k, v in golden.items() if k != "entries"}, "summary": summary, "entries": entries}
