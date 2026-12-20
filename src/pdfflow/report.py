"""Сводный отчёт по задачам: таблица для просмотра и CSV."""

from __future__ import annotations

import csv
from pathlib import Path

from .jobs import Job

COLUMNS = [
    "job_id",
    "label",
    "origin_dir",
    "file",
    "size_mb",
    "status",
    "pages",
    "class",
    "verdict",
    "score",
    "flags",
    "language",
    "text_pages_ratio",
    "image_only_ratio",
    "sparse_ratio",
    "ocr_layer_ratio",
    "garbage_ratio",
    "mixed_script_per_10k",
    "mixed_fixable_ratio",
    "mixed_examples",
    "garbage_top",
    "chars_per_page_median",
    "toc_entries",
    "pdf_title",
    "pdf_author",
    "image_only_pages",
    "sparse_pages",
    "origin_path",
    "sha256",
]


def _pages_text(pages: list[int], total: int, limit: int = 30) -> str:
    text = ",".join(str(p) for p in pages[:limit])
    if total > limit:
        text += f" … (всего {total})"
    return text


def job_row(job: Job) -> dict:
    manifest = job.manifest
    quality = job.read_artifact("quality") or {}
    metrics = quality.get("metrics", {})
    detail = quality.get("pages_detail", {})
    meta = quality.get("pdf_meta", {})
    samples = quality.get("samples", {})
    mixed_examples = "; ".join(
        f"{item['word']}->{item['fix'] or '?'} x{item['count']}" for item in samples.get("mixed_words_top", [])[:6]
    )
    garbage_top = "; ".join(f"{item['char']} x{item['count']}" for item in samples.get("garbage_chars_top", [])[:5])
    row = {
        "job_id": job.job_id,
        "label": job.label,
        "origin_dir": job.origin_dir,
        "file": manifest.get("name", ""),
        "size_mb": round(manifest.get("size", 0) / (1024 * 1024), 2),
        "status": manifest.get("status", ""),
        "pages": quality.get("pages", ""),
        "class": quality.get("class", ""),
        "verdict": quality.get("verdict", ""),
        "score": quality.get("score", ""),
        "flags": ";".join(quality.get("flags", [])),
        "language": metrics.get("language", ""),
        "text_pages_ratio": metrics.get("text_pages_ratio", ""),
        "image_only_ratio": metrics.get("image_only_ratio", ""),
        "sparse_ratio": metrics.get("sparse_ratio", ""),
        "ocr_layer_ratio": metrics.get("ocr_layer_ratio", ""),
        "garbage_ratio": metrics.get("garbage_ratio", ""),
        "mixed_script_per_10k": metrics.get("mixed_script_per_10k", ""),
        "mixed_fixable_ratio": metrics.get("mixed_fixable_ratio", ""),
        "mixed_examples": mixed_examples,
        "garbage_top": garbage_top,
        "chars_per_page_median": metrics.get("chars_per_page_median", ""),
        "toc_entries": quality.get("toc", {}).get("entries", ""),
        "pdf_title": meta.get("title", ""),
        "pdf_author": meta.get("author", ""),
        "image_only_pages": _pages_text(detail.get("image_only", []), detail.get("image_only_total", 0)),
        "sparse_pages": _pages_text(detail.get("sparse", []), detail.get("sparse_total", 0)),
        "origin_path": job.origin_path,
        "sha256": manifest.get("sha256", ""),
    }
    return row


def write_csv(jobs: list[Job], path: Path, sep: str = ";") -> int:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    # utf-8-sig: Excel сразу понимает кириллицу
    with open(path, "w", encoding="utf-8-sig", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS, delimiter=sep)
        writer.writeheader()
        for job in jobs:
            writer.writerow(job_row(job))
    return len(jobs)
