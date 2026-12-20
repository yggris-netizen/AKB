import json

import pymupdf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from akb import api_intake, api_v1, cli, db as dbm, ingest, load_book
from akb.models import BookMeta


class Reader:
    def book_id_by_sha(self, sha):
        return None


def make_pdf(path, text=True):
    doc = pymupdf.open()
    for _ in range(4):
        page = doc.new_page()
        if text:
            page.insert_textbox(pymupdf.Rect(30, 30, 560, 810),
                                "Gradient descent is used to train models. " * 30, fontsize=9)
    doc.save(path)
    doc.close()


@pytest.fixture
def env(tmp_path, monkeypatch):
    lib, data = tmp_path / "library", tmp_path / "data"
    data.mkdir()
    monkeypatch.setattr(dbm, "DB_PATH", data / "kb.sqlite3")
    monkeypatch.setattr(cli, "DB_PATH", data / "kb.sqlite3")
    monkeypatch.setattr(cli, "DATA_DIR", data)
    monkeypatch.setattr(cli, "CHROMA_DIR", data / "chroma")
    monkeypatch.setattr(load_book, "CHROMA_DIR", data / "chroma")
    monkeypatch.setattr(load_book, "LIBRARY_DIR", lib)
    monkeypatch.setattr(ingest, "LIBRARY_DIR", lib)
    monkeypatch.setattr(ingest, "BASE_DIR", tmp_path)
    monkeypatch.setattr(ingest, "LOCK_PATH", data / ".ingest.lock")

    def extract(pdf, book_id):
        folder = lib / book_id
        (folder / "book.md").write_text("Gradient descent. " * 200, encoding="utf-8")
        (folder / "book.json").write_text("{}", encoding="utf-8")
        return {"markdown": "Gradient descent. " * 200, "markdown_path": str(folder / "book.md"),
                "json_path": str(folder / "book.json")}

    monkeypatch.setattr(ingest, "extract_pdf", extract)
    monkeypatch.setattr(ingest, "enrich_book", lambda book_id, md: BookMeta(
        title="от модели", authors=["не тот"], topics=["ml"], confidence=0.2, needs_review=True))
    monkeypatch.setattr(ingest, "index_book", lambda book_id, chunks: None)
    monkeypatch.setattr(ingest, "_chroma_count", lambda book_id: 0)

    work = tmp_path / "work"
    pdf = tmp_path / "book.pdf"
    make_pdf(pdf)
    state = {"status": "ready"}

    def manifest(job):
        return {"status": state["status"], "pages": 4, "selection": {"owner_decision": None},
                "metadata": {"title": {"value": "Моя книга"}, "authors": {"value": "Иванов"},
                             "language": {"value": "ru"}, "year": {"value": "2020"}}}, pdf

    monkeypatch.setattr(load_book.package_build, "build_manifest", manifest)
    job_dir = work / "jobs" / "j1"
    job_dir.mkdir(parents=True)
    (job_dir / "manifest.json").write_text(json.dumps(
        {"job_id": "j1", "status": "done", "name": "book.pdf", "sha256": "a" * 64}), encoding="utf-8")
    app = FastAPI()
    app.include_router(api_v1.router)
    app.dependency_overrides[api_v1.require_token] = lambda: None
    app.dependency_overrides[api_v1.get_pdfflow_dir] = lambda: work
    app.dependency_overrides[api_v1.get_reader] = lambda: Reader()
    real_start = load_book.start
    monkeypatch.setattr(load_book, "start", lambda job, sha: real_start(job, sha, background=False))
    return TestClient(app), data, lib, state, pdf


URL = "/api/v1/intake/jobs/j1"


def test_dry_run_writes_nothing(env):
    client, data, lib, _, _ = env
    plan = client.get(f"{URL}/load-plan").json()
    assert plan["ok"] and plan["title"] == "Моя книга" and plan["year"] == 2020
    assert list(data.iterdir()) == [] and not lib.exists()


def test_load_writes_book_with_owner_metadata_after_backup(env):
    client, data, lib, _, _ = env
    dbm.connect().close()  # база уже есть: перед загрузкой нужен бэкап
    plan = client.get(f"{URL}/load-plan").json()
    assert client.post(f"{URL}/load", json={"sha256": plan["sha256"]}).status_code == 422
    assert client.post(f"{URL}/load", json={"sha256": "0" * 64, "confirm": True}).status_code == 409
    assert client.post(f"{URL}/load", json={"sha256": plan["sha256"], "confirm": True}).status_code == 200
    load = client.get(URL).json()["job"]["load"]
    assert load["status"] == "done", load
    conn = dbm.connect_readonly(dbm.DB_PATH)
    row = dict(conn.execute("SELECT * FROM books").fetchone())
    chunks = dbm.count_chunks(conn, row["book_id"])
    conn.close()
    assert row["title"] == "Моя книга" and row["authors"] == "Иванов" and row["topics"] == "ml"
    assert row["metadata_status"] == "manual_confirmed" and row["needs_review"] == 0
    assert row["status"] == "indexed" and chunks > 0
    assert (lib / row["book_id"] / "package.json").is_file()
    assert list((data / "backups").glob("knowledge_base.sqlite3.auto-*"))
    assert not (data / ".ingest.lock").exists()
    again = client.get(f"{URL}/load-plan").json()
    assert not again["ok"] and "Эта книга уже есть в базе" in again["problems"]


def test_blocked_package_and_scan_are_refused(env):
    client, data, _, state, pdf = env
    state["status"] = "blocked"
    assert not client.get(f"{URL}/load-plan").json()["ok"]
    state["status"] = "ready"
    make_pdf(pdf, text=False)
    plan = client.get(f"{URL}/load-plan").json()
    assert not plan["ok"]
    assert client.post(f"{URL}/load", json={"sha256": plan["sha256"], "confirm": True}).status_code == 409
    assert not (data / "kb.sqlite3").exists()


def test_failure_is_reported_and_can_be_retried(env, monkeypatch):
    client, *_ = env

    def boom(book_id, chunks):
        raise RuntimeError("Ollama недоступна")

    monkeypatch.setattr(ingest, "index_book", boom)
    plan = client.get(f"{URL}/load-plan").json()
    client.post(f"{URL}/load", json={"sha256": plan["sha256"], "confirm": True})
    load = client.get(URL).json()["job"]["load"]
    assert load["status"] == "failed" and load["stage"] == "index" and "Ollama" in load["message"]
    retry = client.get(f"{URL}/load-plan").json()
    assert retry["ok"] and retry["resume"]


def test_load_reports_progress_stages_and_log(env):
    client, *_ = env
    plan = client.get(f"{URL}/load-plan").json()
    client.post(f"{URL}/load", json={"sha256": plan["sha256"], "confirm": True})
    load = client.get(URL).json()["job"]["load"]
    assert load["status"] == "done" and load["percent"] == 100 and load["eta"] is None
    assert [row["name"] for row in load["stages"]] == ["backup", "copy", "extract", "enrich", "store", "index"]
    assert all(row["state"] == "done" for row in load["stages"])
    events = [e["event"] for e in load["log"]]
    assert events[0] == "stage" and events[-1] == "done" and load["elapsed"] >= 0
    assert [e["stage"] for e in load["log"] if e["event"] == "stage"] == ["backup", "copy", "extract", "enrich", "store", "index"]
