"""Этап package: готовый к загрузке пакет книги `<задача>/ready/` (шаг 6). В базу ничего не пишет.

Задачу не останавливает: статус пакета `ready` или `blocked` с причинами лежит в
`ready/package.json` и в `artifacts/package.json`. Этап дешёвый и зависит от решений владельца
(`package_override.json`, `metadata_override.json`, `structure_override.json`), поэтому
пересчитывается при каждом запуске.
"""

from __future__ import annotations

from ..package_build import pack
from ..stage import StageContext, StageResult


def run(ctx: StageContext) -> StageResult:
    manifest = pack(ctx.job)
    codes = [b["code"] for b in manifest["blockers"]]
    ctx.log(
        f"пакет: {manifest['status']}; причины: {', '.join(codes) or '-'}; "
        f"предупреждений {len(manifest['warnings'])}"
    )
    summary = {"status": manifest["status"], "blockers": codes, "warnings": len(manifest["warnings"])}
    return StageResult(summary=summary, artifact=manifest)
