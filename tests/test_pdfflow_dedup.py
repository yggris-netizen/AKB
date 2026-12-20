"""Тесты этапов dedup и selection. PDF создаются на лету, реальные книги не нужны."""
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
from pdfflow.jobs import JobStore, file_sha256
from pdfflow.known_books import SCHEMA, load_known_books, normalize_tokens, title_similarity
from pdfflow.pipeline import run_job

TEXT = ("Models are trained by minimizing an error function over many examples. "
        "Each pass adjusts the parameters a little. ") * 6


def _pdf(path: Path, title: str | None = None, pages: int = 12) -> Path:
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_textbox(pymupdf.Rect(40, 40, 555, 800), f"{path.stem} page {i}. " + TEXT, fontsize=10)
    if title:
        doc.set_metadata({"title": title})
    doc.save(path)
    doc.close()
    return path


def _snapshot(tmp_path: Path, books: list[dict], schema: int = SCHEMA) -> Path:
    path = tmp_path / "known_books.json"
    path.write_text(json.dumps({"schema": schema, "books": books}), encoding="utf-8")
    return path


def _run(tmp_path: Path, pdf: Path, snapshot: Path | None = None):
    config = Config(work_dir=tmp_path / "work", known_books_file=snapshot)
    job, _ = JobStore(config.work_dir).add(pdf, copy_mode="copy")
    return job, run_job(job, config)


def _book(**kw) -> dict:
    base = {"book_id": "ml-book", "sha256": "", "title": "Machine Learning with Python", "authors": "A. B.",
            "pages": 12, "flags": []}
    base.update(kw)
    return base


def test_without_snapshot_dedup_is_skipped(tmp_path):
    job, out = _run(tmp_path, _pdf(tmp_path / "plain.pdf"))
    assert out.status == "done"
    assert job.read_artifact("dedup")["checked"] is False
    assert job.read_artifact("selection")["decision"] == "accept"


def test_exact_sha_rejected_before_quality(tmp_path):
    pdf = _pdf(tmp_path / "known.pdf")
    snap = _snapshot(tmp_path, [_book(sha256=file_sha256(pdf).upper(), title="Other")])
    job, out = _run(tmp_path, pdf, snap)
    assert out.status == "rejected"
    assert "ml-book" in job.manifest["reason"]
    assert "quality" not in out.executed and "selection" not in out.executed


def test_similar_title_keep_existing(tmp_path):
    pdf = _pdf(tmp_path / "new.pdf", title="Machine Learning with Python")
    job, out = _run(tmp_path, pdf, _snapshot(tmp_path, [_book()]))
    assert out.status == "needs_decision"
    sel = job.read_artifact("selection")
    assert sel["decision"] == "review_duplicate" and sel["recommendation"] == "keep_existing"
    assert "ml-book" in job.manifest["reason"]
    assert job.read_artifact("dedup")["new"]["title_source"] == "pdf_meta"


def test_similar_title_replace_when_existing_defective(tmp_path):
    pdf = _pdf(tmp_path / "new.pdf", title="Machine Learning with Python")
    snap = _snapshot(tmp_path, [_book(flags=["text_defects"])])
    job, out = _run(tmp_path, pdf, snap)
    assert out.status == "needs_decision"
    assert job.read_artifact("selection")["recommendation"] == "replace"


def test_title_from_file_name(tmp_path):
    pdf = _pdf(tmp_path / "Machine_Learning_with_Python.pdf")
    job, out = _run(tmp_path, pdf, _snapshot(tmp_path, [_book()]))
    assert out.status == "needs_decision"
    assert job.read_artifact("dedup")["new"]["title_source"] == "file_name"


def test_different_title_accepted(tmp_path):
    pdf = _pdf(tmp_path / "new.pdf", title="Cooking for Beginners")
    job, out = _run(tmp_path, pdf, _snapshot(tmp_path, [_book()]))
    assert out.status == "done"
    assert job.read_artifact("selection")["decision"] == "accept"


def test_page_count_far_apart_accepted(tmp_path):
    pdf = _pdf(tmp_path / "new.pdf", title="Machine Learning with Python", pages=12)
    job, out = _run(tmp_path, pdf, _snapshot(tmp_path, [_book(pages=400)]))
    assert out.status == "done"


def test_unknown_page_count_does_not_block_match(tmp_path):
    pdf = _pdf(tmp_path / "new.pdf", title="Machine Learning with Python")
    job, out = _run(tmp_path, pdf, _snapshot(tmp_path, [_book(pages=None)]))
    assert out.status == "needs_decision"


def test_bad_schema_fails_job(tmp_path):
    pdf = _pdf(tmp_path / "new.pdf")
    job, out = _run(tmp_path, pdf, _snapshot(tmp_path, [], schema=99))
    assert out.status == "failed" and "схема" in out.error


def test_needs_decision_job_does_not_continue_without_force(tmp_path):
    pdf = _pdf(tmp_path / "new.pdf", title="Machine Learning with Python")
    snap = _snapshot(tmp_path, [_book()])
    job, out = _run(tmp_path, pdf, snap)
    config = Config(work_dir=tmp_path / "work", known_books_file=snap)
    again = run_job(job, config)
    assert again.status == "needs_decision" and again.executed == []


def test_tokens_and_similarity():
    a = normalize_tokens("Машинное обучение: Ёлка, 3-е издание")
    assert "елка" in a and "издание" not in a
    assert title_similarity(normalize_tokens("Deep Learning"), normalize_tokens("deep learning")) == 1.0
    assert title_similarity(normalize_tokens("Python"), normalize_tokens("Python")) == 0.0  # одно слово


def test_load_known_books_fields(tmp_path):
    snap = _snapshot(tmp_path, [_book(sha256="ABC", pages=0, flags=None)])
    (book,) = load_known_books(snap)
    assert book.sha256 == "abc" and book.pages is None and book.flags == ()


def test_config_env_known_books_file(monkeypatch, tmp_path):
    monkeypatch.setenv("PDFFLOW_KNOWN_BOOKS_FILE", str(tmp_path / "k.json"))
    monkeypatch.setenv("PDFFLOW_TITLE_MATCH_RATIO", "0.9")
    cfg = Config.from_env()
    assert cfg.known_books_file == tmp_path / "k.json" and cfg.title_match_ratio == 0.9
    assert Config().known_books_file is None
