import hashlib

import pymupdf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from akb import api_intake, api_v1, quarantine

UPLOAD = "/api/v1/acquisition/manual"
INTAKE = "/api/v1/intake"


def pdf(pages=6) -> bytes:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page().insert_textbox(pymupdf.Rect(30, 30, 560, 810),
                                      "Gradient descent is used to train models. " * 30, fontsize=9)
    data = doc.tobytes()
    doc.close()
    return data


class Reader:
    def book_id_by_sha(self, sha):
        return None


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.delenv("AKB_API_TOKEN", raising=False)
    monkeypatch.setattr(api_intake, "_start", lambda job_id, work_dir: True)
    app = FastAPI()
    app.include_router(api_v1.router)
    app.dependency_overrides[api_v1.require_token] = lambda: None
    app.dependency_overrides[api_v1.get_reader] = lambda: Reader()
    app.dependency_overrides[api_v1.get_acquisition_root] = lambda: tmp_path / "acq"
    app.dependency_overrides[api_v1.get_inbox_dir] = lambda: tmp_path / "inbox"
    app.dependency_overrides[api_v1.get_pdfflow_dir] = lambda: tmp_path / "work"
    app.dependency_overrides[quarantine.get_quarantine_dir] = lambda: tmp_path / "q"
    return TestClient(app)


def upload(client, data):
    return client.post(f"{UPLOAD}/upload", params={"filename": "Книга.pdf"}, content=data).json()


def test_uploaded_file_goes_to_intake_once(client, tmp_path):
    data = pdf()
    sha = upload(client, data)["sha256"]
    assert sha == hashlib.sha256(data).hexdigest()
    first = client.post(f"{INTAKE}/from-upload/{sha}").json()
    assert first["created"] is True
    again = client.post(f"{INTAKE}/from-upload/{sha}").json()
    assert again["created"] is False and again["job_id"] == first["job_id"]
    assert [p.name for p in (tmp_path / "work" / "incoming").iterdir()] == ["Книга.pdf"]
    assert client.get(f"{INTAKE}/jobs").json()[0]["sha256"] == sha
    # исходник остаётся: после приёма его можно передать в inbox
    assert client.get(f"{UPLOAD}/{sha}").json()["status"] == "ready"


def test_only_ready_files_go_to_intake(client, tmp_path):
    sha = upload(client, pdf())["sha256"]
    client.post(f"{UPLOAD}/{sha}/reject")
    assert client.post(f"{INTAKE}/from-upload/{sha}").status_code == 409
    assert client.post(f"{INTAKE}/from-upload/{'a' * 64}").status_code == 404
    assert not (tmp_path / "work" / "incoming").exists()
