import json
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from akb import api_intake, api_v1


class FakeReader:
    def book_id_by_sha(self, sha):
        return None


def make_job(work, job_id="job1"):
    d = work / "jobs" / job_id
    (d / "artifacts").mkdir(parents=True)
    (d / "manifest.json").write_text(json.dumps(
        {"job_id": job_id, "status": "done", "name": "a.pdf", "created_at": "2026-12-12T10:00:00"}), encoding="utf-8")


@pytest.fixture()
def client(tmp_path):
    app = FastAPI()
    app.include_router(api_v1.router)
    app.dependency_overrides[api_v1.require_token] = lambda: None
    app.dependency_overrides[api_v1.get_pdfflow_dir] = lambda: tmp_path / "work"
    app.dependency_overrides[api_v1.get_reader] = lambda: FakeReader()
    return TestClient(app), tmp_path / "work"


def fake_outcome(**kw):
    base = dict(status="done", executed=[], refreshed=["package"], skipped=["metadata"], busy=False, error="")
    base.update(kw)
    return SimpleNamespace(**base)


def test_run_defaults_to_package_without_force(client, monkeypatch):
    c, work = client
    make_job(work)
    calls = []
    monkeypatch.setattr(api_intake, "run_job",
                        lambda job, config, stages, only, force: calls.append((only, force, config.work_dir)) or fake_outcome())
    r = c.post("/api/v1/intake/jobs/job1/run")
    assert r.status_code == 200
    assert calls == [(["package"], False, work)]
    assert r.json()["refreshed"] == ["package"]


def test_run_rejects_heavy_stages_and_unknown_job(client, monkeypatch):
    c, work = client
    make_job(work)
    monkeypatch.setattr(api_intake, "run_job", lambda *a: (_ for _ in ()).throw(AssertionError("не должен вызываться")))
    assert c.post("/api/v1/intake/jobs/job1/run", json={"stages": ["ocr"]}).status_code == 422
    assert c.post("/api/v1/intake/jobs/job1/run", json={"force": True}).status_code == 422
    assert c.post("/api/v1/intake/jobs/nope/run").status_code == 404
