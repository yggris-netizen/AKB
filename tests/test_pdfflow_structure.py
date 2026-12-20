"""Тесты этапа structure (оглавление и разметка страниц). PDF создаются на лету."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

try:
    import pymupdf
except ImportError:
    import fitz as pymupdf

from pdfflow.config import Config
from pdfflow.jobs import JobStore
from pdfflow.pipeline import run_job
from pdfflow.structure_extract import (
    OVERRIDE_NAME,
    _parse_toc_lines,
    _repair_levels,
    compare_toc,
    effective_structure,
    extract_structure,
)

BODY = ("Models are trained by minimizing an error function over many examples. "
        "Each pass adjusts the parameters a little. ") * 6
CHAPTERS = [("Chapter 1 Basics", 1), ("Chapter 2 Models", 5), ("Chapter 3 Training", 9), ("Appendix A Tools", 12)]
OFFSET = 4  # страница PDF = напечатанный номер + 4


def _book(path: Path, bookmarks="good", toc_text=True, headers=True, tail=True) -> Path:
    """Обложка, титул, выходные данные, оглавление, 12 страниц текста (напечатанные номера 1-12),
    затем список литературы и указатель."""
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 200), "Machine Learning Basics", fontsize=28)
    page = doc.new_page()
    page.insert_text((72, 200), "Machine Learning Basics", fontsize=24)
    page.insert_text((72, 260), "Anna Petrova", fontsize=14)
    page = doc.new_page()
    page.insert_text((72, 100), "Copyright (c) 2020 Acme Press. All rights reserved.", fontsize=10)
    page.insert_text((72, 120), "ISBN 978-3-16-148410-0", fontsize=10)
    page = doc.new_page()
    if toc_text:
        page.insert_text((72, 80), "Contents", fontsize=20)
        y = 130
        for title, number in CHAPTERS:
            page.insert_text((72, y), f"{title} {'.' * 20} {number}", fontsize=11)
            y += 22
    else:
        page.insert_textbox(pymupdf.Rect(40, 60, 555, 760), BODY, fontsize=10)
    starts = {number: title for title, number in CHAPTERS}
    for printed in range(1, 13):
        page = doc.new_page()
        if headers:
            page.insert_text((72, 30), "Machine Learning Basics", fontsize=9)
        page.insert_text((300, 815), str(printed), fontsize=9)
        top = 130 if printed in starts else 60
        if printed in starts:
            page.insert_text((72, 100), starts[printed], fontsize=18)
        page.insert_textbox(pymupdf.Rect(40, top, 555, 760), BODY, fontsize=10)
    if tail:
        for heading in ("References", "Index"):
            page = doc.new_page()
            page.insert_text((72, 100), heading, fontsize=20)
            page.insert_textbox(pymupdf.Rect(40, 130, 555, 760), BODY, fontsize=10)
    if bookmarks == "good":
        doc.set_toc([[1, title, number + OFFSET] for title, number in CHAPTERS])
    elif bookmarks == "shifted":
        doc.set_toc([[1, f"Other {title}", number + OFFSET + 3] for title, number in CHAPTERS])
    elif bookmarks == "unrelated":
        doc.set_toc([[1, f"Zeta{i} Quartz{i} Pilot{i}", number + OFFSET] for i, (_, number) in enumerate(CHAPTERS)])
    doc.save(path)
    doc.close()
    return path


def _kinds(result):
    return {p["page"]: p["kind"] for p in result["pages"]}


def test_bookmarks_are_chosen_and_agree_with_text_toc(tmp_path):
    result = extract_structure(_book(tmp_path / "b.pdf"))
    toc = result["toc"]
    assert toc["source"] == "bookmarks" and [e["page"] for e in toc["entries"]] == [5, 9, 13, 16]
    assert [e["page"] for e in toc["text"]] == [5, 9, 13, 16] and toc["agree"] is True
    assert result["review_reasons"] == [] and result["needs_review"] is False


def test_text_toc_with_offset_from_printed_numbers(tmp_path):
    result = extract_structure(_book(tmp_path / "b.pdf", bookmarks=None))
    toc = result["toc"]
    assert toc["source"] == "text" and [e["page"] for e in toc["entries"]] == [5, 9, 13, 16]
    assert [e["title"] for e in toc["entries"]][0] == "Chapter 1 Basics"
    assert result["page_offset"]["value"] == OFFSET and result["page_offset"]["source"] == "printed_numbers"
    printed = {p["page"]: p["printed"] for p in result["pages"]}
    assert printed[5] == 1 and printed[16] == 12 and printed[1] is None


def test_mismatch_between_bookmarks_and_text_toc_is_reported(tmp_path):
    result = extract_structure(_book(tmp_path / "b.pdf", bookmarks="unrelated"))
    assert result["toc"]["source"] == "bookmarks" and result["toc"]["agree"] is False
    assert "toc:mismatch" in result["review_reasons"] and result["needs_review"] is True


def test_constant_shift_is_absorbed_by_offset_calibration(tmp_path):
    result = extract_structure(_book(tmp_path / "b.pdf", bookmarks="shifted"))
    assert result["toc"]["agree"] is True
    assert result["page_offset"]["source"] == "toc_match" and result["page_offset"]["value"] == OFFSET + 3


def test_page_kinds_and_running_headers(tmp_path):
    result = extract_structure(_book(tmp_path / "b.pdf"))
    kinds = _kinds(result)
    assert kinds[1] == "cover" and kinds[2] == "title" and kinds[3] == "copyright" and kinds[4] == "toc"
    assert kinds[5] == "body" and kinds[16] == "body"
    assert kinds[17] == "bibliography" and kinds[18] == "index"
    assert any(h["text"] == "Machine Learning Basics" and h["zone"] == "top" for h in result["running_headers"])


def test_no_toc_goes_to_review(tmp_path):
    result = extract_structure(_book(tmp_path / "b.pdf", bookmarks=None, toc_text=False))
    assert result["toc"]["entries"] == [] and "toc:none" in result["review_reasons"]


def test_image_only_pdf_reports_no_text(tmp_path):
    doc = pymupdf.open()
    for _ in range(6):
        doc.new_page()
    path = tmp_path / "scan.pdf"
    doc.save(path)
    doc.close()
    result = extract_structure(path)
    assert "text:none" in result["review_reasons"] and result["needs_review"] is True
    assert {p["kind"] for p in result["pages"]} == {"blank"}


def test_unreadable_file_does_not_raise(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    result = extract_structure(bad)
    assert result["review_reasons"] == ["file:unreadable"] and result["needs_review"] is True


def test_parse_toc_lines_levels_and_wrapped_titles():
    lines = ["1. Intro . . . . . . . 3", "1.1. Scope ........ 4", "1.1.1 Details 5",
             "Very long chapter title that wraps", "onto the next line .......... 9", "Preface", "Total 7 pages"]
    entries = _parse_toc_lines(lines)
    assert [(e["level"], e["title"], e["printed"]) for e in entries[:3]] == [
        (1, "1. Intro", 3), (2, "1.1. Scope", 4), (3, "1.1.1 Details", 5)]
    assert entries[3]["title"].startswith("Very long chapter title that wraps onto")
    assert entries[3]["printed"] == 9


def test_repair_levels_never_jumps_more_than_one():
    entries = _repair_levels([{"level": 3, "title": "a", "page": 1}, {"level": 1, "title": "b", "page": 2},
                              {"level": 4, "title": "c", "page": 3}])
    assert [e["level"] for e in entries] == [1, 1, 2]


def test_compare_toc():
    a = [{"title": "Chapter 1 Basics", "page": 5}, {"title": "Chapter 2 Models", "page": 9}, {"title": "Zzz", "page": 20}]
    b = [{"title": "Basics Chapter 1", "page": 5}, {"title": "Chapter 2 Models", "page": 12}]
    assert compare_toc(a, b) == {"total": 3, "matched": 2, "pages_ok": 1}


# --- этап в конвейере и решения владельца ---------------------------------------------------

def _job(tmp_path: Path, pdf: Path):
    config = Config(work_dir=tmp_path / "work")
    job, _ = JobStore(config.work_dir).add(pdf, copy_mode="copy")
    return job, config, run_job(job, config)


def test_stage_runs_after_metadata_and_never_stops(tmp_path):
    job, _, out = _job(tmp_path, _book(tmp_path / "b.pdf"))
    assert out.status == "done" and out.executed.index("structure") == out.executed.index("metadata") + 1
    art = job.read_artifact("structure")
    assert art["file"] == "source/source.pdf" and art["toc"]["source"] == "bookmarks"


def test_override_wins_and_unknown_keys_are_reported(tmp_path):
    job, config, _ = _job(tmp_path, _book(tmp_path / "b.pdf", bookmarks=None))
    override = {"toc": [{"level": 1, "title": "Моя глава", "page": 7}], "page_offset": 5,
                "kinds": {"4": "body", "99": "index", "5": "bogus"}, "bogus": 1}
    (job.dir / OVERRIDE_NAME).write_text(json.dumps(override, ensure_ascii=False), encoding="utf-8")
    reloaded = JobStore(config.work_dir).get(job.job_id)
    effective = effective_structure(reloaded)
    assert effective["toc"]["entries"] == [{"level": 1, "title": "Моя глава", "page": 7}]
    assert effective["toc"]["source"] == "override"
    assert effective["page_offset"] == {"value": 5, "source": "override", "votes": 0}
    kinds = {p["page"]: p["kind"] for p in effective["pages"]}
    assert kinds[4] == "body" and kinds[5] == "body"  # неверный тип игнорируется
    reloaded.reset_stage("structure")
    reloaded.save()
    run_job(reloaded, config)
    art = JobStore(config.work_dir).get(job.job_id).read_artifact("structure")
    assert art["override_keys"] == ["kinds", "page_offset", "toc"] and art["override_ignored"] == ["bogus"]


def test_broken_override_fails_stage_with_reason(tmp_path):
    job, config, _ = _job(tmp_path, _book(tmp_path / "b.pdf"))
    (job.dir / OVERRIDE_NAME).write_text("{not json", encoding="utf-8")
    reloaded = JobStore(config.work_dir).get(job.job_id)
    reloaded.reset_stage("structure")
    reloaded.save()
    out = run_job(reloaded, config)
    assert out.status == "failed" and OVERRIDE_NAME in out.error


def test_text_toc_problem_detects_index_and_junk():
    from pdfflow.structure_extract import _text_toc_problem

    index = [{"level": 1, "title": f"термин{i},", "printed": 100 + i} for i in range(6)]
    assert _text_toc_problem(index, [50], 60) == "index"
    same = [{"level": 1, "title": f"Глава {i}", "printed": 45} for i in range(6)]
    assert _text_toc_problem(same, [3], 100) == "same_page"
    repeated = [{"level": 1, "title": "Iteration", "printed": 10 * i} for i in range(1, 7)]
    assert _text_toc_problem(repeated, [3], 100) == "repeated"
    good = [{"level": 1, "title": f"Глава {i}. Тема {i}", "printed": 10 * i} for i in range(1, 7)]
    assert _text_toc_problem(good, [3], 100) is None


def test_junk_bookmarks():
    from pdfflow.structure_extract import _junk_bookmarks

    junk = [{"level": 1, "title": f"vvedenie_v_tehnologiu_{i}", "page": i} for i in range(1, 6)]
    assert _junk_bookmarks(junk)
    assert not _junk_bookmarks([{"level": 1, "title": f"Глава {i}", "page": i} for i in range(1, 6)])


def test_calibrate_offset_from_bookmarks():
    from pdfflow.structure_extract import _calibrate_offset

    text = [{"level": 1, "title": t, "printed": n} for t, n in
            (("Введение в анализ данных", 8), ("Основы статистики", 20), ("Регрессия и модели", 41), ("Итоги книги", 60))]
    bookmarks = [{"level": 1, "title": t, "page": n + 13} for t, n in
                 (("Введение в анализ данных", 8), ("Основы статистики", 20), ("Регрессия и модели", 41), ("Итоги книги", 60))]
    assert _calibrate_offset(text, bookmarks)["value"] == 13
    assert _calibrate_offset(text[:2], bookmarks) is None


def test_compare_toc_prefers_closest_page():
    first = [{"level": 1, "title": "Контрольные вопросы", "page": 150}]
    second = [{"level": 1, "title": "Контрольные вопросы", "page": 17},
              {"level": 1, "title": "Контрольные вопросы", "page": 150}]
    assert compare_toc(first, second) == {"total": 1, "matched": 1, "pages_ok": 1}
