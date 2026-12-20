"""Этап method: выбор способа обработки по результату quality. Только чтение.

  text (любой вердикт)  as_is          текстовый слой есть, файл идёт дальше как есть;
  scan                  ocr            текстового слоя нет: нужно распознавание;
  mixed                 ocr/нужно решение  при Config.ocr_mixed=True распознавание, иначе
                                       остановка `needs_decision` с рекомендацией `ocr`.
Сам этап ничего не распознаёт: это делает этап ocr.
"""

from __future__ import annotations

try:
    import pymupdf
except ImportError:  # PyMuPDF до 1.24.3 импортируется как fitz
    import fitz as pymupdf  # type: ignore[no-redef]

from ..stage import StageContext, StageResult

SCHEMA = 1
SAMPLE_PAGES = 8


def median_dpi(path) -> int | None:
    """Медианное разрешение страниц-картинок по выборке (None, если картинок нет)."""
    try:
        doc = pymupdf.open(path)
    except Exception:
        return None
    with doc:
        total = doc.page_count
        if total <= 0:
            return None
        step = max(1, total // SAMPLE_PAGES)
        values = []
        for index in list(range(0, total, step))[:SAMPLE_PAGES]:
            page = doc[index]
            width_in = page.rect.width / 72
            if width_in <= 0:
                continue
            best = max((img[2] / width_in for img in page.get_images(full=True)), default=0)
            if best:
                values.append(best)
    if not values:
        return None
    values.sort()
    return round(values[len(values) // 2])


def run(ctx: StageContext) -> StageResult:
    q = ctx.job.read_artifact("quality")
    if not q or not q.get("class"):
        raise ValueError("нет результата этапа quality")
    page_class = q["class"]
    quality = {
        "class": page_class,
        "verdict": q.get("verdict"),
        "score": q.get("score"),
        "flags": q.get("flags") or [],
    }

    if page_class == "scan":
        decision, reason = "ocr", "в файле нет текстового слоя: нужно распознавание"
    elif page_class == "mixed":
        if ctx.config.ocr_mixed:
            decision, reason = "ocr", "смешанный файл: распознавание разрешено настройкой ocr_mixed"
        else:
            reason = (
                "смешанный файл (часть страниц без текста): рекомендуется распознавание "
                "всего файла; разрешить: PDFFLOW_OCR_ENABLED=1, PDFFLOW_OCR_MIXED=1 и запуск с --force"
            )
            ctx.log(reason)
            artifact = {"schema": SCHEMA, "decision": "needs_decision", "recommendation": "ocr",
                        "reason": reason, "quality": quality}
            return StageResult(
                summary={"decision": "needs_decision", "recommendation": "ocr"},
                artifact=artifact,
                stop_status="needs_decision",
                stop_reason=reason,
            )
    else:
        decision, reason = "as_is", "текстовый слой есть, распознавание не нужно"

    dpi = None
    if decision == "ocr":
        dpi = median_dpi(ctx.job.source_path)
        minimum = ctx.config.ocr_min_dpi
        if dpi is not None and minimum and dpi < minimum:
            reason = (
                f"разрешение страниц около {dpi} dpi (меньше {minimum}): распознавание даст мало текста; "
                "нужен скан получше. Если всё же нужно: PDFFLOW_OCR_MIN_DPI=0 и запуск с --force"
            )
            ctx.log(reason)
            artifact = {"schema": SCHEMA, "decision": "needs_decision", "recommendation": "better_scan",
                        "reason": reason, "resolution_dpi": dpi, "quality": quality}
            return StageResult(
                summary={"decision": "needs_decision", "recommendation": "better_scan", "dpi": dpi},
                artifact=artifact,
                stop_status="needs_decision",
                stop_reason=reason,
            )

    ctx.log(f"способ обработки: {decision} ({reason})")
    artifact = {"schema": SCHEMA, "decision": decision, "recommendation": decision,
                "reason": reason, "resolution_dpi": dpi, "quality": quality}
    return StageResult(summary={"decision": decision}, artifact=artifact)
