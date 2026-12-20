"""Синтетические PDF для тестов pdfflow (без реальных книг и без папки data/)."""

from __future__ import annotations

from pathlib import Path

import pymupdf

LINE = "The quick brown fox jumps over the lazy dog, line {line} of page {page}."


def _text_page(doc: "pymupdf.Document", number: int, lines: int = 25) -> None:
    page = doc.new_page()
    for i in range(lines):
        page.insert_text((50, 60 + i * 14), LINE.format(line=i, page=number), fontsize=10)


def _image_page(doc: "pymupdf.Document", hidden_text: str | None = None) -> None:
    page = doc.new_page()
    pix = pymupdf.Pixmap(pymupdf.csGRAY, pymupdf.IRect(0, 0, 100, 140), False)
    pix.clear_with(200)
    page.insert_image(page.rect, pixmap=pix)
    if hidden_text:
        # невидимый текстовый слой, как после распознавания
        page.insert_text((50, 100), hidden_text, fontsize=10, render_mode=3)


def make_text_pdf(path: Path, pages: int = 12, toc: bool = True) -> Path:
    doc = pymupdf.open()
    for n in range(1, pages + 1):
        _text_page(doc, n)
    if toc:
        doc.set_toc([[1, "Intro", 1], [1, "Middle", pages // 2], [2, "End", pages]])
    doc.save(path)
    doc.close()
    return path


def make_scan_pdf(path: Path, pages: int = 12) -> Path:
    doc = pymupdf.open()
    for _ in range(pages):
        _image_page(doc)
    doc.save(path)
    doc.close()
    return path


def make_mixed_pdf(path: Path, text_pages: int = 6, image_pages: int = 4) -> Path:
    doc = pymupdf.open()
    for n in range(1, text_pages + 1):
        _text_page(doc, n)
    for _ in range(image_pages):
        _image_page(doc)
    doc.set_toc([[1, "Intro", 1]])
    doc.save(path)
    doc.close()
    return path


def make_ocr_layer_pdf(path: Path, pages: int = 12) -> Path:
    doc = pymupdf.open()
    for _ in range(pages):
        _image_page(doc, hidden_text="hidden recognised text " * 6)
    doc.set_toc([[1, "Intro", 1]])
    doc.save(path)
    doc.close()
    return path


def make_sparse_pdf(path: Path, text_pages: int = 8, empty_pages: int = 4) -> Path:
    doc = pymupdf.open()
    for n in range(1, text_pages + 1):
        _text_page(doc, n)
    for _ in range(empty_pages):
        doc.new_page()
    doc.set_toc([[1, "Intro", 1]])
    doc.save(path)
    doc.close()
    return path


def make_encrypted_pdf(path: Path) -> Path:
    doc = pymupdf.open()
    for n in range(1, 4):
        _text_page(doc, n)
    doc.save(path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="user-secret", owner_pw="owner-secret")
    doc.close()
    return path


def make_corrupted_pdf(path: Path) -> Path:
    path.write_bytes(b"this is definitely not a pdf file\n" * 20)
    return path
