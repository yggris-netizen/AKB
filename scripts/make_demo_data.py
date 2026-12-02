"""Сборка демо-данных: четыре короткие учебные книги (оригинальный текст из demo/books),
PDF с оглавлением, база SQLite с полнотекстовым индексом и программа обучения.

  .\\.venv\\Scripts\\python.exe scripts\\make_demo_data.py            собрать в demo_data\\
  .\\.venv\\Scripts\\python.exe scripts\\make_demo_data.py --force    собрать заново

Ollama не нужна: векторный индекс не строится, поиск работает по словам (FTS5).
Русские книги требуют шрифта с кириллицей: Arial или Segoe UI (Windows), DejaVu или
Liberation (Linux), либо путь в переменной AKB_DEMO_FONT. Без шрифта они пропускаются.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import sqlite3
import sys
from pathlib import Path

import pymupdf

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

PAGE_W, PAGE_H, MARGIN = 420, 595, 44
FONT_CANDIDATES = (
    r"C:\Windows\Fonts\arial.ttf",
    r"C:\Windows\Fonts\segoeui.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    "/Library/Fonts/Arial Unicode.ttf",
    "/System/Library/Fonts/Supplemental/Arial.ttf",
)
COVER_COLORS = {"en": ((0.10, 0.20, 0.35), (0.95, 0.95, 0.92)), "ru": ((0.30, 0.14, 0.18), (0.97, 0.94, 0.90))}


def find_font() -> str | None:
    custom = os.getenv("AKB_DEMO_FONT")
    for candidate in ((custom,) if custom else ()) + FONT_CANDIDATES:
        if candidate and Path(candidate).is_file():
            return candidate
    return None


def parse_book(path: Path) -> dict:
    """Книга в формате: блок «---» с title, authors, year, language, затем разделы «## Заголовок»."""
    raw = path.read_text(encoding="utf-8")
    _, header, body = raw.split("---", 2)
    meta = dict(line.split(":", 1) for line in header.strip().splitlines())
    meta = {key.strip(): value.strip() for key, value in meta.items()}
    sections = []
    for block in body.split("\n## ")[0:]:
        block = block.strip()
        if not block:
            continue
        block = block.removeprefix("## ")
        title, _, text = block.partition("\n")
        sections.append({"title": title.strip(), "text": text.strip()})
    return {
        "slug": path.stem, "title": meta["title"], "authors": [meta["authors"]],
        "year": int(meta["year"]), "language": meta["language"], "sections": sections,
        "sha256": hashlib.sha256(raw.encode("utf-8")).hexdigest(),
    }


def _draw(page: pymupdf.Page, rect: pymupdf.Rect, text: str, size: float, font: str | None, color=(0.1, 0.1, 0.1)):
    """Вписывает текст в рамку, уменьшая кегль, пока он не поместится."""
    kwargs = {"fontname": "demo", "fontfile": font} if font else {"fontname": "helv"}
    while size >= 7:
        if page.insert_textbox(rect, text, fontsize=size, color=color, **kwargs) >= 0:
            return
        size -= 0.5
    raise RuntimeError("текст не помещается на страницу")


def write_pdf(book: dict, path: Path, font: str | None) -> None:
    dark, light = COVER_COLORS.get(book["language"], COVER_COLORS["en"])
    doc = pymupdf.open()
    cover = doc.new_page(width=PAGE_W, height=PAGE_H)
    cover.draw_rect(cover.rect, color=dark, fill=dark)
    _draw(cover, pymupdf.Rect(36, 120, PAGE_W - 36, 340), book["title"], 28, font, light)
    _draw(cover, pymupdf.Rect(36, 480, PAGE_W - 36, 540), ", ".join(book["authors"]) + f"\n{book['year']}", 13, font, light)
    toc = []
    for number, section in enumerate(book["sections"], start=2):
        page = doc.new_page(width=PAGE_W, height=PAGE_H)
        _draw(page, pymupdf.Rect(MARGIN, 48, PAGE_W - MARGIN, 96), section["title"], 15, font)
        _draw(page, pymupdf.Rect(MARGIN, 104, PAGE_W - MARGIN, PAGE_H - 52), section["text"], 12, font)
        _draw(page, pymupdf.Rect(0, PAGE_H - 34, PAGE_W, PAGE_H - 14), str(number - 1), 9, font, (0.4, 0.4, 0.4))
        toc.append([1, section["title"], number])
    doc.set_toc(toc)
    doc.set_metadata({"title": book["title"], "author": ", ".join(book["authors"])})
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        doc.subset_fonts()  # без этого каждый PDF несёт шрифт целиком (около 400 КБ)
    except Exception:  # noqa: BLE001  (нужен пакет fontTools; без него просто крупнее)
        pass
    doc.save(path, garbage=3, deflate=True)
    doc.close()


def build(dest: Path, books_dir: Path | None = None, program_template: Path | None = None,
          force: bool = False) -> dict:
    """Собирает демо-данные в dest. Возвращает {'books': [...], 'skipped': [...], 'db': Path, 'program': Path}."""
    from akb import db

    books_dir = books_dir or ROOT / "demo" / "books"
    program_template = program_template or ROOT / "demo" / "program.json"
    dest = Path(dest)
    if dest.exists() and force:
        shutil.rmtree(dest)
    dest.mkdir(parents=True, exist_ok=True)
    db_path = dest / "knowledge_base.sqlite3"
    if db_path.exists():
        raise FileExistsError(f"{db_path} уже есть; используйте force=True для пересборки")

    font = find_font()
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.executescript(db.SCHEMA)
    db._ensure_columns(conn)
    built, skipped, sha_by_slug = [], [], {}
    for path in sorted(books_dir.glob("*.md")):
        book = parse_book(path)
        if book["language"] != "en" and not font:
            skipped.append(book["slug"])
            continue
        book_id = f"pdf_{book['sha256']}"
        pdf = dest / "library" / book_id / "source.pdf"
        write_pdf(book, pdf, font)
        db.upsert_book(conn, {
            "book_id": book_id, "title": book["title"], "authors": book["authors"], "year": book["year"],
            "language": book["language"], "topics": ["machine learning", "demo"], "level": "beginner",
            "book_type": "textbook", "confidence": 1.0, "needs_review": False,
            "pdf_path": str(pdf.resolve()), "status": "indexed", "sha256": book["sha256"],
            "metadata_status": "manual_confirmed",
        })
        db.insert_chunks(conn, [
            {"chunk_id": f"{book_id}:{i}", "book_id": book_id, "page_start": i + 1, "page_end": i + 1,
             "text": f"{s['title']}\n\n{s['text']}", "chapter": s["title"], "section": None}
            for i, s in enumerate(book["sections"], start=1)])
        sha_by_slug[book["slug"]] = book["sha256"]
        built.append({"slug": book["slug"], "book_id": book_id, "pages": len(book["sections"]) + 1,
                      "language": book["language"]})
    conn.close()

    program = json.loads(program_template.read_text(encoding="utf-8"))
    program["books"] = {code: [sha_by_slug.get(slug, slug), title]
                        for code, (slug, title) in program["books"].items()}
    program_path = dest / "program.json"
    program_path.write_text(json.dumps(program, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"books": built, "skipped": skipped, "db": db_path, "program": program_path}


def main(argv=None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    parser = argparse.ArgumentParser(description="Сборка демо-данных AKB")
    parser.add_argument("--dest", type=Path, default=ROOT / "demo_data")
    parser.add_argument("--force", action="store_true", help="удалить папку и собрать заново")
    args = parser.parse_args(argv)
    try:
        result = build(args.dest, force=args.force)
    except FileExistsError as error:
        print(error)
        return 1
    for item in result["books"]:
        print(f"  {item['slug']}: {item['pages']} страниц ({item['language']})")
    if result["skipped"]:
        print("Пропущены (нет шрифта с кириллицей, задайте AKB_DEMO_FONT):", ", ".join(result["skipped"]))
    print(f"Демо-данные готовы: {args.dest}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
