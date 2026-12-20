"""Прогресс загрузки книги в базу: время этапов, процент, оценка остатка, журнал.

Чистые функции без обращений к базе и диску: `load_book` пишет сюда отметки времени в load.json,
а `view` превращает их в то, что показывает страница. Оценка остатка приблизительная: вес этапа
уточняется по скорости уже пройденных этапов.
"""
from __future__ import annotations

ORDER = ("backup", "copy", "extract", "enrich", "store", "index")
WEIGHTS = {"backup": 4, "copy": 2, "extract": 40, "enrich": 8, "store": 4, "index": 42}
LOG_LIMIT = 60
_SECONDS_PER_PAGE = 0.6  # грубая прикидка до первых замеров
_PRIOR_WEIGHT = 10  # во сколько «единиц веса» засчитывается прикидка при уточнении


def advance(prev: dict, data: dict, ts: float) -> dict:
    """Новое состояние: поля `data` плюс время начала, этапы и журнал. `prev` не меняется."""
    fresh = data.get("status") == "running" and prev.get("status") != "running"
    base = {} if fresh else prev
    stages = {name: dict(value) for name, value in (base.get("stages") or {}).items()}
    log = list(base.get("log") or [])
    stage, status = data.get("stage"), data.get("status")
    finished = status in ("done", "failed")
    for name, info in stages.items():
        if "end" not in info and (finished or name != stage):
            info["end"] = ts
    if stage in WEIGHTS and not finished and stage not in stages:
        stages[stage] = {"start": ts}
        log.append({"t": ts, "event": "stage", "stage": stage})
    if status == "done" and base.get("status") != "done":
        log.append({"t": ts, "event": "done"})
    if status == "failed":
        log.append({"t": ts, "event": "failed", "stage": stage, "message": str(data.get("message") or "")[:300]})
    out = {**data, "started_at": base.get("started_at", ts), "stages": stages, "log": log[-LOG_LIMIT:]}
    pages = data.get("pages", base.get("pages"))
    if pages is not None:
        out["pages"] = pages
    if finished:
        out["finished_at"] = ts
    return out


def _rate(stages: dict, pages) -> float:
    """Секунд на единицу веса: прикидка по страницам, уточнённая замерами пройденных этапов."""
    prior = max(20.0, float(pages or 0) * _SECONDS_PER_PAGE) / sum(WEIGHTS.values())
    spent = weight = 0.0
    for name, info in stages.items():
        if name in WEIGHTS and "end" in info and "start" in info:
            spent += max(0.0, info["end"] - info["start"])
            weight += WEIGHTS[name]
    return (spent + prior * _PRIOR_WEIGHT) / (weight + _PRIOR_WEIGHT)


def view(data: dict, now: float) -> dict:
    """Данные для страницы: процент, прошло, осталось (оценка), этапы и журнал."""
    stages = data.get("stages") or {}
    status = data.get("status")
    started = data.get("started_at")
    stage = data.get("stage")
    end = data.get("finished_at") if status in ("done", "failed") else None
    elapsed = int(max(0.0, (end or now) - started)) if started is not None else 0
    total = sum(WEIGHTS.values())
    rate = _rate(stages, data.get("pages"))
    rows, percent, eta = [], 0.0, None
    current = ORDER.index(stage) if stage in ORDER else -1
    for index, name in enumerate(ORDER):
        info = stages.get(name) or {}
        if status == "done" or (current >= 0 and index < current) or ("end" in info and status != "failed"):
            state = "done"
        elif index == current and status == "running":
            state = "running"
        elif index == current and status == "failed":
            state = "failed"
        else:
            state = "pending"
        seconds = None
        if "start" in info:
            seconds = round(max(0.0, (info.get("end") or end or now) - info["start"]), 1)
        rows.append({"name": name, "state": state, "seconds": seconds})
    if status == "done":
        percent = 100.0
    elif current >= 0:
        info = stages.get(stage) or {}
        spent = max(0.0, now - info["start"]) if "start" in info and status == "running" else 0.0
        if status == "failed" and "start" in info:
            spent = max(0.0, (info.get("end") or now) - info["start"])
        expected = WEIGHTS[stage] * rate
        part = min(0.95, spent / expected) if expected else 0.0
        done_weight = sum(WEIGHTS[n] for n in ORDER[:current])
        percent = min(99.0, (done_weight + WEIGHTS[stage] * part) / total * 100)
        if status == "running":
            later = sum(WEIGHTS[n] for n in ORDER[current + 1:]) * rate
            eta = int(round(max(expected * 0.1, expected - spent) + later))
    return {
        "percent": int(percent), "elapsed": elapsed, "eta": eta, "stages": rows,
        "stage_index": max(0, current) + 1, "stages_total": len(ORDER),
        "log": list(data.get("log") or []),
    }
