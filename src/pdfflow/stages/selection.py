"""Этап selection: решение по файлу после dedup и quality.

Нет похожих известных книг: `accept`, задача идёт дальше.
Есть похожие: задача останавливается (`needs_decision`) с рекомендацией:
  replace        имеющийся экземпляр с дефектами, новый файл не хуже `review`;
  keep_existing  во всех остальных случаях.
Ничего не удаляется и не заменяется: этап только советует. Нечёткое совпадение
по названию никогда не отклоняет файл само, потому что это может быть другое издание.
"""

from __future__ import annotations

from ..package_build import read_override as read_package_override
from ..stage import StageContext, StageResult

SCHEMA = 1
# Флаги качества известной книги, при которых новый экземпляр может её заменить.
DEFECT_FLAGS = frozenset({"text_defects", "ocr_unreliable", "excluded"})
GOOD_VERDICTS = frozenset({"ok", "review"})


def run(ctx: StageContext) -> StageResult:
    dedup = ctx.job.read_artifact("dedup") or {}
    quality = ctx.job.read_artifact("quality") or {}
    ocr = ctx.job.read_artifact("ocr") or {}
    if ocr.get("performed") and ocr.get("after"):  # после распознавания судим по результату
        quality = ocr["after"]
    new = {"class": quality.get("class"), "verdict": quality.get("verdict"), "score": quality.get("score")}
    candidates = dedup.get("candidates") or []

    if not candidates:
        ctx.log("похожих известных книг нет: принять")
        artifact = {"schema": SCHEMA, "decision": "accept", "recommendation": None, "new": new, "candidates": []}
        return StageResult(summary={"decision": "accept"}, artifact=artifact)

    owner = read_package_override(ctx.job.dir).get("selection")  # решение владельца, package_override.json
    if owner:
        ctx.log(f"решение владельца по дублю: {owner}")
        artifact = {"schema": SCHEMA, "decision": f"owner_{owner}", "recommendation": None,
                    "new": new, "candidates": candidates, "owner_decision": owner}
        return StageResult(summary={"decision": f"owner_{owner}"}, artifact=artifact)

    best = candidates[0]
    defective = bool(DEFECT_FLAGS & set(best.get("flags") or ()))
    recommendation = "replace" if defective and new["verdict"] in GOOD_VERDICTS else "keep_existing"
    words = "заменить имеющийся" if recommendation == "replace" else "оставить имеющийся"
    reason = (
        f"возможный дубль {best['book_id']} (сходство {best['title_similarity']:.0%}); "
        f"рекомендация: {words}; нужно решение"
    )
    ctx.log(reason)
    artifact = {
        "schema": SCHEMA,
        "decision": "review_duplicate",
        "recommendation": recommendation,
        "new": new,
        "candidates": candidates,
        "defect_flags": sorted(DEFECT_FLAGS),
    }
    return StageResult(
        summary={"decision": "review_duplicate", "recommendation": recommendation},
        artifact=artifact,
        stop_status="needs_decision",
        stop_reason=reason,
    )
