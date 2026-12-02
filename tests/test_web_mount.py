from fastapi import FastAPI
from fastapi.testclient import TestClient

from akb.api import app, mount_web


def make_dist(tmp_path):
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<!doctype html><title>AKB</title>", encoding="utf-8")
    (dist / "assets" / "a.js").write_text("console.log(1)", encoding="utf-8")
    return dist


def test_no_build_means_no_mount(tmp_path):
    other = FastAPI()
    assert mount_web(other, tmp_path / "missing") is False
    assert TestClient(other).get("/").status_code == 404


def test_serves_index_and_assets(tmp_path):
    other = FastAPI()
    assert mount_web(other, make_dist(tmp_path)) is True
    client = TestClient(other)
    assert "AKB" in client.get("/").text
    assert client.get("/assets/a.js").status_code == 200


def test_api_routes_stay_reachable_after_mount(tmp_path):
    from akb import api_v1

    other = FastAPI()
    other.include_router(api_v1.router)
    mount_web(other, make_dist(tmp_path))
    # Без токена и с чужого адреса API по-прежнему закрыт, а не подменён страницей.
    response = TestClient(other, client=("203.0.113.5", 5000)).get("/api/v1/books")
    assert response.status_code in (401, 403)
    assert "detail" in response.json()


def test_real_app_keeps_api_paths():
    paths = app.openapi()["paths"]
    assert "/api/v1/books" in paths and "/ask" in paths and "/search" in paths
