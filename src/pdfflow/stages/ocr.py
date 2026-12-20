"""Этап ocr: распознавание скана внешним скриптом и перенос закладок.

Выполняется только при решении `ocr` этапа method. Скрипт (по умолчанию
`scripts/ocr_scan_pdf.py` проекта) запускается отдельным процессом, поэтому pdfflow
не импортирует код проекта. Исходный файл не меняется: результат лежит в
<задача>/ocr/result.pdf и считается новой версией книги. Закладки исходника переносятся
в результат (скрипт собирает PDF из картинок и теряет их). Затем качество результата
оценивается заново, в артефакт попадают оценки «до» и «после».
В базу ничего не пишется.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections import deque
from pathlib import Path

try:
    import pymupdf
except ImportError:  # PyMuPDF до 1.24.3 импортируется как fitz
    import fitz as pymupdf  # type: ignore[no-redef]

from ..jobs import file_sha256
from ..stage import StageContext, StageResult
from .quality import analyze_pdf

SCHEMA = 1


def _default_script() -> Path:
    return Path(__file__).resolve().parents[3] / "scripts" / "ocr_scan_pdf.py"


def _page_count(path: Path) -> int:
    with pymupdf.open(path) as doc:
        return doc.page_count


def _run_script(ctx: StageContext, source: Path, target: Path) -> None:
    config = ctx.config
    script = Path(config.ocr_script) if config.ocr_script else _default_script()
    if not script.exists():
        raise FileNotFoundError(f"скрипт распознавания не найден: {script} (путь задаёт PDFFLOW_OCR_SCRIPT)")
    cmd = [config.ocr_python or sys.executable, str(script), str(source), str(target), "--lang", config.ocr_lang]
    if config.ocr_jobs > 0:
        cmd += ["--jobs", str(config.ocr_jobs)]
    env = dict(os.environ)
    env["PYTHONIOENCODING"] = "utf-8"
    if config.tessdata_prefix:
        env["TESSDATA_PREFIX"] = str(config.tessdata_prefix)
    ctx.log(f"запуск: {script.name}, язык {config.ocr_lang}")
    proc = subprocess.Popen(
        cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", env=env,
    )
    tail: deque[str] = deque(maxlen=8)
    assert proc.stdout is not None
    for line in proc.stdout:
        line = line.rstrip()
        if line:
            tail.append(line)
            ctx.log(f"ocr: {line}")
    code = proc.wait()
    if code != 0:
        raise RuntimeError(f"скрипт распознавания завершился с кодом {code}: {' | '.join(list(tail)[-4:])}")


def _copy_bookmarks(source: Path, result: Path) -> dict:
    with pymupdf.open(source) as src:
        toc = src.get_toc()
    if not toc:
        return {"source": 0, "transferred": 0, "dropped": 0}
    tmp = result.with_name(result.stem + ".tmp.pdf")
    with pymupdf.open(result) as dst:
        pages = dst.page_count
        clean: list[list] = []
        previous = 0
        for level, title, page in toc:
            if page < 1 or page > pages:
                continue
            level = max(1, min(level, previous + 1))
            clean.append([level, title, page])
            previous = level
        if clean:
            dst.set_toc(clean)
            dst.save(tmp, garbage=1, deflate=True)
    if clean:
        os.replace(tmp, result)
    return {"source": len(toc), "transferred": len(clean), "dropped": len(toc) - len(clean)}


def _brief(q: dict) -> dict:
    return {"class": q.get("class"), "verdict": q.get("verdict"), "score": q.get("score"),
            "flags": q.get("flags") or [], "pages": q.get("pages", 0)}


def run(ctx: StageContext) -> StageResult:
    job = ctx.job
    method = job.read_artifact("method") or {}
    if method.get("decision") != "ocr":
        ctx.log("распознавание не требуется")
        return StageResult(summary={"performed": False}, artifact={"schema": SCHEMA, "performed": False})

    if not ctx.config.ocr_enabled:
        reason = "нужно распознавание, но оно выключено: включить PDFFLOW_OCR_ENABLED=1 и запустить с --force"
        ctx.log(reason)
        return StageResult(
            summary={"performed": False, "disabled": True},
            artifact={"schema": SCHEMA, "performed": False, "disabled": True, "reason": reason},
            stop_status="needs_decision",
            stop_reason=reason,
        )

    source = job.source_path
    total = _page_count(source)
    out_dir = job.dir / "ocr"
    out_dir.mkdir(parents=True, exist_ok=True)
    result = out_dir / "result.pdf"
    started = time.monotonic()

    reused = False
    if result.exists():
        if _page_count(result) == total:
            reused = True
            ctx.log("готовый результат распознавания найден, повторный запуск не нужен")
        else:  # неполный или чужой файл: не удаляем, откладываем в сторону
            result.rename(out_dir / f"result.bad-{int(time.time())}.pdf")
    if not reused:
        _run_script(ctx, source, result)
        pages = _page_count(result)
        if pages != total:
            raise ValueError(f"в результате {pages} страниц вместо {total}")

    bookmarks = _copy_bookmarks(source, result)
    ctx.log(f"закладки: в исходнике {bookmarks['source']}, перенесено {bookmarks['transferred']}")

    before = _brief(job.read_artifact("quality") or {})
    after_full = analyze_pdf(result, ctx.config, ctx.progress)
    after = _brief(after_full)
    ctx.log(
        f"оценка до: {before['class']}/{before['verdict']} {before['score']}; "
        f"после: {after['class']}/{after['verdict']} {after['score']}"
    )

    artifact = {
        "schema": SCHEMA,
        "performed": True,
        "reused": reused,
        "result": {
            "path": "ocr/result.pdf",
            "size": result.stat().st_size,
            "sha256": file_sha256(result),
            "pages": total,
        },
        "bookmarks": bookmarks,
        "before": before,
        "after": after,
        "elapsed_s": round(time.monotonic() - started, 1),
    }
    summary = {"performed": True, "after_class": after["class"], "after_score": after["score"],
               "bookmarks": bookmarks["transferred"]}

    stop = ""
    if after["class"] in ("scan", "unreadable"):
        stop = "после распознавания текста по-прежнему нет: проверьте скрипт и языковые данные"
    elif (after["score"] or 0) < (before["score"] or 0):
        stop = f"оценка после распознавания ниже ({after['score']} против {before['score']}): нужно решение"
    if stop:
        ctx.log(stop)
        return StageResult(summary=summary, artifact=artifact, stop_status="needs_decision", stop_reason=stop)
    return StageResult(summary=summary, artifact=artifact)
