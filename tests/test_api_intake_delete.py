import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from akb import api_intake, api_v1, quarantine

BASE = "/api/v1/intake"


class FakeReader:
    def book_id_by_sha(self, sha):
        return None


def make_job(work, job_id, status, sha, name="a.pdf", origin=None):
    d = work / "jobs" / job_id
    (d / "artifacts").mkdir(parents=True)
    manifest = {"job_id": job_id, "status": status, "name": name, "sha256": sha,
                "created_at": "2026-12-12T10:00:00"}
    if origin:
        manifest["origins"] = [{"path": str(origin)}]
    (d / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return d


@pytest.fixture()
def env(tmp_path):
    app = FastAPI()
    app.include_router(api_v1.router)
    app.dependency_overrides[api_v1.require_token] = lambda: None
    app.dependency_overrides[api_v1.get_pdfflow_dir] = lambda: tmp_path / "work"
    app.dependency_overrides[api_v1.get_reader] = lambda: FakeReader()
    app.dependency_overrides[quarantine.get_quarantine_dir] = lambda: tmp_path / "q"
    return TestClient(app), tmp_path / "work", tmp_path / "q"


def test_delete_rejected_job_moves_folder_and_incoming_file(env):
    client, work, q = env
    incoming = work / "incoming"
    incoming.mkdir(parents=True)
    pdf = incoming / "a.pdf"
    pdf.write_bytes(b"%PDF")
    d = make_job(work, "j1", "rejected", "a" * 64, origin=pdf)
    assert client.get(f"{BASE}/jobs").json()[0]["removable"] is True
    resp = client.delete(f"{BASE}/jobs/j1")
    assert resp.status_code == 200 and resp.json()["removed"] == "j1"
    assert not d.exists() and not pdf.exists()
    day = next(q.iterdir())
    assert (day / "intake_jobs" / "j1").exists() and (day / "intake_files" / "a.pdf").exists()
    entries = [json.loads(line) for line in (day / "actions.log").read_text(encoding="utf-8").splitlines()]
    assert len(entries) == 2 and all(e["actor"] for e in entries)


def test_running_job_is_not_removable(env):
    client, work, q = env
    d = make_job(work, "j2", "running", "b" * 64)
    assert client.get(f"{BASE}/jobs").json()[0]["removable"] is False
    assert client.delete(f"{BASE}/jobs/j2").status_code == 409
    assert d.exists() and not q.exists()


def test_unknown_job_404(env):
    client, _, _ = env
    assert client.delete(f"{BASE}/jobs/none").status_code == 404


def test_cleanup_moves_only_removable(env):
    client, work, q = env
    keep = make_job(work, "k", "running", "c" * 64)
    gone = make_job(work, "g", "failed", "d" * 64)
    resp = client.post(f"{BASE}/jobs/cleanup")
    assert resp.status_code == 200 and resp.json()["removed"] == ["g"]
    assert keep.exists() and not gone.exists()


def test_quarantine_unavailable_keeps_job(env, tmp_path):
    client, work, _ = env
    d = make_job(work, "j3", "rejected", "e" * 64)
    blocker = tmp_path / "file"
    blocker.write_text("x")
    client.app.dependency_overrides[quarantine.get_quarantine_dir] = lambda: blocker / "q"
    assert client.delete(f"{BASE}/jobs/j3").status_code == 500
    assert d.exists()
