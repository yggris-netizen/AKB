"""Этап intake: проверка, что исходный файл задачи на месте и совпадает с учтённым."""

from __future__ import annotations

from ..jobs import file_sha256
from ..stage import StageContext, StageResult


def run(ctx: StageContext) -> StageResult:
    job = ctx.job
    source = job.source_path
    if not source.exists():
        raise FileNotFoundError(f"нет исходного файла задачи: {source}")

    expected = job.manifest["sha256"]
    size = source.stat().st_size
    if size != job.manifest["size"]:
        raise ValueError(f"размер исходного файла изменился: {size} вместо {job.manifest['size']}")
    actual = file_sha256(source, ctx.progress)
    if actual != expected:
        raise ValueError("контрольная сумма исходного файла не совпадает с учтённой")

    ctx.log(f"исходный файл проверен, {size} байт")
    artifact = {
        "sha256": expected,
        "size": size,
        "name": job.manifest["name"],
        "origins": job.manifest.get("origins", []),
    }
    return StageResult(summary={"size": size}, artifact=artifact)
