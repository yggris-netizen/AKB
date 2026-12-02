import io
import sys
from pathlib import Path

import pytest

img2pdf = pytest.importorskip("img2pdf")
import pymupdf  # noqa: E402
from PIL import Image  # noqa: E402

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ocr_scan_pdf as ocr  # noqa: E402


def scan_pdf(path, image):
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    doc = pymupdf.open()
    page = doc.new_page(width=437, height=648)
    page.insert_image(page.rect, stream=buffer.getvalue())
    doc.save(path)
    doc.close()


def test_page_range():
    assert ocr.page_range(None, 5) == [0, 1, 2, 3, 4]
    assert ocr.page_range("2-3", 5) == [1, 2]
    assert ocr.page_range("4", 5) == [3]
    with pytest.raises(SystemExit):
        ocr.page_range("3-9", 5)


def test_bilevel_page_becomes_ccitt(tmp_path):
    source = tmp_path / "scan.pdf"
    image = Image.new("1", (1200, 1800), 1)
    image.paste(0, (100, 100, 900, 140))
    buffer = io.BytesIO()
    image.save(buffer, format="TIFF", compression="group4")
    source.write_bytes(img2pdf.convert(buffer.getvalue(), layout_fun=img2pdf.get_layout_fun((437, 648))))
    doc = pymupdf.open(source)
    image, dpi = ocr.page_image(doc, 0)
    data, kind, out_dpi = ocr.encode_page(image, dpi)
    assert kind == "tiff" and out_dpi == dpi and 190 < dpi < 200


def test_color_page_is_downscaled_jpeg(tmp_path):
    source = tmp_path / "scan.pdf"
    scan_pdf(source, Image.new("RGB", (3600, 5400), (200, 30, 30)))
    doc = pymupdf.open(source)
    image, dpi = ocr.page_image(doc, 0)
    data, kind, out_dpi = ocr.encode_page(image, dpi)
    assert kind == "jpeg" and out_dpi == ocr.COLOR_DPI
    assert Image.open(io.BytesIO(data)).width == round(3600 * ocr.COLOR_DPI / dpi)


def test_refuses_to_overwrite_and_to_use_source_as_target(tmp_path, capsys):
    source = tmp_path / "scan.pdf"
    scan_pdf(source, Image.new("1", (600, 900), 1))
    with pytest.raises(SystemExit):
        ocr.main([str(source), str(source)])


def test_assemble_does_not_hold_files_open(tmp_path):
    import os

    if not os.path.isdir("/proc/self/fd"):
        pytest.skip("счётчик дескрипторов есть только в Linux")
    source = tmp_path / "scan.pdf"
    scan_pdf(source, Image.new("RGB", (600, 900), (10, 10, 10)))
    work = tmp_path / "work"
    work.mkdir()
    for tag in ("0001",):
        (work / f"page_{tag}.pdf").write_bytes(source.read_bytes())
        (work / f"text_{tag}.pdf").write_bytes(source.read_bytes())
    before = len(os.listdir("/proc/self/fd"))
    ocr.assemble(source, tmp_path / "out.pdf", [0] * 1, work)
    for _ in range(30):
        ocr.assemble(source, tmp_path / "out2.pdf", [0], work)
    assert len(os.listdir("/proc/self/fd")) - before <= 2
