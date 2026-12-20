"""Этап metadata: метаданные книги из самого PDF правилами. Только чтение.

Читает результат распознавания (`ocr/result.pdf`), если он был, иначе исходный файл.
Этап никогда не останавливает задачу: сомнения отмечаются `needs_review` и причинами
в `artifacts/metadata.json`. Решения владельца лежат в `<задача>/metadata_override.json`
и накладываются при чтении (`metadata_extract.effective_metadata`), повторный запуск этапа
для них не нужен.
"""

from __future__ import annotations

from ..metadata_extract import FIELDS, extract_metadata, read_override
from ..stage import StageContext, StageResult


def run(ctx: StageContext) -> StageResult:
    job = ctx.job
    ocr = job.read_artifact("ocr") or {}
    if ocr.get("performed"):
        path, name = job.dir / "ocr" / "result.pdf", "ocr/result.pdf"
    else:
        path, name = job.source_path, "source/source.pdf"

    result = extract_metadata(path)
    result["file"] = name
    override = read_override(job.dir)  # неверный JSON сразу видно: этап падает с понятной причиной
    result["override_keys"] = sorted(k for k in override if k in FIELDS)
    result["override_ignored"] = sorted(k for k in override if k not in FIELDS)

    fields = result["fields"]
    summary = {key: fields[key]["value"] for key in ("title", "authors", "isbn", "year", "language")}
    summary["needs_review"] = result["needs_review"]
    ctx.log(
        f"метаданные из {name}: название {fields['title']['confidence'] or '-'}, "
        f"isbn {fields['isbn']['value'] or '-'}, год {fields['year']['value'] or '-'}, "
        f"язык {fields['language']['value'] or '-'}; на проверку: {result['needs_review']} "
        f"({', '.join(result['review_reasons']) or '-'})"
    )
    return StageResult(summary=summary, artifact=result)
