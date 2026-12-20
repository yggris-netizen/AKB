import csv
import hashlib
import os
import time

import pytest

from pdfflow import Config, JobStore, Stage, StageResult, run_job
from pdfflow import report as report_mod
from pdfflow.cli import main
from pdfflow.stages import DEFAULT_STAGES

import pdfflow_samples as samples


@pytest.fixture
def config(tmp_path):
    return Config(work_dir=tmp_path / "work")


@pytest.fixture
def store(config):
    return JobStore(config.work_dir)


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_add_creates_job_with_source(tmp_path, store, config):
    pdf = samples.make_text_pdf(tmp_path / "book.pdf")
    job, created = store.add(pdf, copy_mode=config.copy_source)
    assert created
    assert job.job_id.startswith("pdf_")
    assert job.source_path.exists()
    assert job.status == "queued"
    assert job.manifest["sha256"] == sha(pdf)
    assert job.manifest["name"] == "book.pdf"


def test_same_content_is_one_job(tmp_path, store):
    first = samples.make_text_pdf(tmp_path / "a.pdf")
    second = tmp_path / "copy_of_a.pdf"
    second.write_bytes(first.read_bytes())
    job1, created1 = store.add(first)
    job2, created2 = store.add(second)
    assert created1 and not created2
    assert job1.job_id == job2.job_id
    assert len(store.list()) == 1
    assert len(store.get(job1.job_id).manifest["origins"]) == 2


def test_run_executes_stages_and_writes_artifacts(tmp_path, store, config):
    job, _ = store.add(samples.make_text_pdf(tmp_path / "book.pdf"))
    outcome = run_job(job, config)
    assert outcome.status == "done"
    assert outcome.executed == ["intake", "dedup", "quality", "method", "ocr", "metadata", "structure", "selection"]
    reloaded = store.get(job.job_id)
    assert reloaded.status == "done"
    assert reloaded.stage_done("intake") and reloaded.stage_done("quality")
    assert reloaded.read_artifact("quality")["class"] == "text"
    assert reloaded.manifest["stages"]["quality"]["summary"]["verdict"] == "ok"
    assert reloaded.manifest["progress"] is None
    assert reloaded.manifest["current_stage"] is None
    assert not reloaded.lock_path.exists()


def test_rerun_is_idempotent(tmp_path, store, config):
    job, _ = store.add(samples.make_text_pdf(tmp_path / "book.pdf"))
    run_job(job, config)
    finished = store.get(job.job_id).manifest["stages"]["quality"]["finished_at"]
    time.sleep(1.1)
    outcome = run_job(store.get(job.job_id), config)
    assert outcome.executed == []
    assert outcome.skipped == ["intake", "dedup", "quality", "method", "ocr", "metadata", "structure", "selection"]
    assert store.get(job.job_id).manifest["stages"]["quality"]["finished_at"] == finished


def test_force_reruns_all(tmp_path, store, config):
    job, _ = store.add(samples.make_text_pdf(tmp_path / "book.pdf"))
    run_job(job, config)
    outcome = run_job(store.get(job.job_id), config, force=True)
    assert outcome.executed == ["intake", "dedup", "quality", "method", "ocr", "metadata", "structure", "selection"]


def test_only_pulls_in_requirements(tmp_path, store, config):
    job, _ = store.add(samples.make_text_pdf(tmp_path / "book.pdf"))
    outcome = run_job(job, config, only=["quality"])
    assert outcome.executed == ["intake", "quality"]


def test_unknown_stage_name_is_rejected(tmp_path, store, config):
    job, _ = store.add(samples.make_text_pdf(tmp_path / "book.pdf"))
    with pytest.raises(ValueError):
        run_job(job, config, only=["nope"])


def test_unreadable_file_is_rejected_and_stays_rejected(tmp_path, store, config):
    job, _ = store.add(samples.make_corrupted_pdf(tmp_path / "bad.pdf"))
    outcome = run_job(job, config)
    assert outcome.status == "rejected"
    reloaded = store.get(job.job_id)
    assert reloaded.status == "rejected"
    assert reloaded.manifest["reason"]
    again = run_job(reloaded, config)
    assert again.executed == []
    assert store.get(job.job_id).status == "rejected"


def test_failing_stage_marks_job_failed_and_recovers(tmp_path, store, config):
    state = {"fail": True}

    def flaky(ctx):
        if state["fail"]:
            raise RuntimeError("boom")
        return StageResult(summary={"ok": True}, artifact={"value": 1})

    stages = DEFAULT_STAGES + (Stage("extra", flaky, requires=("quality",)),)
    job, _ = store.add(samples.make_text_pdf(tmp_path / "book.pdf"))

    outcome = run_job(job, config, stages=stages)
    assert outcome.status == "failed"
    assert "boom" in outcome.error
    reloaded = store.get(job.job_id)
    assert reloaded.status == "failed"
    assert reloaded.manifest["stages"]["extra"]["status"] == "failed"
    assert reloaded.stage_done("quality")  # завершённые этапы сохранились
    assert "boom" in reloaded.log_path.read_text(encoding="utf-8")

    state["fail"] = False
    outcome = run_job(reloaded, config, stages=stages)
    assert outcome.status == "done"
    assert outcome.executed == ["extra"]
    assert outcome.skipped == ["intake", "dedup", "quality", "method", "ocr", "metadata", "structure", "selection"]


def test_rerunning_stage_invalidates_downstream(tmp_path, store, config):
    calls = {"downstream": 0}

    def downstream(ctx):
        calls["downstream"] += 1
        return StageResult(summary={}, artifact={})

    stages = DEFAULT_STAGES + (Stage("after", downstream, requires=("quality",)),)
    job, _ = store.add(samples.make_text_pdf(tmp_path / "book.pdf"))
    run_job(job, config, stages=stages)
    assert calls["downstream"] == 1

    # без изменений: ничего не выполняется
    outcome = run_job(store.get(job.job_id), config, stages=stages)
    assert outcome.executed == [] and calls["downstream"] == 1

    # этап quality потерял результат -> выполняется он и следующий за ним «after»
    reloaded = store.get(job.job_id)
    reloaded.reset_stage("quality")
    reloaded.save()
    outcome = run_job(reloaded, config, stages=stages)
    assert outcome.executed == ["quality", "method", "ocr", "metadata", "structure", "selection", "after"]
    assert outcome.skipped == ["intake", "dedup"]
    assert calls["downstream"] == 2


def test_fresh_lock_blocks_and_stale_lock_is_taken_over(tmp_path, store, config):
    job, _ = store.add(samples.make_text_pdf(tmp_path / "book.pdf"))
    job.lock_path.write_text("other process", encoding="utf-8")

    outcome = run_job(job, config)
    assert outcome.busy
    assert outcome.executed == []
    assert job.lock_path.exists()  # чужую блокировку не снимаем

    old = time.time() - (config.lock_ttl_minutes + 5) * 60
    os.utime(job.lock_path, (old, old))
    outcome = run_job(store.get(job.job_id), config)
    assert not outcome.busy
    assert outcome.status == "done"
    assert not job.lock_path.exists()


def test_source_file_is_never_modified(tmp_path, store, config):
    pdf = samples.make_text_pdf(tmp_path / "book.pdf")
    before = sha(pdf)
    job, _ = store.add(pdf)
    run_job(job, config)
    assert sha(pdf) == before
    assert sha(job.source_path) == before


def test_tampered_source_fails_intake(tmp_path, store, config):
    job, _ = store.add(samples.make_text_pdf(tmp_path / "book.pdf"), copy_mode="copy")
    job.source_path.write_bytes(job.source_path.read_bytes() + b"x")
    outcome = run_job(job, config)
    assert outcome.status == "failed"
    assert "размер" in outcome.error or "контрольная" in outcome.error


def test_label_shows_folder_for_generic_file_names(tmp_path, store):
    first = tmp_path / "book_one"
    second = tmp_path / "book_two"
    first.mkdir()
    second.mkdir()
    job1, _ = store.add(samples.make_text_pdf(first / "source.pdf", pages=12))
    job2, _ = store.add(samples.make_text_pdf(second / "source.pdf", pages=13))
    assert job1.label == "book_one/source.pdf"
    assert job2.label == "book_two/source.pdf"
    assert job1.origin_dir == "book_one"
    assert store.get(job1.job_id).label == "book_one/source.pdf"


def test_csv_report_has_origin_columns(tmp_path, store, config):
    folder = tmp_path / "Some Book_abc123"
    folder.mkdir()
    job, _ = store.add(samples.make_text_pdf(folder / "source.pdf"))
    run_job(job, config)
    out = tmp_path / "r.csv"
    report_mod.write_csv(store.list(), out)
    with open(out, encoding="utf-8-sig", newline="") as handle:
        row = next(csv.DictReader(handle, delimiter=";"))
    assert row["origin_dir"] == "Some Book_abc123"
    assert row["label"] == "Some Book_abc123/source.pdf"
    assert row["origin_path"].endswith("source.pdf")


def test_csv_report(tmp_path, store, config):
    for name, maker in [("text.pdf", samples.make_text_pdf), ("scan.pdf", samples.make_scan_pdf)]:
        job, _ = store.add(maker(tmp_path / name))
        run_job(job, config)
    out = tmp_path / "report.csv"
    assert report_mod.write_csv(store.list(), out) == 2
    with open(out, encoding="utf-8-sig", newline="") as handle:
        rows = list(csv.DictReader(handle, delimiter=";"))
    by_file = {row["file"]: row for row in rows}
    assert by_file["text.pdf"]["class"] == "text"
    assert by_file["scan.pdf"]["class"] == "scan"
    assert by_file["scan.pdf"]["verdict"] == "poor"
    assert by_file["scan.pdf"]["image_only_pages"].startswith("1,2,3")


def test_cli_run_status_report_probe(tmp_path, capsys, monkeypatch):
    folder = tmp_path / "inbox"
    folder.mkdir()
    samples.make_text_pdf(folder / "a.pdf")
    samples.make_scan_pdf(folder / "b.pdf")
    work = str(tmp_path / "work")
    script = tmp_path / "fake_ocr.py"
    script.write_text(FAKE_OCR_SCRIPT, encoding="utf-8")
    monkeypatch.setenv("PDFFLOW_OCR_ENABLED", "1")
    monkeypatch.setenv("PDFFLOW_OCR_MIN_DPI", "0")
    monkeypatch.setenv("PDFFLOW_OCR_SCRIPT", str(script))

    assert main(["run", str(folder), "--work-dir", work]) == 0
    out = capsys.readouterr().out
    assert "a.pdf" in out and "b.pdf" in out
    assert "done: 2" in out

    assert main(["run", str(folder), "--work-dir", work]) == 0
    assert "без изменений" in capsys.readouterr().out

    assert main(["status", "--work-dir", work]) == 0
    assert "done" in capsys.readouterr().out

    report = tmp_path / "r.csv"
    assert main(["report", "--work-dir", work, "--out", str(report)]) == 0
    assert report.exists()
    capsys.readouterr()

    assert main(["probe", str(folder / "a.pdf"), "--work-dir", work]) == 0
    assert "Класс: text" in capsys.readouterr().out

    assert main(["probe", str(folder / "a.pdf"), "--pages", "2-5", "--work-dir", work]) == 0
    assert "Анализируются страницы 2-5" in capsys.readouterr().out


def test_cli_run_without_pdfs(tmp_path, capsys):
    empty = tmp_path / "empty"
    empty.mkdir()
    assert main(["run", str(empty), "--work-dir", str(tmp_path / "w")]) == 1

FAKE_OCR_SCRIPT = (
    "import sys\n"
    "try:\n    import pymupdf\nexcept ImportError:\n    import fitz as pymupdf\n"
    "src = pymupdf.open(sys.argv[1])\nout = pymupdf.open()\n"
    "for page in src:\n"
    "    new = out.new_page(width=page.rect.width, height=page.rect.height)\n"
    "    new.insert_textbox(pymupdf.Rect(20, 20, new.rect.width - 20, new.rect.height - 20), 'Models are trained by minimizing an error function. ' * 12, fontsize=8)\n"
    "out.save(sys.argv[2])\n"
)
