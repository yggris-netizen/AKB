"""Реестр этапов в порядке выполнения."""

from __future__ import annotations

from ..stage import Stage
from . import dedup, intake, metadata, method, ocr, package, quality, selection, structure

DEFAULT_STAGES: tuple[Stage, ...] = (
    Stage("intake", intake.run),
    Stage("dedup", dedup.run, requires=("intake",)),
    Stage("quality", quality.run, requires=("intake",)),
    Stage("method", method.run, requires=("quality",)),
    Stage("ocr", ocr.run, requires=("method",)),
    Stage("metadata", metadata.run, requires=("ocr",)),
    Stage("structure", structure.run, requires=("ocr",)),
    Stage("selection", selection.run, requires=("dedup", "quality", "ocr")),
    Stage("package", package.run, requires=("metadata", "structure", "selection"), always=True),
)

STAGE_NAMES: tuple[str, ...] = tuple(s.name for s in DEFAULT_STAGES)
