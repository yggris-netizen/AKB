import json
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from akb import api_golden, golden

ROOT = Path(__file__).resolve().parents[1]


def book(book_id, title, authors="", quality=""):
    return SimpleNamespace(book_id=book_id, title=title, authors=authors, language="ru", quality_status=quality)


def entry(entry_id, title="T", **extra):
    base = {"id": entry_id, "title": title, "role": "core", "availability": "need_get", "match": []}
    return {**base, **extra}


def data(*entries, **extra):
    return {"title": "Список", "status": "draft", "entries": list(entries), **extra}


def test_in_base_by_title_and_authors():
    g = golden.parse(data(entry("a", match=[{"title": ["dmbok"]}]),
                          entry("b", match=[{"title": ["uml"], "authors": ["фаулер"]}])), "x")
    books = [book("1", "DAMA-DMBOK 2"), book("2", "UML. Основы", "Мартин Фаулер"), book("3", "UML для всех", "Другой")]
    out = golden.resolve(g, books)
    assert [(e["id"], e["status"], e["book_id"]) for e in out["entries"]] == [("a", "in_base", "1"), ("b", "in_base", "2")]
    assert out["summary"] == {"in_base": 2, "open_check": 0, "need_get": 0, "total": 2}


def test_not_in_base_keeps_availability():
    g = golden.parse(data(entry("a", match=[{"title": ["nothing"]}]),
                          entry("b", availability="open_check")), "x")
    out = golden.resolve(g, [book("1", "Другая книга")])
    assert [e["status"] for e in out["entries"]] == ["need_get", "open_check"]
    assert out["entries"][0]["book_id"] is None


def test_yo_and_case_are_ignored():
    g = golden.parse(data(entry("a", match=[{"title": ["ёжик"]}])), "x")
    assert golden.resolve(g, [book("1", "ЕЖИК в тумане")])["entries"][0]["status"] == "in_base"


def test_excluded_book_does_not_count():
    g = golden.parse(data(entry("a", match=[{"title": ["мэтиз"]}])), "x")
    assert golden.resolve(g, [book("1", "Мэтиз", quality="excluded")])["entries"][0]["status"] == "need_get"


def test_second_alternative_matches():
    g = golden.parse(data(entry("a", match=[{"title": ["русское"]}, {"title": ["english"]}])), "x")
    assert golden.resolve(g, [book("1", "The English one")])["entries"][0]["book_id"] == "1"


@pytest.mark.parametrize("bad", [
    [], "x", {"entries": []},
    {"title": "t", "entries": [entry("a", role="boss")]},
    {"title": "t", "entries": [entry("a", availability="free")]},
    {"title": "t", "entries": [entry("A b")]},
    {"title": "t", "entries": [entry("a"), entry("a")]},
    {"title": "t", "entries": [entry("a", match=[{}])]},
    {"title": "t", "entries": [entry("a", match=[{"title": "dmbok"}])]},
    {"title": "t", "status": "weird", "entries": [entry("a")]},
    {"entries": [entry("a")]},
])
def test_bad_files_rejected(bad):
    with pytest.raises(golden.GoldenError):
        golden.parse(bad, "x")


def test_load_errors(tmp_path):
    with pytest.raises(golden.GoldenError) as missing:
        golden.load(tmp_path / "no.json", "no")
    assert missing.value.status == 404
    broken = tmp_path / "bad.json"
    broken.write_text("{ не json", encoding="utf-8")
    with pytest.raises(golden.GoldenError) as error:
        golden.load(broken, "bad")
    assert error.value.status == 500


@pytest.mark.parametrize("bad", ["../x", "A", "a b", "..", "a/b"])
def test_bad_list_ids(tmp_path, bad):
    with pytest.raises(golden.GoldenError):
        golden.list_path(tmp_path, bad)


def test_shipped_list_is_valid():
    path = ROOT / "learning" / "golden" / "system_analysis.json"
    if not path.is_file():
        pytest.skip("список убран владельцем")
    g = golden.load(path, "system_analysis")
    assert g["status"] == "draft" and len(g["entries"]) >= 10
    assert {e["role"] for e in g["entries"]} == set(golden.ROLES)
    assert all("http" not in json.dumps(e) for e in g["entries"])


@pytest.fixture
def client(tmp_path):
    folder = tmp_path / "golden"
    folder.mkdir()
    (folder / "sa.json").write_text(json.dumps(data(
        entry("a", match=[{"title": ["dmbok"]}]), entry("b")), ensure_ascii=False), encoding="utf-8")
    (folder / "broken.json").write_text("{", encoding="utf-8")
    books = [book("1", "DAMA-DMBOK")]
    app = FastAPI()
    app.include_router(api_golden.build_router(lambda: SimpleNamespace(books=lambda: books), lambda: folder,
                                               lambda: None, lambda: None))
    return TestClient(app), folder


def test_api_detail(client):
    http, _ = client
    body = http.get("/golden/sa").json()
    assert body["summary"] == {"in_base": 1, "open_check": 0, "need_get": 1, "total": 2}
    assert body["entries"][0]["book_id"] == "1" and body["entries"][1]["status"] == "need_get"
    assert http.get("/golden/nope").status_code == 404
    assert http.get("/golden/..%2Fx").status_code in (404, 422)
    assert http.get("/golden/broken").status_code == 500


def test_api_list(client):
    http, folder = client
    (folder / "broken.json").unlink()
    assert http.get("/golden").json() == [
        {"id": "sa", "title": "Список", "status": "draft", "total": 2, "in_base": 1}]
