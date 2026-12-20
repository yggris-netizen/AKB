import hashlib
import json

from types import SimpleNamespace

import pymupdf
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from akb import api_v1, programs, quarantine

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

URL = "/api/v1/acquisition/manual"
PROGRAM = {"version": "t", "books": {}, "lessons": []}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("AKB_API_TOKEN", raising=False)
    root = tmp_path / "learning"
    root.mkdir()
    default = tmp_path / "program.json"
    default.write_text(json.dumps(PROGRAM), encoding="utf-8")
    reader = FakeReader()
    app = FastAPI()
    app.include_router(api_v1.router)
    app.dependency_overrides[api_v1.require_token] = lambda: None
    app.dependency_overrides[api_v1.get_reader] = lambda: reader
    app.dependency_overrides[api_v1.get_cache_root] = lambda: root
    app.dependency_overrides[api_v1.get_program_path] = lambda: default
    app.dependency_overrides[api_v1.get_acquisition_root] = lambda: tmp_path / "acq"
    app.dependency_overrides[api_v1.get_inbox_dir] = lambda: tmp_path / "inbox"
    app.dependency_overrides[quarantine.get_quarantine_dir] = lambda: tmp_path / "q"
    return TestClient(app), programs.ProgramStore(root, default), reader, tmp_path


def upload(client, data):
    response = client.post(f"{URL}/upload", params={"filename": "a.pdf"}, content=data)
    assert response.status_code == 200
    return response.json()


def test_delete_active_program_moves_folder(env):
    client, store, _, tmp = env
    store.register("sa", "SA", program=PROGRAM)
    store.activate("sa")
    body = client.delete("/api/v1/programs/sa").json()
    assert body["active"] == "ai_ml" and [p["id"] for p in body["items"]] == ["ai_ml"]
    assert not (store.programs_dir / "sa").exists()
    day = next((tmp / "q").iterdir())
    assert (day / "programs" / "sa" / "program.json").is_file()


def test_main_and_unknown_program_stay(env):
    client, store, _, tmp = env
    assert client.delete("/api/v1/programs/ai_ml").status_code == 422
    assert client.delete("/api/v1/programs/nope").status_code == 404
    assert store.default_program.is_file() and not (tmp / "q").exists()


def test_remove_rejected_upload(env):
    client, _, _, tmp = env
    sha = upload(client, text_pdf())["sha256"]
    assert client.delete(f"{URL}/{sha}").status_code == 409  # годный файл сначала отклоняют
    client.post(f"{URL}/{sha}/reject")
    assert client.delete(f"{URL}/{sha}").json() == {"removed": sha}
    assert client.get(URL).json() == []
    day = next((tmp / "q").iterdir())
    assert (day / "uploads" / f"{sha}.pdf").is_file() and (day / "uploads" / f"{sha}.json").is_file()


def test_remove_scan_and_duplicate(env):
    client, _, reader, _ = env
    scan = upload(client, blank_pdf())["sha256"]
    data = text_pdf()
    reader.known[hashlib.sha256(data).hexdigest()] = "b1"
    dup = upload(client, data)["sha256"]
    for sha in (scan, dup):
        assert client.delete(f"{URL}/{sha}").status_code == 200
    assert client.get(URL).json() == []
