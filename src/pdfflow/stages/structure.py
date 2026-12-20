"""Этап structure: оглавление и разметка страниц книги правилами. Только чтение.

Читает результат распознавания (`ocr/result.pdf`), если он был, иначе исходный файл.
Этап никогда не останавливает задачу: сомнения отмечаются `needs_review` и причинами
в `artifacts/structure.json`. Решения владельца лежат в `<задача>/structure_override.json`
и накладываются при чтении (`structure_extract.effective_structure`).
"""

from __future__ import annotations

from ..stage import StageContext, StageResult
from ..structure_extract import OVERRIDE_KEYS, extract_structure, read_override


def run(ctx: StageContext) -> StageResult:
    job = ctx.job
    ocr = job.read_artifact("ocr") or {}
    if ocr.get("performed"):
        path, name = job.dir / "ocr" / "result.pdf", "ocr/result.pdf"
    else:
        path, name = job.source_path, "source/source.pdf"

    result = extract_structure(path)
    result["file"] = name
    override = read_override(job.dir)  # неверный JSON сразу виден: этап падает с понятной причиной
    result["override_keys"] = sorted(k for k in override if k in OVERRIDE_KEYS)
    result["override_ignored"] = sorted(k for k in override if k not in OVERRIDE_KEYS)

    toc = result["toc"]
    kinds = _kinds_summary(result["pages"])
    summary = {
        "toc_source": toc["source"], "toc_entries": len(toc["entries"]),
        "page_offset": result["page_offset"]["value"], "needs_review": result["needs_review"],
    }
    ctx.log(
        f"структура из {name}: оглавление {toc['source'] or '-'} ({len(toc['entries'])} записей), "
        f"смещение {result['page_offset']['value']}, страницы {kinds}; на проверку: "
        f"{result['needs_review']} ({', '.join(result['review_reasons']) or '-'})"
    )
    return StageResult(summary=summary, artifact=result)


def _kinds_summary(pages: list[dict]) -> str:
    counts: dict[str, int] = {}
    for page in pages:
        counts[page["kind"]] = counts.get(page["kind"], 0) + 1
    return ", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "-"
