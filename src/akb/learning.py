"""Прогресс обучения: файл data/learning/progress.json и расчёты по нему.

Общий код для страницы Streamlit (ui/learn_core.py) и веб-API (api_v1.py).
Основная база здесь не используется.
"""
from __future__ import annotations

import json
import os
import shutil
import threading
from datetime import datetime
from pathlib import Path

GRADES = {"верно": 1.0, "частично": 0.5, "неверно": 0.0}
_LOCK = threading.Lock()


def load_progress(path: Path) -> dict:
    path = Path(path)
    if not path.exists():
        return {"lessons": {}}
    # Повреждённый файл не заменяем пустым: ошибка должна быть видна.
    return json.loads(path.read_text(encoding="utf-8-sig"))


def save_progress(path: Path, progress: dict) -> None:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(progress, ensure_ascii=False, indent=1), encoding="utf-8")
    if path.exists():
        shutil.copy2(path, path.with_suffix(".bak"))
    os.replace(tmp, path)


def lesson_state(progress: dict, lesson_id: str) -> dict:
    state = progress["lessons"].setdefault(lesson_id, {})
    for key, empty in (("read", []), ("answers", {}), ("grades", {}),
                       ("hours", 0.0), ("practice_done", False), ("notes", "")):
        state.setdefault(key, empty)
    return state


def update(path: Path, lesson_id: str, field: str, value, key: str | None = None) -> None:
    """Читает свежий прогресс, меняет одно значение и сохраняет."""
    progress = load_progress(path)
    state = lesson_state(progress, lesson_id)
    if key is None:
        state[field] = value
    else:
        state[field][key] = value
    state["updated"] = datetime.now().isoformat(timespec="seconds")
    save_progress(path, progress)


def set_read(path: Path, lesson_id: str, page_id: str, done: bool) -> None:
    read = set(lesson_state(load_progress(path), lesson_id)["read"])
    read.add(page_id) if done else read.discard(page_id)
    update(path, lesson_id, "read", sorted(read))


def apply_changes(path: Path, lesson_id: str, *, pages: dict[str, bool] | None = None,
                  answers: dict[str, str] | None = None, grades: dict[str, str | None] | None = None,
                  hours: float | None = None, practice_done: bool | None = None,
                  notes: str | None = None) -> dict:
    """Несколько изменений урока за одно чтение и одну запись файла (веб-интерфейс)."""
    with _LOCK:
        progress = load_progress(path)
        progress.setdefault("lessons", {})
        state = lesson_state(progress, lesson_id)
        if pages:
            read = set(state["read"])
            for page_id, done in pages.items():
                read.add(page_id) if done else read.discard(page_id)
            state["read"] = sorted(read)
        for key, text in (answers or {}).items():
            state["answers"][str(key)] = text
        for key, grade in (grades or {}).items():
            if grade is None:
                state["grades"].pop(str(key), None)
            else:
                state["grades"][str(key)] = grade
        if hours is not None:
            state["hours"] = float(hours)
        if practice_done is not None:
            state["practice_done"] = bool(practice_done)
        if notes is not None:
            state["notes"] = notes
        state["updated"] = datetime.now().isoformat(timespec="seconds")
        save_progress(path, progress)
        return state


def pages_of(lesson: dict, kind: str | None = None) -> list[tuple[str, int, str]]:
    return [(r["book"], p, r["kind"]) for r in lesson["readings"]
            if kind is None or r["kind"] == kind
            for p in range(r["from"], r["to"] + 1)]


def summary(lesson: dict, state: dict) -> dict:
    required = {f"{b}:{p}" for b, p, _ in pages_of(lesson, "основное")}
    total = len(lesson["questions"])
    grades = [state.get("grades", {}).get(str(i)) for i in range(total)]
    graded = [g for g in grades if g in GRADES]
    score = round(100 * sum(GRADES[g] for g in graded) / total) if total else 0
    read = len(required & set(state.get("read", [])))
    practice_ok = bool(state.get("practice_done")) or not lesson.get("practice")
    complete = read == len(required) and len(graded) == total and practice_ok
    if not complete:
        verdict = "в работе"
    elif score >= 80:
        verdict = "пройдено, можно брать дополнительное чтение"
    elif score >= 60:
        verdict = "пройдено"
    else:
        verdict = "повторить по другой книге"
    return {"read": read, "pages": len(required), "graded": len(graded),
            "questions": total, "score": score, "verdict": verdict}


def report(program: dict, progress: dict) -> str:
    """Текст отчёта для чата: только уроки, где что-то сделано."""
    out = [f"Отчёт об обучении, {datetime.now():%Y-%m-%d %H:%M}"]
    for lesson in program["lessons"]:
        if lesson["id"] not in progress["lessons"]:
            continue
        state = lesson_state(progress, lesson["id"])
        s = summary(lesson, state)
        out.append(f"\n## {lesson['title']} — {s['verdict']}")
        out.append(f"Часы: {state['hours']}; страницы: {s['read']}/{s['pages']}; "
                   f"самооценка: {s['score']}% ({s['graded']}/{s['questions']}); "
                   f"практика: {'да' if state['practice_done'] else 'нет'}")
        for i, q in enumerate(lesson["questions"]):
            answer = state["answers"].get(str(i), "").strip()
            if answer:
                grade = state["grades"].get(str(i), "без оценки")
                out.append(f"{i + 1}. {q['text']}\nМой ответ ({grade}): {answer}")
        if state["notes"].strip():
            out.append(f"Затруднения: {state['notes'].strip()}")
    return "\n".join(out)
