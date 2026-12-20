import hashlib
from types import SimpleNamespace

import pymupdf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from akb import api_acquisition, api_v1

TEXT = "Gradient descent is an optimization method used to train models. " * 25


def text_pdf(pages=6) -> bytes:
    doc = pymupdf.open()
    for _ in range(pages):
        doc.new_page().insert_textbox(pymupdf.Rect(30, 30, 560, 810), TEXT, fontsize=9)
    data = doc.tobytes()
    doc.close()
    return data


def blank_pdf() -> bytes:
    doc = pymupdf.open()
    doc.new_page()
    data = doc.tobytes()
    doc.close()
    return data


class FakeReader:
    def __init__(self):
        self.known = {}

    def book_id_by_sha(self, sha):
        return self.known.get(sha)

    def book(self, book_id):
        return SimpleNamespace(title="Книга в базе", authors="Автор")


def make_app(tmp_path, reader, *, auth_override=True):
    app = FastAPI()
    app.include_router(api_v1.router)
    if auth_override:
        app.dependency_overrides[api_v1.require_token] = lambda: None
    app.dependency_overrides[api_v1.get_reader] = lambda: reader
    app.dependency_overrides[api_v1.get_acquisition_root] = lambda: tmp_path / "acq"
    app.dependency_overrides[api_v1.get_inbox_dir] = lambda: tmp_path / "inbox"
    return app


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("AKB_API_TOKEN", raising=False)
    reader = FakeReader()
    return TestClient(make_app(tmp_path, reader)), reader, tmp_path


URL = "/api/v1/acquisition/manual"


def post_pdf(client, data, name="Автор - Книга.pdf"):
    return client.post(f"{URL}/upload", params={"filename": name}, content=data,
                       headers={"Content-Type": "application/pdf"})


def test_upload_list_commit_flow(env):
    client, _, tmp = env
    data = text_pdf()
    sha = hashlib.sha256(data).hexdigest()
    response = post_pdf(client, data)
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ready" and body["sha256"] == sha and body["pages"] == 6
    assert [i["sha256"] for i in client.get(URL).json()] == [sha]
    assert client.get(f"{URL}/{sha}").json()["status"] == "ready"

    assert client.post(f"{URL}/{sha}/commit", json={}).status_code == 422
    assert client.post(f"{URL}/{sha}/commit", json={"rights_confirmed": False}).status_code == 422
    done = client.post(f"{URL}/{sha}/commit", json={"rights_confirmed": True})
    assert done.status_code == 200 and done.json()["status"] == "sent_to_inbox"
    assert (tmp / "inbox" / "Автор - Книга.pdf").read_bytes() == data
    assert client.post(f"{URL}/{sha}/commit", json={"rights_confirmed": True}).status_code == 409


def test_duplicate_scan_and_errors(env):
    client, reader, _ = env
    data = text_pdf()
    reader.known[hashlib.sha256(data).hexdigest()] = "b1"
    dup = post_pdf(client, data).json()
    assert dup["status"] == "duplicate" and dup["duplicate_of"]["book_id"] == "b1"
    assert post_pdf(client, blank_pdf(), "scan.pdf").json()["status"] == "needs_ocr"
    assert post_pdf(client, b"not a pdf").status_code == 422
    assert post_pdf(client, b"").status_code == 422
    assert client.get(f"{URL}/{'a' * 64}").status_code == 404
    assert client.get(f"{URL}/not-a-sha").status_code == 422
    assert client.post(f"{URL}/{'a' * 64}/reject").status_code == 404


def test_reject(env):
    client, _, tmp = env
    sha = post_pdf(client, text_pdf()).json()["sha256"]
    assert client.post(f"{URL}/{sha}/reject").json()["status"] == "rejected"
    assert (tmp / "acq" / "rejected" / f"{sha}.pdf").exists()


def test_upload_size_limit(env, monkeypatch):
    client, _, tmp = env
    monkeypatch.setattr(api_acquisition, "UPLOAD_LIMIT", 100)
    response = post_pdf(client, text_pdf())
    assert response.status_code == 413
    assert not list((tmp / "acq" / "manual_staging").glob(".upload-*"))


def test_token_is_required_when_set(tmp_path, monkeypatch):
    monkeypatch.setenv("AKB_API_TOKEN", "secret")
    client = TestClient(make_app(tmp_path, FakeReader(), auth_override=False))
    assert client.get(URL).status_code == 401
    assert client.get(URL, headers={"X-AKB-Token": "wrong"}).status_code == 401
    assert client.get(URL, headers={"X-AKB-Token": "secret"}).status_code == 200
    assert client.post(f"{URL}/upload", params={"filename": "a.pdf"}, content=b"%PDF-").status_code == 401
