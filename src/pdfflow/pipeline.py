"""Запуск этапов над задачей: порядок, зависимости, идемпотентность, остановка."""

from __future__ import annotations

import traceback
from dataclasses import dataclass, field
from typing import Sequence

from .config import Config
from .jobs import (
    STATUS_DONE,
    STATUS_FAILED,
    STATUS_NEEDS_DECISION,
    STATUS_QUEUED,
    STATUS_REJECTED,
    STATUS_RUNNING,
    Job,
)
from .stage import Stage, StageContext
from .stages import DEFAULT_STAGES


@dataclass
class RunOutcome:
    status: str
    executed: list[str] = field(default_factory=list)
    refreshed: list[str] = field(default_factory=list)  # этапы always: пересчитываются при каждом запуске
    skipped: list[str] = field(default_factory=list)
    busy: bool = False
    error: str = ""


def _select(stages: Sequence[Stage], names: Sequence[str] | None) -> list[Stage]:
    """Выбранные этапы плюс всё, что им нужно, в порядке реестра."""
    if not names:
        return list(stages)
    by_name = {s.name: s for s in stages}
    unknown = [n for n in names if n not in by_name]
    if unknown:
        raise ValueError(f"неизвестные этапы: {', '.join(unknown)}")
    wanted: set[str] = set()

    def add(name: str) -> None:
        if name in wanted:
            return
        wanted.add(name)
        for dep in by_name[name].requires:
            add(dep)

    for name in names:
        add(name)
    return [s for s in stages if s.name in wanted]


def run_job(
    job: Job,
    config: Config,
    stages: Sequence[Stage] | None = None,
    only: Sequence[str] | None = None,
    force: bool = False,
) -> RunOutcome:
    """Выполняет этапы задачи по порядку.

    Этап, уже выполненный и с целым артефактом, пропускается. Если какой-то этап
    выполнился заново (force или сбой раньше), все следующие выбранные этапы
    тоже выполняются заново: их входные данные могли измениться.
    """
    chain = _select(stages or DEFAULT_STAGES, only)
    outcome = RunOutcome(status=job.status)

    # Отклонённые и ожидающие решения задачи сами не продолжаются: только с force.
    if job.status in (STATUS_REJECTED, STATUS_NEEDS_DECISION) and not force:
        outcome.skipped = [s.name for s in chain]
        return outcome

    if not job.acquire_lock(config.lock_ttl_minutes):
        outcome.busy = True
        job.log("задача занята другим процессом, пропуск")
        return outcome

    try:
        dirty = force
        for stage in chain:
            if not dirty and not stage.always and job.stage_done(stage.name):
                outcome.skipped.append(stage.name)
                continue
            if not stage.always:
                dirty = True  # always-этап не делает следующие этапы устаревшими

            if job.status in (STATUS_QUEUED, STATUS_FAILED, STATUS_DONE) or force:
                job.set_status(STATUS_RUNNING)
            job.begin_stage(stage.name)
            ctx = StageContext(job=job, config=config, stage=stage.name)
            try:
                result = stage.run(ctx)
            except Exception as exc:  # этап упал: фиксируем и останавливаем задачу
                message = f"{type(exc).__name__}: {exc}"
                job.log(f"[{stage.name}] ОШИБКА {message}\n{traceback.format_exc()}")
                job.fail_stage(stage.name, message)
                job.set_status(STATUS_FAILED, f"{stage.name}: {message}")
                outcome.status = STATUS_FAILED
                outcome.error = message
                return outcome

            artifact_name = job.write_artifact(stage.name, result.artifact) if result.artifact is not None else None
            job.finish_stage(stage.name, result.summary, artifact_name)
            (outcome.refreshed if stage.always else outcome.executed).append(stage.name)

            if result.stop_status:
                job.set_status(result.stop_status, result.stop_reason)
                outcome.status = result.stop_status
                job.log(f"[{stage.name}] остановка: {result.stop_status}: {result.stop_reason}")
                return outcome

        if outcome.executed or job.status in (STATUS_QUEUED, STATUS_RUNNING):
            job.set_status(STATUS_DONE)
        outcome.status = job.status
        return outcome
    finally:
        job.release_lock()
