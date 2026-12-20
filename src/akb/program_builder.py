"""Сборка черновика учебной программы по книгам базы (двухшаговая).

Шаг 1 (модель): по оглавлениям выбранных книг предлагает уроки; разделы книг модель называет
номерами из оглавления, поэтому страницы берутся из самого оглавления, а не придумываются.
Шаг 2 (локальный поиск): по названию урока ищутся страницы в тех же книгах; найденный раздел
дописывается как дополнительное чтение, а если модель не выбрала ни одного годного раздела,
становится основным. Книги без оглавления (например, Head First) участвуют только через поиск:
модель даёт поисковые фразы на русском и английском, такие книги идут в доп. чтение первыми. Результат всегда черновик (`draft`): вопросы без эталонных ответов.
Основная база только читается.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date
from typing import Any, Iterable

from . import golden_gen
from .golden_gen import Llm, LlmReply
from .programs import valid_id

LEVELS = golden_gen.LEVELS
MIN_LESSONS, MAX_LESSONS = 3, 12
MAX_BOOKS = 8
MAX_TOC = 70            # разделов оглавления на книгу в запросе
MAX_SPAN = 30           # страниц в одном чтении
MAIN, EXTRA = "основное", "дополнительное"
QUESTIONS_PER_LESSON = 3
SEARCH_TOP = 4
PAGES_PER_HOUR = 6      # бюджет основного чтения урока
MIN_MAIN_PAGES, EXTRA_PAGES = 8, 18
MAX_EXTRA = 2           # дополнительных чтений из поиска на урок
MAX_QUERIES = 2         # поисковых фраз от модели на урок
NO_TOC_SPAN = 6         # страниц чтения вокруг найденной страницы в книге без оглавления


class BuildError(Exception):
    def __init__(self, message: str, status: int = 422):
        super().__init__(message)
        self.status = status


@dataclass(frozen=True)
class Section:
    index: int
    level: int
    title: str
    page: int


def load_sections(reader: Any, book_id: str) -> list[Section]:
    """Оглавление книги: только разделы уровней 1–2 с номером страницы."""
    try:
        items = reader.toc(book_id)
    except Exception:  # noqa: BLE001 - книга без оглавления просто не даёт разделов
        return []
    sections: list[Section] = []
    for item in items:
        level, title, page = getattr(item, "level", 9), str(getattr(item, "title", "")).strip(), getattr(item, "page", 0)
        if title and isinstance(page, int) and page >= 1 and level <= 2:
            sections.append(Section(len(sections), level, title, page))
        if len(sections) >= MAX_TOC:
            break
    return sections


def section_range(sections: list[Section], index: int) -> tuple[int, int]:
    """Страницы раздела: от его страницы до начала следующего раздела того же или высшего уровня."""
    current = sections[index]
    end = current.page + MAX_SPAN - 1
    for other in sections[index + 1:]:
        if other.level <= current.level and other.page > current.page:
            end = min(end, other.page - 1)
            break
    return current.page, max(current.page, min(end, current.page + MAX_SPAN - 1))


def section_of_page(sections: list[Section], page: int) -> int | None:
    """Раздел, в который попадает страница: самый поздний из начавшихся не позже неё."""
    best = None
    for section in sections:
        if section.page <= page and (best is None or (section.page, section.level) >= (sections[best].page, sections[best].level)):
            best = section.index
    return best


def build_prompt(topic: str, level: str, lessons: int, books: list[dict]) -> str:
    lines = [
        f"Составь план из {lessons} уроков по теме «{topic}». Читатель: {golden_gen.LEVELS[level]}.",
        "Урок опирается только на разделы приведённых ниже книг. Разделы указывай номерами из "
        "оглавления книги (число после #). Не выдумывай разделы и номера. В тексте practice и questions "
        "номера разделов не упоминай.",
        "Книги и их оглавления (формат: #номер уровень название, с. страница):",
    ]
    for book in books:
        if book["sections"]:
            lines.append(f"Книга {book['code']}: {book['title']}")
            lines += [f"  #{s.index} L{s.level} {s.title}, с. {s.page}" for s in book["sections"]]
        else:
            lines.append(f"Книга {book['code']}: {book['title']} (оглавления нет: в main/extra не указывай, "
                         "её страницы найдёт поиск по фразам search)")
    lines += [
        "Для каждого урока: title (название), hours (часы работы, целое 2–10), main (основное чтение: "
        "список {book, sections}), extra (дополнительное, можно пусто), practice (одно практическое "
        f"задание), questions (ровно {QUESTIONS_PER_LESSON} вопроса для самопроверки), search (2 короткие "
        "поисковые фразы по сути урока: первая на русском, вторая на английском).",
        'Ответь только JSON: {"lessons":[{"title":"","hours":5,"main":[{"book":"b1","sections":[0]}],'
        '"extra":[],"practice":"","questions":["","",""],"search":["",""]}]}',
    ]
    return "\n".join(lines)


_SECTION_MENTION = re.compile(r"\s+(?:из|в|по|см\.)?\s*раздел[а-я]*\s+#?\d+", re.IGNORECASE)


def clean_text(text: Any, limit: int) -> str:
    """Убирает ссылки вида «из раздела 36»: номера разделов нужны модели, читателю они ничего не говорят."""
    return _SECTION_MENTION.sub("", str(text or "")).strip()[:limit]


def _int_list(value: Any) -> list[int]:
    return [v for v in value if isinstance(v, int) and not isinstance(v, bool)] if isinstance(value, list) else []


def _readings(raw: Any, kind: str, books: dict[str, dict], warnings: list[str], lesson_no: int) -> list[dict]:
    result: list[dict] = []
    for item in raw if isinstance(raw, list) else []:
        book = books.get(item.get("book")) if isinstance(item, dict) else None
        if not book:
            warnings.append(f"Урок {lesson_no}: неизвестная книга в чтении, пропущено")
            continue
        for index in _int_list(item.get("sections")):
            if not 0 <= index < len(book["sections"]):
                warnings.append(f"Урок {lesson_no}: нет раздела #{index} в книге {book['code']}, пропущено")
                continue
            start, end = section_range(book["sections"], index)
            result.append({"book": book["code"], "from": start, "to": end, "kind": kind,
                           "title": book["sections"][index].title})
    return result


def _merge(readings: list[dict]) -> list[dict]:
    """Склеивает пересекающиеся и соседние диапазоны одной книги и вида; доп. чтение внутри основного убирается."""
    order: dict[str, int] = {}
    for r in readings:
        order.setdefault(r["book"], len(order))
    merged: list[dict] = []
    for r in sorted(readings, key=lambda x: (x["kind"] != MAIN, order[x["book"]], x["from"], x["to"])):
        last = merged[-1] if merged else None
        if last and last["book"] == r["book"] and last["kind"] == r["kind"] and r["from"] <= last["to"] + 1:
            last["to"] = max(last["to"], r["to"])
        else:
            merged.append(dict(r))
    mains = [r for r in merged if r["kind"] == MAIN]
    return [r for r in merged if r["kind"] == MAIN or not any(
        m["book"] == r["book"] and m["from"] <= r["from"] and r["to"] <= m["to"] for m in mains)]


def _fit(readings: list[dict], hours: float, number: int, warnings: list[str]) -> list[dict]:
    """Ограничивает объём чтения урока бюджетом страниц; лишнее сокращается с предупреждением."""
    budgets = {MAIN: max(MIN_MAIN_PAGES, int(hours * PAGES_PER_HOUR)), EXTRA: EXTRA_PAGES}
    left, out, cut = dict(budgets), [], False  # cut: сокращено основное чтение
    for r in readings:
        size = r["to"] - r["from"] + 1
        if left[r["kind"]] <= 0:
            cut = cut or r["kind"] == MAIN
            continue
        if size > left[r["kind"]]:
            r = dict(r, to=r["from"] + left[r["kind"]] - 1)
            size = left[r["kind"]]
            cut = cut or r["kind"] == MAIN
        left[r["kind"]] -= size
        out.append(r)
    if cut:
        warnings.append(f"Урок {number}: основное чтение сокращено до {budgets[MAIN]} страниц")
    return out


_LATIN = re.compile(r"[A-Za-z]")
_CYRILLIC = re.compile(r"[А-Яа-яЁё]")


def is_english(title: str) -> bool:
    """Грубо: в названии латиница и нет кириллицы."""
    return bool(_LATIN.search(title)) and not _CYRILLIC.search(title)


def queries_for(book: dict, phrases: list[str], title: str, topic: str) -> list[str]:
    """Порядок запросов поиска: фразы на языке книги первыми, затем остальные, затем название урока."""
    english = is_english(book["title"])
    same = [q for q in phrases if is_english(q) == english]
    other = [q for q in phrases if q not in same]
    return list(dict.fromkeys(same + other + [f"{title} {topic}"]))


def _overlaps(ranges: list[tuple[int, int]], start: int, end: int) -> bool:
    return any(a <= end and start <= b for a, b in ranges)


def _covers(readings: list[dict], book: str, page: int) -> bool:
    return any(r["book"] == book and r["from"] <= page <= r["to"] for r in readings)


def _search_pages(reader: Any, query: str, book_id: str) -> list[int]:
    result = reader.search(query, language=None, book_id=book_id, exclude_toc_and_index=True, top_k=SEARCH_TOP)
    return [h.page_num for h in result.hits if isinstance(getattr(h, "page_num", None), int)]


def build(topic: str, level: str, lessons: int, book_ids: Iterable[str], reader: Any, llm: Llm,
          allow_cloud: bool, today: date | None = None) -> dict:
    topic = " ".join(str(topic).split())
    if not golden_gen.TOPIC_MIN <= len(topic) <= golden_gen.TOPIC_MAX:
        raise BuildError(f"Тема: от {golden_gen.TOPIC_MIN} до {golden_gen.TOPIC_MAX} знаков")
    if level not in golden_gen.LEVELS:
        raise BuildError("Уровень: beginner, intermediate или advanced")
    if not MIN_LESSONS <= lessons <= MAX_LESSONS:
        raise BuildError(f"Число уроков: от {MIN_LESSONS} до {MAX_LESSONS}")
    ids = list(dict.fromkeys(book_ids))
    if not 1 <= len(ids) <= MAX_BOOKS:
        raise BuildError(f"Книг для программы: от 1 до {MAX_BOOKS}")
    today = today or date.today()
    catalog = {b.book_id: b for b in reader.books()}
    warnings: list[str] = []
    books: dict[str, dict] = {}
    for number, book_id in enumerate(ids, 1):
        info = catalog.get(book_id)
        if info is None:
            raise BuildError(f"Книга не найдена в базе: {book_id}", 404)
        sections = load_sections(reader, book_id)
        if not sections:
            warnings.append(f"У книги «{info.title}» нет разделов оглавления: уроки опираются только на поиск")
        books[f"b{number}"] = {"code": f"b{number}", "book_id": book_id, "title": info.title,
                               "authors": getattr(info, "authors", ""), "sections": sections}
    if not any(b["sections"] for b in books.values()):
        raise BuildError("Ни у одной из книг нет оглавления для построения плана")

    reply: LlmReply = llm(build_prompt(topic, level, lessons, list(books.values())), allow_cloud)
    raw = golden_gen._json_block(reply.text, "lessons").get("lessons")
    if not isinstance(raw, list) or not raw:
        raise golden_gen.GenerationError("В ответе модели нет списка уроков", 502)

    out_lessons, searched = [], 0
    used_extra: dict[str, list[tuple[int, int]]] = {}
    extra_count: dict[str, int] = {}
    for number, item in enumerate(raw[:lessons], 1):
        if not isinstance(item, dict) or not str(item.get("title") or "").strip():
            warnings.append(f"Урок {number}: нет названия, пропущен")
            continue
        title = str(item["title"]).strip()[:120]
        hours_raw = item.get("hours")
        hours = float(min(10, max(1, hours_raw))) if isinstance(hours_raw, (int, float)) and not isinstance(hours_raw, bool) else 5.0
        main = _readings(item.get("main"), MAIN, books, warnings, number)
        extra = _readings(item.get("extra"), EXTRA, books, warnings, number)
        # шаг 2: поиск страниц по названию урока в каждой книге
        phrases = [clean_text(q, 120) for q in item.get("search") or [] if clean_text(q, 120)][:MAX_QUERIES] \
            if isinstance(item.get("search"), list) else []
        found: list[dict] = []
        for book in books.values():
            pages: list[int] = []
            try:
                for query in queries_for(book, phrases, title, topic):
                    pages = _search_pages(reader, query, book["book_id"])
                    if pages:
                        break
            except Exception as error:  # noqa: BLE001
                warnings.append(f"Урок {number}: поиск по книге {book['code']} не выполнен ({type(error).__name__})")
                continue
            if not pages:
                continue
            if book["sections"]:
                index = section_of_page(book["sections"], pages[0])
                if index is None:
                    continue
                start, end = section_range(book["sections"], index)
                found.append({"book": book["code"], "from": start, "to": end, "title": book["sections"][index].title})
            else:  # у книги нет оглавления: читаем несколько страниц от найденной
                found.append({"book": book["code"], "from": pages[0], "to": pages[0] + NO_TOC_SPAN - 1, "title": ""})
        if not main and found:
            main = [dict(f, kind=MAIN) for f in found[:2]]
            searched += len(main)
            warnings.append(f"Урок {number}: основное чтение найдено поиском, модель не выбрала годных разделов")
        else:
            chosen, added = main + extra, 0
            # книги без оглавления первыми (иначе они не попадают никуда), затем реже использованные
            found.sort(key=lambda f: (bool(books[f["book"]]["sections"]), extra_count.get(f["book"], 0)))
            for f in found:
                if added >= MAX_EXTRA:
                    break
                if (_overlaps(used_extra.get(f["book"], []), f["from"], f["to"]) or _covers(chosen, f["book"], f["from"])
                        or any(e["book"] == f["book"] for e in extra)):
                    continue
                extra.append(dict(f, kind=EXTRA))
                used_extra.setdefault(f["book"], []).append((f["from"], f["to"]))
                extra_count[f["book"]] = extra_count.get(f["book"], 0) + 1
                searched += 1
                added += 1
        readings = _fit(_merge(main + extra), hours, number, warnings)
        if not any(r["kind"] == MAIN for r in readings):
            warnings.append(f"Урок {number} «{title}»: нет чтения в книгах базы, пропущен")
            continue
        first = next(r for r in readings if r["kind"] == MAIN)
        questions = [clean_text(q, 300) for q in item.get("questions") or [] if clean_text(q, 300)][:QUESTIONS_PER_LESSON] \
            if isinstance(item.get("questions"), list) else []
        out_lessons.append({
            "id": f"l{len(out_lessons) + 1:02d}", "group": f"Неделя {len(out_lessons) + 1}", "title": title,
            "hours": hours,
            "readings": [{"book": r["book"], "from": r["from"], "to": r["to"], "kind": r["kind"]} for r in readings],
            "practice": clean_text(item.get("practice"), 300),
            "questions": [{"text": q, "answer": "", "pages": f"{first['book']}:{first['from']}-{first['to']}",
                           "note": "Черновик: вопрос составила модель, эталонного ответа нет"} for q in questions]})
    used_books = {r["book"] for l in out_lessons for r in l["readings"]}
    for book in books.values():
        if out_lessons and book["code"] not in used_books:
            warnings.append(f"Книга «{book['title']}» не попала ни в один урок: поиск не нашёл подходящих страниц")
    if not out_lessons:
        raise BuildError("Из ответа модели не получилось ни одного урока с чтением в книгах базы", 502)
    program = {
        "version": f"draft-{today.isoformat()}", "status": "draft", "topic": topic, "level": golden_gen.LEVELS[level],
        "generated": {"provider": reply.provider, "date": today.isoformat(),
                      "note": "Черновик: структуру предложила модель, страницы взяты из оглавлений и локального поиска"},
        "books": {b["code"]: ["", b["title"], b["book_id"]] for b in books.values()},
        "lessons": out_lessons}
    validate(program)
    return {"program": program, "warnings": warnings, "provider": reply.provider, "cloud": reply.cloud,
            "summary": {"lessons": len(out_lessons), "readings": sum(len(l["readings"]) for l in out_lessons),
                        "from_search": searched}}


def validate(program: Any) -> None:
    """Проверяет структуру программы перед сохранением."""
    if not isinstance(program, dict):
        raise BuildError("Программа: ожидался объект")
    books = program.get("books")
    if not isinstance(books, dict) or not books:
        raise BuildError("Программа: нет книг")
    for code, value in books.items():
        if not re.fullmatch(r"[A-Za-z0-9_-]{1,20}", str(code)) or not isinstance(value, list) or len(value) < 2:
            raise BuildError(f"Программа: некорректная запись книги «{code}»")
    lessons = program.get("lessons")
    if not isinstance(lessons, list) or not lessons or len(lessons) > 40:
        raise BuildError("Программа: нет уроков")
    seen = set()
    for lesson in lessons:
        if not isinstance(lesson, dict) or not valid_id(lesson.get("id")) or lesson["id"] in seen:
            raise BuildError("Программа: некорректный или повторяющийся id урока")
        seen.add(lesson["id"])
        if not str(lesson.get("title") or "").strip():
            raise BuildError(f"Урок {lesson['id']}: нет названия")
        readings = lesson.get("readings")
        if not isinstance(readings, list) or not readings:
            raise BuildError(f"Урок {lesson['id']}: нет чтения")
        for r in readings:
            ok = (isinstance(r, dict) and r.get("book") in books and r.get("kind") in (MAIN, EXTRA)
                  and all(isinstance(r.get(k), int) and not isinstance(r.get(k), bool) for k in ("from", "to"))
                  and 1 <= r["from"] <= r["to"])
            if not ok:
                raise BuildError(f"Урок {lesson['id']}: некорректное чтение")
        if not all(isinstance(q, dict) and str(q.get("text") or "").strip() for q in lesson.get("questions", [])):
            raise BuildError(f"Урок {lesson['id']}: некорректные вопросы")
