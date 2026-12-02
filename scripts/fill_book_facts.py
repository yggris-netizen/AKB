"""Заполняет фактические поля books из book.json и файлов (только пустые поля).

Запуск из корня проекта:
  python .\scripts\fill_book_facts.py            # dry-run
  python .\scripts\fill_book_facts.py --apply

Правила:
  file_size  = размер source.pdf
  pdf_type   = 'scanned', если извлечение шло через RapidOCR, иначе 'text'
               (отличить 'mixed' можно только постраничным анализом, его здесь нет)
  ocr_status = 'processed' при RapidOCR, иначе 'not_required';
               'needs_reprocessing', если чанки покрывают менее 50% страниц PDF
quality_status НЕ заполняется: он ставится только после ручной проверки.
"""
import argparse
import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DB = ROOT / "data" / "knowledge_base.sqlite3"
COVERAGE_MIN = 0.5


def resolve(value):
    if not value:
        return None
    path = Path(value)
    return path if path.is_absolute() else ROOT / path


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    if not DB.exists():
        print("БД не найдена:", DB)
        return 2
    if args.apply:
        conn = sqlite3.connect(DB)
    else:
        conn = sqlite3.connect(DB.as_uri() + "?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row

    books = conn.execute(
        "SELECT book_id, pdf_path, json_path, file_size, pdf_type, ocr_status "
        "FROM books ORDER BY book_id"
    ).fetchall()

    updates = []
    flagged = []
    for b in books:
        pdf, js = resolve(b["pdf_path"]), resolve(b["json_path"])
        report = {}
        if js and js.exists():
            try:
                report = json.loads(js.read_text(encoding="utf-8"))
            except Exception:
                report = {}
        method = report.get("method")
        pages_total = report.get("pages_total")

        new = {}
        if not b["file_size"] and pdf and pdf.exists():
            new["file_size"] = pdf.stat().st_size
        if not b["pdf_type"] and method:
            new["pdf_type"] = "scanned" if method == "rapidocr" else "text"
        if not b["ocr_status"] and method:
            status = "processed" if method == "rapidocr" else "not_required"
            n_chunks, covered = conn.execute(
                "SELECT COUNT(*), COUNT(DISTINCT page_start) FROM chunks WHERE book_id = ?",
                (b["book_id"],)).fetchone()
            if n_chunks and pages_total and covered / pages_total < COVERAGE_MIN:
                status = "needs_reprocessing"
                flagged.append((b["book_id"], covered, pages_total))
            elif not n_chunks:
                print(f"ВНИМАНИЕ: у {b['book_id'][:50]} нет чанков, покрытие не оценено")
            new["ocr_status"] = status
        if new:
            updates.append((b["book_id"], new))

    print(f"Режим: {'APPLY' if args.apply else 'DRY-RUN'}")
    print(f"Книг: {len(books)}, к обновлению: {len(updates)}")
    for book_id, new in updates:
        print(f"  {book_id[:55]}: {new}")
    if flagged:
        print("\nПокрытие текстом ниже 50% (needs_reprocessing):")
        for book_id, covered, total in flagged:
            print(f"  {book_id[:55]}: страниц с чанками {covered} из {total}")

    allowed = {"file_size", "pdf_type", "ocr_status"}
    if args.apply:
        with conn:
            for book_id, new in updates:
                cols = [c for c in new if c in allowed]
                sets = ", ".join(f"{c} = ?" for c in cols)
                conn.execute(
                    f"UPDATE books SET {sets}, updated_at = CURRENT_TIMESTAMP WHERE book_id = ?",
                    [new[c] for c in cols] + [book_id])
        print("\nПрименено.")
    else:
        print("\nDRY-RUN: ничего не изменено.")
    conn.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())