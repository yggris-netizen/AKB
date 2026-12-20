"""Типы этапов конвейера."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Callable

if TYPE_CHECKING:  # pragma: no cover
    from .config import Config
    from .jobs import Job


@dataclass
class StageResult:
    # Короткая сводка для таблицы состояния (попадает в manifest.json).
    summary: dict = field(default_factory=dict)
    # Полные данные этапа; пишутся в artifacts/<этап>.json.
    artifact: dict | None = None
    # Если задан, конвейер останавливает задачу с этим статусом
    # (например, "rejected" или "needs_decision").
    stop_status: str | None = None
    stop_reason: str = ""


@dataclass
class StageContext:
    job: "Job"
    config: "Config"
    stage: str

    def log(self, message: str) -> None:
        self.job.log(f"[{self.stage}] {message}")

    def progress(self, done: int, total: int) -> None:
        self.job.set_progress(self.stage, done, total)


@dataclass(frozen=True)
class Stage:
    name: str
    run: Callable[[StageContext], StageResult]
    # Этапы, результаты которых нужны этому этапу.
    requires: tuple[str, ...] = ()
    # Этап дешёвый и зависит от решений владельца: пересчитывается при каждом запуске.
    always: bool = False
