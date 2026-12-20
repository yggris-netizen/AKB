import hashlib
import json

import pymupdf
import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from akb import api_intake, api_v1
from akb.api_intake import validate_override

BASE = "/api/v1/intake"


class FakeReader:
    def __init__(self):
        self.known = {}

    def book_id_by_sha(self, sha):
        return self.known.get(sha)


def make_job(work, job_id="job1", sha="a" * 64):
    d = work / "jobs" / job_id
    (d / "artifacts").mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps(
        {"job_id": job_id, "status": "done", "name": "a.pdf", "sha256": sha,
         "created_at": "2026-12-12T10:00:00"}), encoding="utf-8")
    return d


def pdf_bytes() -> bytes:
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), "Test book")
    data = doc.tobytes()
    doc.close()
    return data


@pytest.fixture()
def client(tmp_path):
    reader = FakeReader()
    app = FastAPI()
    app.include_router(api_v1.router)
    app.dependency_overrides[api_v1.require_token] = lambda: None
    app.dependency_overrides[api_v1.get_pdfflow_dir] = lambda: tmp_path / "work"
    app.dependency_overrides[api_v1.get_reader] = lambda: reader
    return TestClient(app), tmp_path / "work", reader


def test_empty_list(client):
    c, work, reader = client
    assert c.get(f"{BASE}/jobs").json() == []


def test_list_and_detail(client, monkeypatch):
    c, work, reader = client
    make_job(work)
    fake = {"status": "blocked", "blockers": [{"code": "authors_missing", "message": "x"}], "warnings": ["w"]}
    monkeypatch.setattr(api_intake.package_build, "build_manifest", lambda job: (fake, None))
    rows = c.get(f"{BASE}/jobs").json()
    assert rows[0]["job_id"] == "job1" and rows[0]["package_status"] == "blocked"
    assert rows[0]["blockers"] == ["authors_missing"] and rows[0]["warnings"] == 1
    assert rows[0]["in_base"] is None
    detail = c.get(f"{BASE}/jobs/job1").json()
    assert detail["draft"] is True and detail["package"]["status"] == "blocked" and detail["package_error"] is None
    assert not (work / "jobs" / "job1" / "ready").exists()  # ничего не записано


def test_in_base_flag(client):
    c, work, reader = client
    make_job(work, sha="b" * 64)
    reader.known["b" * 64] = "book_42"
    assert c.get(f"{BASE}/jobs").json()[0]["in_base"] == "book_42"
    assert c.get(f"{BASE}/jobs/job1").json()["job"]["in_base"] == "book_42"


def test_package_error_is_reported(client, monkeypatch):
    c, work, reader = client
    make_job(work)

    def boom(job):
        raise ValueError("bad override")

    monkeypatch.setattr(api_intake.package_build, "build_manifest", boom)
    detail = c.get(f"{BASE}/jobs/job1").json()
    assert detail["package"] is None and "bad override" in detail["package_error"]
    assert c.get(f"{BASE}/jobs").json()[0]["package_status"] is None


def test_unknown_and_bad_id(client):
    c, work, reader = client
    assert c.get(f"{BASE}/jobs/nope").status_code == 404
    assert c.get(f"{BASE}/jobs/..%2F..").status_code == 404


def test_put_override_writes_only_override_file(client):
    c, work, reader = client
    d = make_job(work)
    r = c.put(f"{BASE}/jobs/job1/override/metadata", json={"title": " Книга ", "authors": "Автор"})
    assert r.status_code == 200
    saved = json.loads((d / "metadata_override.json").read_text(encoding="utf-8"))
    assert saved == {"title": "Книга", "authors": "Автор"}
    detail = c.get(f"{BASE}/jobs/job1").json()
    assert detail["overrides"]["metadata"]["title"] == "Книга"
    assert detail["metadata"]["title"]["source"] == "override"


def test_put_override_rejects_bad_input(client):
    c, work, reader = client
    make_job(work)
    base = f"{BASE}/jobs/job1/override/"
    assert c.put(base + "metadata", json={"isbn_x": "1"}).status_code == 422
    assert c.put(base + "metadata", json={"title": ""}).status_code == 422
    assert c.put(base + "package", json={"selection": "maybe"}).status_code == 422
    assert c.put(base + "package", json={"accept_poor": "yes"}).status_code == 422
    assert c.put(base + "structure", json={"page_offset": "5"}).status_code == 422
    assert c.put(base + "other", json={}).status_code == 404


def test_package_override_roundtrip_matches_pdfflow(client):
    c, work, reader = client
    d = make_job(work)
    assert c.put(f"{BASE}/jobs/job1/override/package", json={"selection": "accept", "accept_poor": True}).status_code == 200
    from pdfflow.package_build import read_override
    assert read_override(d) == {"selection": "accept", "accept_poor": True}


def test_validate_override_structure_ok():
    assert validate_override("structure", {"page_offset": 3, "toc": [], "kinds": {}}) == {"page_offset": 3, "toc": [], "kinds": {}}
    with pytest.raises(HTTPException):
        validate_override("structure", {"zzz": 1})


# --- приём нового PDF ---

def upload(c, data, name="Book.pdf"):
    return c.post(f"{BASE}/upload?filename={name}", content=data, headers={"Content-Type": "application/pdf"})


def test_upload_creates_job_and_starts(client, monkeypatch):
    c, work, reader = client
    started = []
    monkeypatch.setattr(api_intake, "_start", lambda job_id, work_dir: started.append(job_id) or True)
    r = upload(c, pdf_bytes())
    assert r.status_code == 200
    body = r.json()
    assert body["created"] is True and body["started"] is True and body["in_base"] is None
    assert started == [body["job_id"]]
    assert (work / "incoming" / "Book.pdf").exists()
    assert body["job_id"] in [row["job_id"] for row in c.get(f"{BASE}/jobs").json()]


def test_upload_same_file_twice_does_not_start_again(client, monkeypatch):
    c, work, reader = client
    started = []
    monkeypatch.setattr(api_intake, "_start", lambda job_id, work_dir: started.append(job_id) or True)
    data = pdf_bytes(); first = upload(c, data).json()
    second = upload(c, data).json()
    assert second["job_id"] == first["job_id"] and second["created"] is False and second["started"] is False
    assert len(started) == 1
    assert (work / "incoming" / "Book_2.pdf").exists()  # имя не перезаписывает прежний файл


def test_upload_reports_book_already_in_base(client, monkeypatch):
    c, work, reader = client
    monkeypatch.setattr(api_intake, "_start", lambda job_id, work_dir: True)
    data = pdf_bytes()
    reader.known[hashlib.sha256(data).hexdigest()] = "book_7"
    assert upload(c, data).json()["in_base"] == "book_7"


def test_upload_rejects_bad_files(client, monkeypatch):
    c, work, reader = client
    monkeypatch.setattr(api_intake, "_start", lambda *a: (_ for _ in ()).throw(AssertionError("не должен вызываться")))
    assert upload(c, pdf_bytes(), "book.txt").status_code == 422
    assert upload(c, b"not a pdf at all", "book.pdf").status_code == 422
    assert upload(c, b"", "book.pdf").status_code == 422
    assert list((work / "incoming").glob("*")) == []  # ни файла, ни .part не осталось
