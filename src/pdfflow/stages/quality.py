"""Этап quality: анализ качества PDF. Только чтение, файл не изменяется.

Показатели считаются кодом, а не моделью: текстовый слой, пустые страницы,
страницы-картинки, «мусорные» знаки, слова со смесью кириллицы и латиницы,
закладки оглавления. Итог: класс (text / mixed / scan / unreadable),
флаги, балл с расшифровкой штрафов и вердикт (ok / review / poor / unreadable).
"""

from __future__ import annotations

import statistics
import time
from collections import Counter
from pathlib import Path
from typing import Callable

try:
    import pymupdf
except ImportError:  # PyMuPDF до 1.24.3 импортируется как fitz
    import fitz as pymupdf  # type: ignore[no-redef]

from ..config import Config
from ..stage import StageContext, StageResult
from ..text_metrics import detect_language, garbage_ratio, mixed_per_10k, suggest_fix, text_stats

SCHEMA = 1
LIST_LIMIT = 200  # сколько номеров страниц хранить в списках
SAMPLE_LIMIT = 15  # сколько примеров слов и знаков хранить

try:  # PyMuPDF печатает предупреждения в stderr: для конвейера они шум
    pymupdf.TOOLS.mupdf_display_errors(False)
except Exception:  # pragma: no cover
    pass


def _image_coverage(page: "pymupdf.Page") -> float:
    """Доля площади страницы, занятая изображениями (не больше 1)."""
    rect = page.rect
    area = rect.width * rect.height
    if area <= 0:
        return 0.0
    covered = 0.0
    for info in page.get_image_info():
        inter = pymupdf.Rect(info["bbox"]) & rect
        if not inter.is_empty:
            covered += inter.width * inter.height
    return min(1.0, covered / area)


def _page_indices(total: int, max_pages: int) -> list[int]:
    if max_pages <= 0 or total <= max_pages:
        return list(range(total))
    return sorted({int(i * total / max_pages) for i in range(max_pages)})


def _unreadable(base: dict, reason: str, started: float) -> dict:
    base.update(
        {
            "class": "unreadable",
            "verdict": "unreadable",
            "score": 0,
            "penalties": {},
            "flags": ["unreadable"],
            "error": reason,
            "elapsed_s": round(time.monotonic() - started, 2),
        }
    )
    return base


def _pdf_meta(doc: "pymupdf.Document") -> dict:
    meta = doc.metadata or {}
    keep = ("title", "author", "subject", "keywords", "creator", "producer", "creationDate", "format")
    return {key: (meta.get(key) or "").strip() for key in keep}


def _toc_info(doc: "pymupdf.Document", total: int) -> dict:
    try:
        toc = doc.get_toc(simple=True)
    except Exception:
        toc = []
    out_of_range = sum(1 for _lvl, _title, page in toc if page < 1 or page > total)
    return {
        "entries": len(toc),
        "max_level": max((lvl for lvl, _t, _p in toc), default=0),
        "out_of_range": out_of_range,
    }


def analyze_pdf(
    path: Path,
    config: Config,
    progress: Callable[[int, int], None] | None = None,
    pages: tuple[int, int] | None = None,
) -> dict:
    """Анализ одного PDF. Возвращает словарь для artifacts/quality.json.

    pages: необязательный диапазон страниц (с 1, включительно); без него анализируется
    весь файл или равномерная выборка по config.max_pages.
    """
    started = time.monotonic()
    path = Path(path)
    base: dict = {
        "schema": SCHEMA,
        "file": {"name": path.name, "size": path.stat().st_size},
        "thresholds": {
            "min_chars_per_page": config.min_chars_per_page,
            "image_page_ratio": config.image_page_ratio,
            "scan_text_ratio": config.scan_text_ratio,
            "mixed_text_ratio": config.mixed_text_ratio,
            "mixed_image_ratio": config.mixed_image_ratio,
            "garbage_warn": config.garbage_warn,
            "garbage_bad": config.garbage_bad,
        },
    }

    try:
        doc = pymupdf.open(path)
    except Exception as exc:
        return _unreadable(base, f"не открывается: {exc}", started)

    with doc:
        if doc.needs_pass:
            return _unreadable(base, "файл зашифрован паролем", started)
        total = doc.page_count
        if total <= 0:
            return _unreadable(base, "в файле нет страниц", started)

        if pages is not None:
            first, last = pages
            if first < 1 or last < first or first > total:
                return _unreadable(base, f"диапазон страниц {first}-{last} вне файла ({total} стр.)", started)
            indices = list(range(first - 1, min(last, total)))
            base["page_range"] = [first, min(last, total)]
        else:
            indices = _page_indices(total, config.max_pages)
        kinds = {"text": 0, "text_over_image": 0, "image_only": 0, "sparse": 0}
        sparse_pages: list[int] = []
        image_only_pages: list[int] = []
        error_pages: list[int] = []
        chars_per_page: list[int] = []
        sums = {"chars": 0, "garbage": 0, "cyr": 0, "lat": 0, "words": 0, "mixed_words": 0, "mixed_fixable": 0}
        mixed_counter: Counter = Counter()
        garbage_counter: Counter = Counter()
        mixed_by_page: Counter = Counter()

        for done, idx in enumerate(indices, start=1):
            try:
                page = doc.load_page(idx)
                text = page.get_text("text") or ""
                length = len(text.strip())
                full_image = _image_coverage(page) >= config.image_page_ratio
            except Exception:
                error_pages.append(idx + 1)
                continue

            if length >= config.min_chars_per_page:
                kind = "text_over_image" if full_image else "text"
            else:
                kind = "image_only" if full_image else "sparse"
            kinds[kind] += 1
            if kind == "sparse":
                sparse_pages.append(idx + 1)
            elif kind == "image_only":
                image_only_pages.append(idx + 1)

            chars_per_page.append(length)
            stats = text_stats(text, mixed_counter, garbage_counter)
            for key in sums:
                sums[key] += stats[key]
            if stats["mixed_words"]:
                mixed_by_page[idx + 1] = stats["mixed_words"]
            if progress and (done % 10 == 0 or done == len(indices)):
                progress(done, len(indices))

        analyzed = len(indices) - len(error_pages)
        if analyzed <= 0:
            return _unreadable(base, "ни одну страницу не удалось прочитать", started)

        toc = _toc_info(doc, total)
        pdf_meta = _pdf_meta(doc)

    text_pages = kinds["text"] + kinds["text_over_image"]
    text_ratio = text_pages / analyzed
    image_only_ratio = kinds["image_only"] / analyzed
    sparse_ratio = kinds["sparse"] / analyzed
    ocr_layer_ratio = kinds["text_over_image"] / analyzed
    garbage = garbage_ratio(sums["garbage"], sums["chars"])
    mixed_10k = mixed_per_10k(sums["mixed_words"], sums["words"])

    if text_ratio < config.scan_text_ratio:
        page_class = "scan"
    elif image_only_ratio >= config.mixed_image_ratio or text_ratio < config.mixed_text_ratio:
        page_class = "mixed"
    else:
        page_class = "text"

    flags: list[str] = []
    penalties: dict[str, float] = {}
    if page_class == "scan":
        flags.append("no_text_layer")
        penalties["no_text_layer"] = 60
    elif page_class == "mixed":
        flags.append("partly_scanned")
        penalties["partly_scanned"] = 25
    if ocr_layer_ratio >= 0.5:
        flags.append("ocr_layer")
        penalties["ocr_layer"] = 10
    if garbage >= config.garbage_warn:
        flags.append("garbage_severe" if garbage >= config.garbage_bad else "garbage")
        penalties["garbage"] = round(min(40.0, garbage * 400), 1)
    if mixed_10k >= config.mixed_script_warn_per_10k:
        flags.append("mixed_script")
        penalties["mixed_script"] = round(min(25.0, mixed_10k * 0.5), 1)
    if page_class == "text" and sparse_ratio >= config.sparse_flag_ratio:
        flags.append("many_sparse_pages")
        penalties["many_sparse_pages"] = round(min(15.0, (sparse_ratio - config.sparse_flag_ratio) * 50 + 5), 1)
    if toc["entries"] == 0:
        flags.append("no_bookmarks")
        penalties["no_bookmarks"] = 5
    elif toc["out_of_range"]:
        flags.append("bookmarks_out_of_range")
        penalties["bookmarks_out_of_range"] = 3
    if total < config.few_pages:
        flags.append("few_pages")
        penalties["few_pages"] = 10
    if error_pages:
        flags.append("page_errors")
        penalties["page_errors"] = 10

    score = max(0, round(100 - sum(penalties.values())))
    if score >= config.ok_score:
        verdict = "ok"
    elif score >= config.review_score:
        verdict = "review"
    else:
        verdict = "poor"

    base.update(
        {
            "pages": total,
            "analyzed_pages": analyzed,
            "class": page_class,
            "verdict": verdict,
            "score": score,
            "penalties": penalties,
            "flags": flags,
            "metrics": {
                "text_pages_ratio": round(text_ratio, 4),
                "image_only_ratio": round(image_only_ratio, 4),
                "sparse_ratio": round(sparse_ratio, 4),
                "ocr_layer_ratio": round(ocr_layer_ratio, 4),
                "garbage_ratio": round(garbage, 5),
                "words": sums["words"],
                "mixed_script_words": sums["mixed_words"],
                "mixed_script_per_10k": round(mixed_10k, 2),
                "mixed_fixable_ratio": round(sums["mixed_fixable"] / sums["mixed_words"], 4) if sums["mixed_words"] else 0.0,
                "chars_total": sums["chars"],
                "chars_per_page_median": int(statistics.median(chars_per_page)) if chars_per_page else 0,
                "language": detect_language(sums["cyr"], sums["lat"]),
                "cyrillic_letters": sums["cyr"],
                "latin_letters": sums["lat"],
                "page_kinds": kinds,
            },
            "toc": toc,
            "pdf_meta": pdf_meta,
            "samples": {
                "mixed_words_top": [
                    {"word": word, "count": count, "fix": suggest_fix(word)}
                    for word, count in mixed_counter.most_common(SAMPLE_LIMIT)
                ],
                "mixed_pages_top": [
                    {"page": page, "count": count} for page, count in mixed_by_page.most_common(8)
                ],
                "garbage_chars_top": [
                    {"char": f"U+{ord(ch):04X}", "count": count}
                    for ch, count in garbage_counter.most_common(SAMPLE_LIMIT)
                ],
            },
            "pages_detail": {
                "sparse": sparse_pages[:LIST_LIMIT],
                "sparse_total": len(sparse_pages),
                "image_only": image_only_pages[:LIST_LIMIT],
                "image_only_total": len(image_only_pages),
                "errors": error_pages[:LIST_LIMIT],
            },
            "elapsed_s": round(time.monotonic() - started, 2),
        }
    )
    return base


def run(ctx: StageContext) -> StageResult:
    result = analyze_pdf(ctx.job.source_path, ctx.config, ctx.progress)
    summary = {
        "class": result["class"],
        "verdict": result["verdict"],
        "score": result["score"],
        "flags": result["flags"],
        "pages": result.get("pages", 0),
    }
    ctx.log(
        f"класс {result['class']}, вердикт {result['verdict']}, балл {result['score']}, "
        f"флаги: {', '.join(result['flags']) or '-'}"
    )
    if result["class"] == "unreadable":
        return StageResult(
            summary=summary,
            artifact=result,
            stop_status="rejected",
            stop_reason=result.get("error", "unreadable"),
        )
    return StageResult(summary=summary, artifact=result)
