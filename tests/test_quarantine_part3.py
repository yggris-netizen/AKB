import json
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from akb import api_golden


def make(tmp_path):
    folder = tmp_path / "golden"
    folder.mkdir()
    for name in ("sa", "ai_ml"):
        (folder / f"{name}.json").write_text(
            json.dumps({"title": "T", "status": "draft", "entries": []}), encoding="utf-8")
    app = FastAPI()
    app.include_router(api_golden.build_router(
        lambda: SimpleNamespace(books=lambda: []), lambda: folder, lambda: None, lambda: None,
        lambda: tmp_path / "q"))
    return TestClient(app), folder


def test_delete_list_moves_file(tmp_path):
    client, folder = make(tmp_path)
    assert client.delete("/golden/sa").json() == {"removed": "sa"}
    assert not (folder / "sa.json").exists()
    assert (next((tmp_path / "q").iterdir()) / "golden" / "sa.json").is_file()
    assert client.delete("/golden/sa").status_code == 404


def test_main_list_stays(tmp_path):
    client, folder = make(tmp_path)
    assert client.delete("/golden/ai_ml").status_code == 422
    assert (folder / "ai_ml.json").is_file()
