"""Тесты этапов method и ocr. Tesseract не нужен: распознавание подменяется скриптом-заглушкой."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

try:
    import pymupdf
except ImportError:
    import fitz as pymupdf

from pdfflow.config import Config
from pdfflow.jobs import JobStore
from pdfflow.pipeline import run_job

TEXT = ("Models are trained by minimizing an error function over many examples. "
        "Each pass adjusts the parameters a little. ") * 6

# Имитация распознавания: каждая страница превращается в картинку и получает текст;
# закладки, как у настоящего скрипта, не переносятся. Лишние аргументы игнорируются.
FAKE_OCR = '''
import sys
try:
    import pymupdf
except ImportError:
    import fitz as pymupdf
TEXT = %r
src = pymupdf.open(sys.argv[1])
out = pymupdf.open()
for page in src:
    pix = page.get_pixmap(dpi=40)
    new = out.new_page(width=page.rect.width, height=page.rect.height)
    new.insert_image(new.rect, pixmap=pix)
    new.insert_textbox(pymupdf.Rect(20, 20, new.rect.width - 20, new.rect.height - 20), TEXT, fontsize=8)
out.save(sys.argv[2])
print("done", len(src))
''' % TEXT

FAILING_OCR = 'import sys\nprint("tesseract is not installed")\nsys.exit(3)\n'


def _image_page(doc) -> None:
    page = doc.new_page()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 140))
    pix.set_rect(pix.irect, (240, 240, 240))
    page.insert_image(page.rect, pixmap=pix)


def _scan_pdf(path: Path, pages: int = 12, toc: bool = True) -> Path:
    doc = pymupdf.open()
    for _ in range(pages):
        _image_page(doc)
    if toc:
        doc.set_toc([[1, "Chapter 1", 1], [2, "Section 1.1", 2], [1, "Chapter 2", 5]])
    doc.save(path)
    doc.close()
    return path


def _mixed_pdf(path: Path, text_pages: int = 6, image_pages: int = 6) -> Path:
    doc = pymupdf.open()
    for i in range(text_pages):
        doc.new_page().insert_textbox(pymupdf.Rect(40, 40, 555, 800), f"page {i}. " + TEXT, fontsize=10)
    for _ in range(image_pages):
        _image_page(doc)
    doc.save(path)
    doc.close()
    return path


def _text_pdf(path: Path, pages: int = 12) -> Path:
    doc = pymupdf.open()
    for i in range(pages):
        doc.new_page().insert_textbox(pymupdf.Rect(40, 40, 555, 800), f"page {i}. " + TEXT, fontsize=10)
    doc.save(path)
    doc.close()
    return path


def _script(tmp_path: Path, body: str) -> Path:
    path = tmp_path / "fake_ocr.py"
    path.write_text(body, encoding="utf-8")
    return path


def _run(tmp_path: Path, pdf: Path, force: bool = False, **cfg):
    cfg.setdefault("ocr_enabled", True)
    cfg.setdefault("ocr_min_dpi", 0)
    config = Config(work_dir=tmp_path / "work", **cfg)
    job, _ = JobStore(config.work_dir).add(pdf, copy_mode="copy")
    return job, config, run_job(job, config, force=force)


def test_text_book_is_used_as_is_and_ocr_is_skipped(tmp_path):
    job, _, out = _run(tmp_path, _text_pdf(tmp_path / "t.pdf"))
    assert out.status == "done"
    assert job.read_artifact("method")["decision"] == "as_is"
    assert job.read_artifact("ocr")["performed"] is False
    assert not (job.dir / "ocr" / "result.pdf").exists()


def test_scan_is_recognized_and_bookmarks_are_transferred(tmp_path):
    pdf = _scan_pdf(tmp_path / "scan.pdf")
    script = _script(tmp_path, FAKE_OCR)
    job, _, out = _run(tmp_path, pdf, ocr_script=script)
    assert job.read_artifact("quality")["class"] == "scan"
    assert job.read_artifact("method")["decision"] == "ocr"
    assert out.status == "done", job.manifest
    art = job.read_artifact("ocr")
    assert art["performed"] and art["result"]["pages"] == 12
    assert art["before"]["class"] == "scan" and art["after"]["class"] != "scan"
    assert art["after"]["score"] > art["before"]["score"]
    # исходный файл не тронут, результат лежит отдельно и с закладками
    result = job.dir / "ocr" / "result.pdf"
    with pymupdf.open(result) as doc:
        assert doc.get_toc() == [[1, "Chapter 1", 1], [2, "Section 1.1", 2], [1, "Chapter 2", 5]]
    assert art["bookmarks"] == {"source": 3, "transferred": 3, "dropped": 0}
    with pymupdf.open(job.source_path) as doc:
        assert doc.get_toc()[0][1] == "Chapter 1"
    assert art["result"]["sha256"] != job.manifest["sha256"]


def test_mixed_needs_decision_unless_allowed(tmp_path):
    pdf = _mixed_pdf(tmp_path / "mixed.pdf")
    script = _script(tmp_path, FAKE_OCR)
    job, config, out = _run(tmp_path, pdf, ocr_script=script)
    assert job.read_artifact("quality")["class"] == "mixed"
    assert out.status == "needs_decision" and out.executed[-1] == "method"
    assert job.read_artifact("method")["recommendation"] == "ocr"

    allowed = Config(work_dir=config.work_dir, ocr_script=script, ocr_mixed=True, ocr_enabled=True, ocr_min_dpi=0)
    again = run_job(JobStore(allowed.work_dir).get(job.job_id), allowed, force=True)
    assert again.status == "done"
    assert JobStore(allowed.work_dir).get(job.job_id).read_artifact("ocr")["performed"] is True


def test_failing_script_marks_job_failed_with_reason(tmp_path):
    pdf = _scan_pdf(tmp_path / "scan.pdf", toc=False)
    job, _, out = _run(tmp_path, pdf, ocr_script=_script(tmp_path, FAILING_OCR))
    assert out.status == "failed"
    assert "tesseract is not installed" in out.error and "ocr" in job.manifest["reason"]


def test_missing_script_marks_job_failed(tmp_path):
    pdf = _scan_pdf(tmp_path / "scan.pdf", toc=False)
    job, _, out = _run(tmp_path, pdf, ocr_script=tmp_path / "no_such_script.py")
    assert out.status == "failed" and "не найден" in out.error


def test_existing_result_is_reused_on_rerun(tmp_path):
    pdf = _scan_pdf(tmp_path / "scan.pdf")
    script = _script(tmp_path, FAKE_OCR)
    job, config, out = _run(tmp_path, pdf, ocr_script=script)
    assert out.status == "done"
    # скрипт теперь сломан: повторное распознавание не должно запускаться
    broken = Config(work_dir=config.work_dir, ocr_script=_script(tmp_path, FAILING_OCR), ocr_enabled=True, ocr_min_dpi=0)
    reloaded = JobStore(config.work_dir).get(job.job_id)
    reloaded.reset_stage("ocr")
    reloaded.save()
    again = run_job(reloaded, broken)
    assert again.status == "done"
    assert JobStore(config.work_dir).get(job.job_id).read_artifact("ocr")["reused"] is True


def test_selection_uses_quality_after_ocr(tmp_path):
    pdf = _scan_pdf(tmp_path / "scan.pdf", toc=False)
    job, _, out = _run(tmp_path, pdf, ocr_script=_script(tmp_path, FAKE_OCR))
    selection = job.read_artifact("selection")
    after = job.read_artifact("ocr")["after"]
    assert selection["new"]["verdict"] == after["verdict"] and selection["new"]["class"] == after["class"]


def test_config_reads_ocr_settings_from_env(monkeypatch, tmp_path):
    monkeypatch.setenv("PDFFLOW_OCR_SCRIPT", str(tmp_path / "x.py"))
    monkeypatch.setenv("PDFFLOW_OCR_MIXED", "1")
    monkeypatch.setenv("PDFFLOW_OCR_ENABLED", "true")
    monkeypatch.setenv("PDFFLOW_OCR_JOBS", "3")
    monkeypatch.setenv("PDFFLOW_OCR_MIN_DPI", "200")
    monkeypatch.setenv("PDFFLOW_TESSDATA_PREFIX", str(tmp_path))
    config = Config.from_env()
    assert config.ocr_script == tmp_path / "x.py" and config.ocr_mixed is True and config.ocr_enabled is True
    assert config.ocr_jobs == 3 and config.tessdata_prefix == tmp_path and config.ocr_min_dpi == 200


def test_bookmarks_beyond_result_are_dropped_and_levels_repaired(tmp_path):
    from pdfflow.stages.ocr import _copy_bookmarks

    src = pymupdf.open()
    for _ in range(12):
        _image_page(src)
    src.set_toc([[1, "A", 1], [2, "B", 2], [3, "C", 3], [1, "Far", 10]])
    src_path = tmp_path / "src.pdf"
    src.save(src_path)
    src.close()
    dst = pymupdf.open()
    for _ in range(5):
        _image_page(dst)
    dst_path = tmp_path / "dst.pdf"
    dst.save(dst_path)
    dst.close()

    info = _copy_bookmarks(src_path, dst_path)
    assert info == {"source": 4, "transferred": 3, "dropped": 1}
    with pymupdf.open(dst_path) as doc:
        assert [t for _, t, _ in doc.get_toc()] == ["A", "B", "C"]
    assert not (tmp_path / "dst.tmp.pdf").exists()


def test_ocr_is_off_by_default_and_asks_for_decision(tmp_path):
    pdf = _scan_pdf(tmp_path / "scan.pdf", toc=False)
    job, _, out = _run(tmp_path, pdf, ocr_enabled=False, ocr_script=_script(tmp_path, FAKE_OCR))
    assert out.status == "needs_decision" and out.executed[-1] == "ocr"
    assert "PDFFLOW_OCR_ENABLED" in job.manifest["reason"]
    assert job.read_artifact("ocr")["performed"] is False
    assert not (job.dir / "ocr" / "result.pdf").exists()
    assert Config().ocr_enabled is False


def _hires_scan_pdf(path: Path, pages: int = 12) -> Path:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 1300, 1840))  # A4 при ~157 dpi
    pix.set_rect(pix.irect, (240, 240, 240))
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page().insert_image(pymupdf.Rect(0, 0, 595, 842), pixmap=pix)
    doc.save(path)
    doc.close()
    return path


def test_low_resolution_scan_stops_at_method(tmp_path):
    pdf = _scan_pdf(tmp_path / "scan.pdf", toc=False)  # картинки 100x140 px на странице A4: около 12 dpi
    job, _, out = _run(tmp_path, pdf, ocr_min_dpi=150, ocr_script=_script(tmp_path, FAKE_OCR))
    assert out.status == "needs_decision" and out.executed[-1] == "method"
    art = job.read_artifact("method")
    assert art["recommendation"] == "better_scan" and art["resolution_dpi"] < 150
    assert "PDFFLOW_OCR_MIN_DPI" in job.manifest["reason"]
    assert not (job.dir / "ocr").exists()


def test_sufficient_resolution_goes_to_ocr(tmp_path):
    pdf = _hires_scan_pdf(tmp_path / "scan.pdf")
    job, _, out = _run(tmp_path, pdf, ocr_min_dpi=150, ocr_script=_script(tmp_path, FAKE_OCR))
    assert out.status == "done", job.manifest
    assert job.read_artifact("method")["resolution_dpi"] >= 150
    assert job.read_artifact("ocr")["performed"] is True


def test_median_dpi_without_images_is_none(tmp_path):
    from pdfflow.stages.method import median_dpi

    assert median_dpi(_text_pdf(tmp_path / "t.pdf")) is None
