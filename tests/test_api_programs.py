import json

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from akb import api_v1, programs


def make_program(version, title):
    return {"version": version, "books": {}, "lessons": [
        {"id": "l1", "group": "Тест", "title": title, "hours": 1, "readings": [],
         "practice": "", "questions": []}]}


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("AKB_API_TOKEN", raising=False)
    root = tmp_path / "learning"
    root.mkdir()
    default = tmp_path / "program.json"
    default.write_text(json.dumps(make_program("main", "Основной урок")), encoding="utf-8")
    app = FastAPI()
    app.include_router(api_v1.router)
    app.dependency_overrides[api_v1.require_token] = lambda: None
    app.dependency_overrides[api_v1.get_cache_root] = lambda: root
    app.dependency_overrides[api_v1.get_program_path] = lambda: default
    app.dependency_overrides[api_v1.get_reader] = lambda: object()
    store = programs.ProgramStore(root, default)
    return TestClient(app), store, root


def add_second(store):
    store.register("sa", "Системный анализ", program=make_program("sa", "Урок системного анализа"))


def test_list_without_registry(env):
    client, _, root = env
    body = client.get("/api/v1/programs").json()
    assert body["active"] == "ai_ml"
    assert [(p["id"], p["active"], p["available"]) for p in body["items"]] == [("ai_ml", True, True)]
    assert not (root / "programs.json").exists()


def test_default_program_unchanged(env):
    client, _, root = env
    overview = client.get("/api/v1/learning/overview").json()
    assert overview["version"] == "main" and overview["has_progress"] is False
    put = client.put("/api/v1/learning/lessons/l1/state", json={"hours": 2})
    assert put.status_code == 200 and put.json()["state"]["hours"] == 2
    assert (root / "progress.json").is_file()
    assert not (root / "programs.json").exists()
    assert client.get("/api/v1/learning/lessons/l1").json()["state"]["hours"] == 2


def test_second_program_has_own_progress(env):
    client, store, root = env
    add_second(store)
    client.put("/api/v1/learning/lessons/l1/state", json={"hours": 2})
    put = client.put("/api/v1/learning/lessons/l1/state?program=sa",
                     json={"hours": 5, "notes": "про sa"})
    assert put.status_code == 200
    assert (root / "programs" / "sa" / "progress.json").is_file()
    main = client.get("/api/v1/learning/lessons/l1").json()
    other = client.get("/api/v1/learning/lessons/l1?program=sa").json()
    assert main["state"]["hours"] == 2 and main["state"]["notes"] == ""
    assert other["state"]["hours"] == 5 and other["state"]["notes"] == "про sa"
    assert other["lesson"]["title"] == "Урок системного анализа"


def test_activate_switches_default_program(env):
    client, store, _ = env
    add_second(store)
    body = client.post("/api/v1/programs/sa/activate").json()
    assert body["active"] == "sa"
    assert {p["id"]: p["active"] for p in body["items"]} == {"ai_ml": False, "sa": True}
    assert client.get("/api/v1/learning/overview").json()["version"] == "sa"
    assert client.get("/api/v1/learning/overview?program=ai_ml").json()["version"] == "main"
    assert client.post("/api/v1/programs/ai_ml/activate").json()["active"] == "ai_ml"
    assert client.get("/api/v1/learning/overview").json()["version"] == "main"


def test_errors(env):
    client, store, _ = env
    add_second(store)
    assert client.get("/api/v1/learning/overview?program=nope").status_code == 404
    assert client.get("/api/v1/learning/overview?program=A").status_code == 422
    assert client.get("/api/v1/learning/lessons/l1?program=..").status_code == 422
    assert client.get("/api/v1/learning/lessons/zzz?program=sa").status_code == 404
    assert client.post("/api/v1/programs/nope/activate").status_code == 404
    assert client.post("/api/v1/programs/A/activate").status_code == 422
    assert client.put("/api/v1/learning/lessons/l1/state?program=nope",
                      json={"hours": 1}).status_code == 404


def test_report_for_chosen_program(env):
    client, store, _ = env
    add_second(store)
    client.put("/api/v1/learning/lessons/l1/state?program=sa", json={"hours": 3})
    assert "Урок системного анализа" in client.get("/api/v1/learning/report?program=sa").json()["text"]
    assert client.get("/api/v1/learning/report").json()["text"].count("##") == 0


def test_broken_registry_gives_500_and_is_kept(env):
    client, _, root = env
    (root / "programs.json").write_text("{ не json", encoding="utf-8")
    assert client.get("/api/v1/programs").status_code == 500
    assert client.get("/api/v1/learning/overview").status_code == 500
    assert (root / "programs.json").read_text(encoding="utf-8") == "{ не json"
