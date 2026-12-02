"""Распознавание сканированного PDF и сжатие: исходный файл не меняется.

  .\\.venv\\Scripts\\python.exe scripts\\ocr_scan_pdf.py ИСХОДНЫЙ.pdf РЕЗУЛЬТАТ.pdf
  .\\.venv\\Scripts\\python.exe scripts\\ocr_scan_pdf.py ИСХОДНЫЙ.pdf РЕЗУЛЬТАТ.pdf --pages 1-20
  .\\.venv\\Scripts\\python.exe scripts\\ocr_scan_pdf.py ИСХОДНЫЙ.pdf РЕЗУЛЬТАТ.pdf --jobs 4

Для каждой страницы берётся картинка скана, Tesseract (rus+eng) строит невидимый
текстовый слой, страница пересобирается: чёрно-белые картинки кодируются CCITT G4
(без потерь), цветные и серые сжимаются в JPEG. Результат — PDF того же размера
страниц с текстовым слоем.

Промежуточные страницы лежат в папке рядом с результатом (<имя>.work): после обрыва
повторный запуск продолжает с того места, где остановился. Нужен Tesseract с языками
rus и eng (Windows: winget install UB-Mannheim.TesseractOCR).
"""
from __future__ import annotations

import argparse
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import img2pdf
import pymupdf
from PIL import Image

Image.MAX_IMAGE_PIXELS = None
COLOR_DPI = 300     # цветные и серые страницы уменьшаются до этого разрешения
COLOR_QUALITY = 72  # качество JPEG для них
TESSERACT_CANDIDATES = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)


def find_tesseract() -> str:
    found = shutil.which("tesseract")
    if found:
        return found
    for path in TESSERACT_CANDIDATES:
        if Path(path).is_file():
            return path
    raise SystemExit("Tesseract не найден. Установите: winget install UB-Mannheim.TesseractOCR")


def check_languages(tesseract: str, lang: str) -> None:
    out = subprocess.run([tesseract, "--list-langs"], capture_output=True, text=True, check=True).stdout.split()
    missing = [item for item in lang.split("+") if item not in out]
    if missing:
        raise SystemExit(f"У Tesseract нет языков: {', '.join(missing)}")


def page_range(text: str | None, total: int) -> list[int]:
    if not text:
        return list(range(total))
    first, _, last = text.partition("-")
    start, end = int(first), int(last or first)
    if not 1 <= start <= end <= total:
        raise SystemExit(f"Страницы {text}: в файле {total} страниц")
    return list(range(start - 1, end))


def page_image(doc: pymupdf.Document, index: int) -> tuple[Image.Image, float]:
    """Самая крупная картинка страницы и её разрешение в dpi."""
    page = doc[index]
    images = page.get_images(full=True)
    if not images:
        pix = page.get_pixmap(dpi=300, colorspace=pymupdf.csGRAY)
        return Image.open(io.BytesIO(pix.tobytes("png"))), 300.0
    best = max(images, key=lambda item: item[2] * item[3])
    data = doc.extract_image(best[0])
    image = Image.open(io.BytesIO(data["image"]))
    image.load()
    return image, image.width / (page.rect.width / 72)


def is_bilevel(image: Image.Image) -> bool:
    """Чёрно-белая картинка без цвета: 1 бит или не более двух серых оттенков."""
    if image.mode == "1":
        return True
    if image.mode not in ("L", "P"):
        return False
    colors = image.convert("RGB").getcolors(3)
    return colors is not None and len(colors) <= 2 and all(r == g == b for _, (r, g, b) in colors)


def encode_page(image: Image.Image, dpi: float) -> tuple[bytes, str, float]:
    """(байты картинки, формат, итоговое dpi). Чёрно-белое: CCITT G4; прочее: JPEG."""
    bilevel = is_bilevel(image)
    if bilevel:
        buffer = io.BytesIO()
        image.convert("1").save(buffer, format="TIFF", compression="group4", dpi=(dpi, dpi))
        return buffer.getvalue(), "tiff", dpi
    if dpi > COLOR_DPI:
        scale = COLOR_DPI / dpi
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.LANCZOS)
        dpi = COLOR_DPI
    buffer = io.BytesIO()
    image.convert("RGB" if image.mode not in ("L", "RGB") else image.mode).save(
        buffer, format="JPEG", quality=COLOR_QUALITY, optimize=True, dpi=(dpi, dpi))
    return buffer.getvalue(), "jpeg", dpi


def process_page(src: Path, index: int, work: Path, tesseract: str, lang: str) -> int:
    """Готовит work/page_NNNN.pdf (картинка) и work/text_NNNN.pdf (текстовый слой)."""
    tag = f"{index + 1:04d}"
    done = work / f"done_{tag}"
    if done.exists():
        return 0
    doc = pymupdf.open(src)
    try:
        image, dpi = page_image(doc, index)
        width_pt, height_pt = doc[index].rect.width, doc[index].rect.height
    finally:
        doc.close()
    data, kind, out_dpi = encode_page(image, dpi)

    ocr_source = work / f"ocr_{tag}.png"
    gray = image.convert("L")
    if dpi > 400:  # распознаванию хватает 400 dpi; быстрее и без потери точности
        scale = 400 / dpi
        gray = gray.resize((round(gray.width * scale), round(gray.height * scale)), Image.LANCZOS)
        ocr_dpi = 400
    else:
        ocr_dpi = round(dpi)
    gray.save(ocr_source, dpi=(ocr_dpi, ocr_dpi))
    base = work / f"text_{tag}"
    env = dict(os.environ, OMP_THREAD_LIMIT="1")
    result = subprocess.run(
        [tesseract, str(ocr_source), str(base), "-l", lang, "--psm", "1", "--dpi", str(ocr_dpi),
         "-c", "textonly_pdf=1", "pdf"],
        capture_output=True, text=True, env=env)
    if result.returncode != 0 or not base.with_suffix(".pdf").is_file():
        raise RuntimeError(f"страница {index + 1}: Tesseract завершился с ошибкой: {result.stderr.strip()[:300]}")
    ocr_source.unlink(missing_ok=True)

    layout = img2pdf.get_layout_fun((width_pt, height_pt))
    (work / f"page_{tag}.pdf").write_bytes(img2pdf.convert(data, layout_fun=layout))
    done.write_text(f"{kind} {len(data)}", encoding="ascii")
    return len(data)


def open_in_memory(path: Path) -> pymupdf.Document:
    """Страницы читаются в память: открытый файл на каждую страницу упирается в предел
    дескрипторов (в Windows около 512 страниц)."""
    return pymupdf.open(stream=path.read_bytes(), filetype="pdf")


def assemble(src: Path, dst: Path, pages: list[int], work: Path) -> None:
    source = pymupdf.open(src)
    out = pymupdf.open()
    for index in pages:
        tag = f"{index + 1:04d}"
        picture = open_in_memory(work / f"page_{tag}.pdf")
        out.insert_pdf(picture)
        picture.close()
        page = out[-1]
        text = open_in_memory(work / f"text_{tag}.pdf")
        page.show_pdf_page(page.rect, text, 0, overlay=True)
        text.close()
    meta = source.metadata or {}
    out.set_metadata({k: v for k, v in meta.items() if k in ("title", "author", "subject", "keywords")})
    source.close()
    tmp = dst.with_suffix(".tmp")
    out.save(tmp, garbage=4, deflate=True, clean=True)
    out.close()
    os.replace(tmp, dst)


def report(dst: Path, pages: int) -> None:
    doc = pymupdf.open(dst)
    chars = [len(page.get_text()) for page in doc]
    empty = [i + 1 for i, n in enumerate(chars) if n < 20]
    doc.close()
    print(f"Страниц в результате: {pages}; знаков текста: {sum(chars)}")
    print(f"Страниц почти без текста (меньше 20 знаков): {len(empty)}" + (f", номера: {empty[:30]}" if empty else ""))
    print(f"Размер результата: {dst.stat().st_size / 1048576:.1f} МБ")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Распознавание и сжатие сканированного PDF")
    parser.add_argument("source", type=Path)
    parser.add_argument("target", type=Path)
    parser.add_argument("--pages", help="например 1-20; по умолчанию все")
    parser.add_argument("--lang", default="rus+eng")
    parser.add_argument("--jobs", type=int, default=max(1, (os.cpu_count() or 2) // 2))
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    source, target = args.source.resolve(), args.target.resolve()
    if not source.is_file():
        raise SystemExit(f"Нет файла: {source}")
    if target == source:
        raise SystemExit("Результат не может совпадать с исходным файлом")
    if target.exists():
        raise SystemExit(f"Файл уже есть, перезаписывать не буду: {target}")
    tesseract = find_tesseract()
    check_languages(tesseract, args.lang)

    probe = pymupdf.open(source)
    pages = page_range(args.pages, probe.page_count)
    total_source_pages = probe.page_count
    probe.close()
    work = target.with_suffix(".work")
    work.mkdir(parents=True, exist_ok=True)
    print(f"Исходный файл: {source.name}, страниц {total_source_pages}; обрабатывается {len(pages)}, потоков {args.jobs}")

    started = time.time()
    finished = 0
    with ThreadPoolExecutor(max_workers=args.jobs) as pool:
        futures = {pool.submit(process_page, source, index, work, tesseract, args.lang): index for index in pages}
        for future in futures:
            future.result()
            finished += 1
            if finished % 10 == 0 or finished == len(pages):
                rate = (time.time() - started) / finished
                print(f"  {finished}/{len(pages)}, осталось около {rate * (len(pages) - finished) / 60:.1f} мин", flush=True)

    assemble(source, target, pages, work)
    shutil.rmtree(work, ignore_errors=True)
    report(target, len(pages))
    return 0


if __name__ == "__main__":
    sys.exit(main())
