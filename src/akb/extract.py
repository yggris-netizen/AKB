import hashlib
import json
from pathlib import Path
from typing import Optional
import pymupdf
from rapidocr_onnxruntime import RapidOCR
from .config import LIBRARY_DIR

GARBAGE_RATIO_THRESHOLD = 0.20
MIN_TEXT_PER_PAGE = 50
OCR_DPI = 300
GARBAGE_RANGES = [(0x0200, 0x02FF), (0x0300, 0x036F), (0x2000, 0x206F), (0xFFFD, 0xFFFD)]

import re as _re_mixed

# Latin/Cyrillic lookalike junk from OCR (e.g. "HeMpOHHble"): share of words mixing both alphabets.
MIXED_WORD_RATIO_THRESHOLD = 0.05
_MIXED_WORD_RE = _re_mixed.compile(r"[A-Za-z\u0400-\u04FF]{3,}")
_CYR_RE = _re_mixed.compile(r"[\u0400-\u04FF]")
_LAT_RE = _re_mixed.compile(r"[A-Za-z]")


def _mixed_word_ratio(text: str) -> float:
    words = _MIXED_WORD_RE.findall(text)
    if not words:
        return 0.0
    mixed = sum(1 for w in words if _CYR_RE.search(w) and _LAT_RE.search(w))
    return mixed / len(words)

def make_book_id(pdf_path: Path) -> str:
    return f"{pdf_path.stem}_{hashlib.sha256(pdf_path.read_bytes()).hexdigest()[:12]}"

def _is_garbage_char(ch: str) -> bool:
    code = ord(ch)
    return any(start <= code <= end for start, end in GARBAGE_RANGES)

def _assess_quality(text: str, pages_total: int) -> dict:
    if not text:
        return {"total_chars": 0, "garbage_chars": 0, "garbage_ratio": 1.0, "is_clean": False}
    total = len(text)
    garbage = sum(1 for ch in text if _is_garbage_char(ch))
    ratio = garbage / total if total > 0 else 1.0
    mixed_ratio = _mixed_word_ratio(text)
    is_clean = ratio < GARBAGE_RATIO_THRESHOLD and total > (MIN_TEXT_PER_PAGE * pages_total) and mixed_ratio < MIXED_WORD_RATIO_THRESHOLD
    return {"total_chars": total, "garbage_chars": garbage, "garbage_ratio": round(ratio, 3), "is_clean": is_clean, "mixed_ratio": round(mixed_ratio, 3)}

def _extract_text_fast(pdf_path: Path) -> tuple[str, dict]:
    doc = pymupdf.open(str(pdf_path))
    pages_total = doc.page_count
    pages_md = []

    for page_num in range(pages_total):
        page = doc[page_num]
        text = page.get_text("text")
        pages_md.append(f"<!-- PAGE {page_num + 1} -->\n\n{text}")

    doc.close()

    md_text = "\n\n".join(pages_md)
    report = {
        "method": "pymupdf",
        "pages_total": pages_total,
        "quality": _assess_quality(md_text, pages_total),
    }
    return md_text, report

def _ocr_kwargs() -> dict:
    """Optional Cyrillic-capable RapidOCR models (see scripts/fetch_ocr_models.py).

    Looks for rec.onnx and dict.txt (and optionally det.onnx) in AKB_OCR_MODELS_DIR,
    default data/models/ocr; AKB_OCR_REC_MODEL, AKB_OCR_REC_KEYS, AKB_OCR_DET_MODEL override single files.
    Without them RapidOCR uses its default models, which misread Cyrillic as Latin look-alikes.
    """
    import os as _os

    folder = Path(_os.getenv("AKB_OCR_MODELS_DIR") or Path(__file__).resolve().parents[2] / "data" / "models" / "ocr")
    rec = Path(_os.getenv("AKB_OCR_REC_MODEL") or folder / "rec.onnx")
    keys = Path(_os.getenv("AKB_OCR_REC_KEYS") or folder / "dict.txt")
    det = Path(_os.getenv("AKB_OCR_DET_MODEL") or folder / "det.onnx")
    if not (rec.is_file() and keys.is_file()):
        return {}
    kwargs = {"rec_model_path": str(rec), "rec_keys_path": str(keys)}
    if det.is_file():
        kwargs["det_model_path"] = str(det)
    return kwargs


def _extract_text_ocr(pdf_path: Path) -> tuple[str, dict]:
    ocr = RapidOCR(**_ocr_kwargs())
    doc = pymupdf.open(str(pdf_path))
    pages_total = doc.page_count
    pages_md = []
    ocr_pages = 0
    empty_pages = 0

    for page_num in range(pages_total):
        pix = doc[page_num].get_pixmap(dpi=OCR_DPI)
        result, _ = ocr(pix.tobytes("png"))
        if result:
            ocr_text = "\n".join(item[1] for item in result)
            pages_md.append(f"<!-- PAGE {page_num + 1} -->\n\n{ocr_text}")
            ocr_pages += 1
        else:
            empty_pages += 1
            pages_md.append(f"<!-- PAGE {page_num + 1} -->\n\n")

    doc.close()

    md_text = "\n\n".join(pages_md)
    report = {
        "method": "rapidocr",
        "pages_total": pages_total,
        "pages_ocr": ocr_pages,
        "pages_empty": empty_pages,
        "quality": _assess_quality(md_text, pages_total),
    }
    return md_text, report

def extract_pdf(pdf_path: Path, book_id: Optional[str] = None) -> dict:
    """
    Извлекает текст из PDF.
    Если book_id передан явно — используется он (для случая, когда pdf_path
    указывает на копию source.pdf, а book_id вычислен от оригинального имени).
    """
    if book_id is None:
        book_id = make_book_id(pdf_path)

    book_dir = LIBRARY_DIR / book_id
    book_dir.mkdir(parents=True, exist_ok=True)
    markdown_path = book_dir / "book.md"
    json_path = book_dir / "book.json"

    markdown, report = _extract_text_fast(pdf_path)
    if not report["quality"]["is_clean"]:
        markdown, report = _extract_text_ocr(pdf_path)
        report["fallback_reason"] = "fast_path_garbage" if report["quality"]["total_chars"] > 0 else "fast_path_empty"

    status = "clean" if report["quality"]["is_clean"] else ("ocr" if report["quality"]["total_chars"] > 500 and report["quality"].get("mixed_ratio", 0.0) < MIXED_WORD_RATIO_THRESHOLD else "low_quality")
    report["status"] = status

    markdown_path.write_text(markdown, encoding="utf-8")
    json_path.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"  -> method: {report['method']}, status: {status}, garbage: {report['quality']['garbage_ratio']*100:.1f}%")

    return {
        "book_id": book_id,
        "pdf_path": str(pdf_path),
        "markdown_path": str(markdown_path),
        "json_path": str(json_path),
        "markdown": markdown,
        "structured": report,
    }