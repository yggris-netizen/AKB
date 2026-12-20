"""Шаг 6: упаковка книги (`ready/package.json`, `ready/book.pdf`)."""
import json
from types import SimpleNamespace

import pymupdf
import pytest

from pdfflow import package_build as pb
from pdfflow.jobs import Job, file_sha256
from pdfflow.pipeline import run_job
from pdfflow.stage import Stage, StageContext, StageResult
from pdfflow.stages import DEFAULT_STAGES, STAGE_NAMES, package, selection


def _field(value, source="rule", confidence="high"):
    return {"value": value, "source": source, "confidence": confidence}


def make_job(tmp_path, *, verdict="ok", candidates=None, decision=None, authors=True, title_conf="high",
             language="ru", ocr=None, structure_reasons=("toc:none",)):
    directory = tmp_path / "job1"
    (directory / "source").mkdir(parents=True)
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "hello")
    doc.save(str(directory / "source" / "source.pdf"))
    doc.close()
    src = directory / "source" / "source.pdf"
    manifest = {"job_id": "job1", "status": "done", "sha256": file_sha256(src), "size": src.stat().st_size,
                "name": "a.pdf", "origins": []}
    job = Job(directory, manifest)
    job.write_artifact("dedup", {"candidates": candidates or [], "exact": []})
    job.write_artifact("quality", {"class": "text", "verdict": verdict, "score": 85, "flags": [], "pages": 1})
    job.write_artifact("method", {"decision": "as_is"})
    if ocr is not None:
        job.write_artifact("ocr", ocr)
    fields = {
        "title": _field("Книга", confidence=title_conf), "language": _field(language),
        "authors": _field(["А. Автор"] if authors else None, "meta", "low"), "year": _field(2020),
    }
    job.write_artifact("metadata", {"fields": fields, "review_reasons": ["authors:unverified"]})
    job.write_artifact("structure", {"toc": {"source": None, "entries": []}, "page_offset": {"value": None},
                                     "pages": [], "pages_total": 1, "review_reasons": list(structure_reasons)})
    if decision is None:
        decision = "review_duplicate" if candidates else "accept"
    job.write_artifact("selection", {"decision": decision, "candidates": candidates or []})
    return job


def write(job, name, data):
    (job.dir / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def codes(manifest):
    return [b["code"] for b in manifest["blockers"]]


def test_blocked_without_owner_authors(tmp_path):
    job = make_job(tmp_path, authors=False)
    manifest = pb.pack(job)
    assert manifest["status"] == "blocked"
    assert codes(manifest) == ["authors_missing"]
    assert not (job.dir / "ready" / "book.pdf").exists()
    assert (job.dir / "ready" / "package.json").exists()


def test_authors_only_from_override_count(tmp_path):
    job = make_job(tmp_path)  # авторы найдены правилом, но не подтверждены владельцем
    assert "authors_missing" in codes(pb.pack(job))


def test_ready_with_override_authors_copies_book(tmp_path):
    job = make_job(tmp_path)
    write(job, "metadata_override.json", {"authors": ["Иван Иванов"]})
    manifest = pb.pack(job)
    assert manifest["status"] == "ready" and manifest["blockers"] == []
    book = job.dir / "ready" / "book.pdf"
    assert book.exists()
    assert manifest["book"]["sha256"] == file_sha256(book) == job.manifest["sha256"]
    assert manifest["metadata"]["authors"]["value"] == ["Иван Иванов"]
    assert "structure:toc:none" in manifest["warnings"]  # оглавление не блокирует
    assert manifest["method"] == "as_is" and manifest["pages"] == 1


def test_title_needs_high_or_override(tmp_path):
    job = make_job(tmp_path, title_conf="medium")
    write(job, "metadata_override.json", {"authors": ["А"]})
    assert codes(pb.pack(job)) == ["title_unconfirmed"]
    write(job, "metadata_override.json", {"authors": ["А"], "title": "Название"})
    assert pb.pack(job)["status"] == "ready"


def test_language_required(tmp_path):
    job = make_job(tmp_path, language=None)
    write(job, "metadata_override.json", {"authors": ["А"]})
    assert codes(pb.pack(job)) == ["language_missing"]


def test_poor_blocks_unless_accepted(tmp_path):
    job = make_job(tmp_path, verdict="poor")
    write(job, "metadata_override.json", {"authors": ["А"]})
    assert codes(pb.pack(job)) == ["quality_poor"]
    write(job, "package_override.json", {"accept_poor": True})
    manifest = pb.pack(job)
    assert manifest["status"] == "ready"
    assert any(w.startswith("quality:poor") for w in manifest["warnings"])


def test_duplicate_needs_owner_decision(tmp_path):
    cand = [{"book_id": "b1", "title_similarity": 0.9, "flags": []}]
    job = make_job(tmp_path, candidates=cand)
    write(job, "metadata_override.json", {"authors": ["А"]})
    assert codes(pb.pack(job)) == ["selection_needs_decision"]
    write(job, "package_override.json", {"selection": "replace"})
    manifest = pb.pack(job)
    assert manifest["status"] == "ready" and manifest["selection"]["candidates"] == ["b1"]
    write(job, "package_override.json", {"selection": "keep_existing"})
    assert codes(pb.pack(job)) == ["owner_keep_existing"]


def test_unreadable_blocks(tmp_path):
    job = make_job(tmp_path, structure_reasons=("file:unreadable",))
    write(job, "metadata_override.json", {"authors": ["А"]})
    assert "file_unreadable" in codes(pb.pack(job))


def test_ocr_result_is_packed_with_quality_after(tmp_path):
    job = make_job(tmp_path, verdict="poor", ocr={"performed": True, "after": {"class": "text", "verdict": "ok",
                                                                                "score": 85, "flags": []}})
    (job.dir / "ocr").mkdir()
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "ocr text")
    doc.save(str(job.dir / "ocr" / "result.pdf"))
    doc.close()
    write(job, "metadata_override.json", {"authors": ["А"]})
    manifest = pb.pack(job)
    assert manifest["status"] == "ready"
    assert manifest["origin_file"] == "ocr/result.pdf" and manifest["quality"]["stage"] == "after_ocr"
    assert manifest["book"]["sha256"] == file_sha256(job.dir / "ocr" / "result.pdf")


def test_missing_ocr_result_blocks(tmp_path):
    job = make_job(tmp_path, ocr={"performed": True})
    write(job, "metadata_override.json", {"authors": ["А"]})
    assert "book_missing" in codes(pb.pack(job))


def test_repack_is_idempotent_and_stale_copy_is_kept(tmp_path):
    job = make_job(tmp_path)
    write(job, "metadata_override.json", {"authors": ["А"]})
    pb.pack(job)
    book = job.dir / "ready" / "book.pdf"
    stamp = book.stat().st_mtime_ns
    pb.pack(job)
    assert book.stat().st_mtime_ns == stamp  # повторно не копируется
    write(job, "package_override.json", {"selection": "keep_existing"})
    assert pb.pack(job)["status"] == "blocked"
    assert not book.exists() and (job.dir / "ready" / "book.stale.pdf").exists()  # не удаляется


@pytest.mark.parametrize("data", [{"selection": "maybe"}, {"accept_poor": "yes"}, ["x"]])
def test_override_validation(tmp_path, data):
    (tmp_path / pb.OVERRIDE_NAME).write_text(json.dumps(data), encoding="utf-8")
    with pytest.raises(ValueError):
        pb.read_override(tmp_path)


def test_override_invalid_json_and_unknown_keys(tmp_path):
    (tmp_path / pb.OVERRIDE_NAME).write_text("{oops", encoding="utf-8")
    with pytest.raises(ValueError):
        pb.read_override(tmp_path)
    (tmp_path / pb.OVERRIDE_NAME).write_text('{"other": 1}', encoding="utf-8")
    assert pb.read_override(tmp_path) == {"other": 1}


def test_stage_returns_summary_and_does_not_stop(tmp_path):
    job = make_job(tmp_path)
    result = package.run(StageContext(job=job, config=None, stage="package"))
    assert result.stop_status is None
    assert result.summary["status"] == "blocked" and result.summary["blockers"] == ["authors_missing"]
    assert result.artifact["job_id"] == "job1"


def test_registry_has_package_last_and_always():
    assert STAGE_NAMES[-1] == "package"
    stage = DEFAULT_STAGES[-1]
    assert stage.always and set(stage.requires) == {"metadata", "structure", "selection"}
    assert not any(s.always for s in DEFAULT_STAGES[:-1])


def test_selection_honors_owner_decision(tmp_path):
    cand = [{"book_id": "b1", "title_similarity": 0.9, "flags": ["text_defects"]}]
    job = make_job(tmp_path, candidates=cand)
    ctx = StageContext(job=job, config=None, stage="selection")
    assert selection.run(ctx).stop_status == "needs_decision"
    write(job, "package_override.json", {"selection": "replace"})
    result = selection.run(ctx)
    assert result.stop_status is None
    assert result.artifact["decision"] == "owner_replace" and result.artifact["candidates"] == cand


def test_always_stage_reruns_but_is_not_counted(tmp_path):
    calls = {"a": 0, "p": 0, "b": 0}

    def make(name):
        def run(ctx):
            calls[name] += 1
            return StageResult(summary={}, artifact={"x": 1})
        return run

    # b стоит после always-этапа p: p не должен делать b устаревшим
    stages = [Stage("a", make("a")), Stage("p", make("p"), requires=("a",), always=True),
              Stage("b", make("b"), requires=("a",))]
    directory = tmp_path / "j"
    directory.mkdir()
    job = Job(directory, {"job_id": "j", "status": "queued", "name": "a.pdf"})
    config = SimpleNamespace(lock_ttl_minutes=30)
    first = run_job(job, config, stages=stages)
    assert first.executed == ["a", "b"] and first.refreshed == ["p"]
    second = run_job(job, config, stages=stages)
    assert second.executed == [] and second.refreshed == ["p"] and second.status == "done"
    assert calls == {"a": 1, "p": 2, "b": 1}
    forced = run_job(job, config, stages=stages, force=True)
    assert forced.executed == ["a", "b"] and forced.refreshed == ["p"]
