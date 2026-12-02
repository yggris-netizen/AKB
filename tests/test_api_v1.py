import hashlib
import os
import time

import pymupdf
import pytest
from fastapi.testclient import TestClient

from akb import api_v1, db
from akb import reader_service as rs
from akb.api import app
from akb.tutor.service import PROMPT_VERSION
from akb.tutor.storage import TutorStorage

PROSE = ("Градиентный спуск — это метод оптимизации. На каждом шаге параметры модели "
         "сдвигаются против градиента функции потерь. Скорость обучения задаёт размер шага.")
PNG = b"\x89PNG\r\n\x1a\n"


def make_pdf(path, pages=3, toc=True):
    doc = pymupdf.open()
    for i in range(pages):
        page = doc.new_page()
        page.insert_text((72, 100), f"Page {i + 1} gradient descent text " * 3, fontsize=11)
    if toc:
        doc.set_toc([[1, "Intro", 1], [1, "Steps", 2]])
    doc.save(path)
    doc.close()


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("AKB_API_TOKEN", raising=False)
    main = tmp_path / "kb.sqlite3"
    conn = db.sqlite3.connect(main)
    conn.executescript(db.SCHEMA)
    for book_id, title, lang, quality in (("b1", "Градиенты", "ru", ""),
                                          ("b2", "Deep Nets", "en", "text_defects"),
                                          ("b3", "Без файла", "ru", "")):
        pdf = tmp_path / f"{book_id}.pdf"
        if book_id != "b3":
            make_pdf(pdf)
        conn.execute(
            "INSERT INTO books (book_id, title, authors, year, language, pdf_path, status, "
            "metadata_status, needs_review) VALUES (?,?,?,?,?,?,?,?,0)",
            (book_id, title, "Автор " + book_id, 2020, lang, str(pdf), "indexed",
             "manual_confirmed"))
    conn.commit()
    conn.close()

    searched = []

    def fake_search(query, top_k=6, book_ids=None, status=None):
        searched.append((query, top_k, book_ids))
        return [{"book_id": "b1", "page_start": 2, "text": PROSE, "rrf_score": 0.5}]

    reader = rs.ReaderService(main, tmp_path, search_fn=fake_search)
    storage = TutorStorage(tmp_path / "learning" / "tutor.sqlite3", main_db=main)
    cache = tmp_path / "learning"
    # quality_status берётся из колонки, которой нет в схеме: проверяем флаг через подмену.
    reader.books = lambda: [
        b if b.book_id != "b2" else rs.BookInfo(b.book_id, b.title, b.authors, b.year,
                                                b.language, b.pdf_path, "text_defects")
        for b in rs.ReaderService.books(reader)]
    app.dependency_overrides[api_v1.get_reader] = lambda: reader
    app.dependency_overrides[api_v1.get_storage] = lambda: storage
    app.dependency_overrides[api_v1.get_cache_root] = lambda: cache
    client = TestClient(app, client=("127.0.0.1", 50000))
    yield client, main, storage, cache, searched
    app.dependency_overrides.clear()


# ---------------------------------------------------------------- защита

def test_dev_mode_local_only(env):
    client, *_ = env
    assert client.get("/api/v1/books").status_code == 200
    remote = TestClient(app, client=("203.0.113.5", 1234))
    assert remote.get("/api/v1/books").status_code == 403


def test_token_required_when_set(env, monkeypatch):
    client, *_ = env
    monkeypatch.setenv("AKB_API_TOKEN", "s3cret")
    assert client.get("/api/v1/books").status_code == 401
    assert client.get("/api/v1/books", headers={"X-AKB-Token": "bad"}).status_code == 401
    assert client.get("/api/v1/books", headers={"X-AKB-Token": "s3cret"}).status_code == 200
    # с токеном допустим и нелокальный адрес
    remote = TestClient(app, client=("203.0.113.5", 1234))
    assert remote.get("/api/v1/books", headers={"X-AKB-Token": "s3cret"}).status_code == 200


def test_cors_only_for_local_origins(env):
    client, *_ = env
    ask = {"Access-Control-Request-Method": "GET", "Access-Control-Request-Headers": "x-akb-token"}
    ok = client.options("/api/v1/books", headers={"Origin": "http://localhost:5173", **ask})
    assert ok.headers["access-control-allow-origin"] == "http://localhost:5173"
    bad = client.options("/api/v1/books", headers={"Origin": "https://evil.example", **ask})
    assert "access-control-allow-origin" not in bad.headers


# ---------------------------------------------------------------- книги

def test_books_filters_and_counters(env):
    client, _, storage, *_ = env
    storage.upsert_page_state("b1", 1, note_md="заметка", bookmarked=True)
    storage.upsert_page_state("b1", 2, bookmarked=True)
    data = client.get("/api/v1/books").json()
    assert data["total"] == 3 and [b["book_id"] for b in data["items"]] == ["b2", "b3", "b1"]
    b1 = next(b for b in data["items"] if b["book_id"] == "b1")
    assert b1["bookmarks"] == 2 and b1["notes"] == 1 and not b1["has_defects"]

    assert [b["book_id"] for b in client.get("/api/v1/books?language=en").json()["items"]] == ["b2"]
    assert client.get("/api/v1/books?exclude_defects=true").json()["total"] == 2
    assert [b["book_id"] for b in client.get("/api/v1/books?q=градиент").json()["items"]] == ["b1"]
    assert client.get("/api/v1/books?q=автор b3").json()["total"] == 1
    paged = client.get("/api/v1/books?limit=1&offset=1").json()
    assert paged["total"] == 3 and len(paged["items"]) == 1
    assert client.get("/api/v1/books?limit=0").status_code == 422


def test_toc(env):
    client, *_ = env
    items = client.get("/api/v1/books/b1/toc").json()["items"]
    assert [(i["title"], i["page"]) for i in items] == [("Intro", 1), ("Steps", 2)]
    assert client.get("/api/v1/books/b3/toc").status_code == 404  # файла нет
    assert client.get("/api/v1/books/nope/toc").status_code == 404


def test_cover_cached_and_placeholder(env):
    client, _, _, cache, _ = env
    first = client.get("/api/v1/books/b1/cover")
    assert first.status_code == 200 and first.content.startswith(PNG)
    assert (cache / "covers_cache" / "b1.png").is_file()
    assert client.get("/api/v1/books/b1/cover").content == first.content

    stub = client.get("/api/v1/books/b3/cover")
    assert stub.status_code == 200 and stub.content.startswith(PNG)
    assert stub.headers["x-akb-cover"] == "placeholder"
    assert not (cache / "covers_cache" / "b3.png").exists()
    assert client.get("/api/v1/books/nope/cover").status_code == 404


# ---------------------------------------------------------------- страница

def test_page_bundle_with_state_and_cached_modes(env):
    client, _, storage, *_ = env
    storage.upsert_page_state("b1", 2, note_md="моя заметка", bookmarked=True)
    storage.save_explanation("b1", 2, "simple", PROMPT_VERSION, "gemini", "g-model", "текст")
    storage.save_explanation("b1", 2, "self_check", "0", "ollama", "old", "устарело")
    page = client.get("/api/v1/books/b1/pages/2").json()
    assert page["page_num"] == 2 and page["page_count"] == 3
    assert "Page 2" in page["text"] and "Page 1" in page["prev_tail"]
    assert page["chapter_title"] == "Steps" and page["quality"] == "ok"
    assert page["state"]["note_md"] == "моя заметка" and page["state"]["bookmarked"] is True
    assert [(c["mode"], c["provider"]) for c in page["cached_explanations"]] == [("simple", "gemini")]
    assert page["book"]["title"] == "Градиенты"


def test_page_errors(env):
    client, *_ = env
    assert client.get("/api/v1/books/b1/pages/0").status_code == 404
    assert client.get("/api/v1/books/b1/pages/4").status_code == 404
    assert client.get("/api/v1/books/nope/pages/1").status_code == 404
    assert client.get("/api/v1/books/b3/pages/1").status_code == 404
    assert client.get("/api/v1/books/..%2Fx/pages/1").status_code == 404


def test_pdf_page_render_and_cache(env):
    client, _, _, cache, _ = env
    r = client.get("/api/v1/books/b1/pages/2/pdf-page")
    assert r.status_code == 200 and r.content.startswith(PNG)
    assert (cache / "page_renders_cache" / "b1" / "p_2.png").is_file()
    small = client.get("/api/v1/books/b1/pages/2/pdf-page?scale=1")
    assert len(small.content) < len(r.content)
    assert (cache / "page_renders_cache" / "b1" / "p_2_x1.0.png").is_file()
    assert client.get("/api/v1/books/b1/pages/9/pdf-page").status_code == 404
    assert client.get("/api/v1/books/b1/pages/1/pdf-page?scale=9").status_code == 422
    assert client.get("/api/v1/books/nope/pages/1/pdf-page").status_code == 404
    assert client.get("/api/v1/books/b3/pages/1/pdf-page").status_code == 404


def test_trim_cache_removes_oldest(tmp_path):
    for i in range(3):
        f = tmp_path / f"{i}.png"
        f.write_bytes(b"x" * 100)
        os.utime(f, (time.time() - 100 + i, time.time() - 100 + i))
    api_v1.trim_cache(tmp_path, limit=150)
    assert [p.name for p in tmp_path.glob("*.png")] == ["2.png"]


# ---------------------------------------------------------------- поиск

def test_search(env):
    client, _, _, _, searched = env
    r = client.post("/api/v1/search", json={"query": "градиентный спуск", "top_k": 5})
    assert r.status_code == 200
    body = r.json()
    assert body["vector_used"] is True and body["hidden"] == 0
    hit = body["hits"][0]
    assert (hit["book_id"], hit["page_num"], hit["chapter_title"]) == ("b1", 2, "Steps")
    assert "text" not in hit and "Градиентный" in hit["snippet"]
    assert searched[0][1] == 15

    filtered = client.post("/api/v1/search", json={"query": "x", "language": "en"})
    assert filtered.json()["hits"] == []
    assert client.post("/api/v1/search", json={"query": "x", "book_id": "nope"}).status_code == 404
    assert client.post("/api/v1/search", json={"query": ""}).status_code == 422
    assert client.post("/api/v1/search", json={"query": "x", "top_k": 99}).status_code == 422


def test_search_failure_is_503(env):
    client, *_ = env

    def boom(*a, **k):
        raise RuntimeError("chroma down")

    app.dependency_overrides[api_v1.get_reader] = lambda: rs.ReaderService(
        env[1], env[3].parent, search_fn=boom)
    assert client.post("/api/v1/search", json={"query": "x"}).status_code == 503


# ---------------------------------------------------------------- инвариант

def test_main_db_not_modified(env):
    client, main, _, _, _ = env
    before = sha(main)
    for url in ("/api/v1/books", "/api/v1/books/b1/toc", "/api/v1/books/b1/cover",
                "/api/v1/books/b1/pages/2", "/api/v1/books/b1/pages/2/pdf-page"):
        assert client.get(url).status_code == 200
    client.post("/api/v1/search", json={"query": "градиент"})
    assert sha(main) == before
    assert not main.with_name(main.name + "-wal").exists()


def test_old_endpoints_still_present():
    paths = set(app.openapi()["paths"])
    assert {"/ask", "/search", "/api/v1/books", "/api/v1/search"} <= paths


# ================================================================ этап 2

import json  # noqa: E402

from akb.tutor.llm_cascade import AllProvidersFailed, LLMResult  # noqa: E402


class FakeLLM:
    def __init__(self):
        self.calls, self.fail = [], False

    def generate(self, system, user, local_only=False, clean=str.strip):
        self.calls.append((user, local_only))
        if self.fail:
            raise AllProvidersFailed(["gemini (m): HTTP 429", "ollama (m): нет связи"])
        return LLMResult(f"Ответ {len(self.calls)}", "gemini", "g-model", 5, ("x",))


@pytest.fixture
def llm(env):
    fake = FakeLLM()
    app.dependency_overrides[api_v1.get_llm] = lambda: fake
    return fake


def explain(client, **kw):
    body = {"book_id": "b1", "page_num": 2, "mode": "simple", **kw}
    return client.post("/api/v1/tutor/explain", json=body)


def test_explain_cache_refresh_and_style(env, llm):
    client, *_ = env
    assert client.get("/api/v1/books/b1/pages/2").status_code == 200
    assert llm.calls == []  # открытие страницы модель не вызывает
    first = explain(client).json()
    assert first["cached"] is False and first["content"] == "Ответ 1" and first["skipped"] == ["x"]
    second = explain(client).json()
    assert second["cached"] is True and second["content"] == "Ответ 1" and len(llm.calls) == 1
    forced = explain(client, force_refresh=True).json()
    assert forced["cached"] is False and forced["content"] == "Ответ 2"
    assert explain(client).json()["content"] == "Ответ 2"
    styled = explain(client, style_hint="rigorous").json()
    assert styled["cached"] is False and "строго" in llm.calls[-1][0]
    assert explain(client, style_hint="rigorous").json()["cached"] is True
    assert explain(client).json()["content"] == "Ответ 2"  # стили кэшируются раздельно
    assert explain(client, local_only=True, force_refresh=True).status_code == 200
    assert llm.calls[-1][1] is True
    modes = client.get("/api/v1/books/b1/pages/2").json()["cached_explanations"]
    assert [m["mode"] for m in modes] == ["simple"]


def test_explain_errors(env, llm):
    client, *_ = env
    assert explain(client, mode="bad").status_code == 422
    assert explain(client, style_hint="bad").status_code == 422
    assert explain(client, book_id="nope").status_code == 404
    assert explain(client, page_num=9).status_code == 404
    llm.fail = True
    r = explain(client)
    assert r.status_code == 502 and len(r.json()["detail"]["errors"]) == 2


def test_ask_history_and_notes_not_sent(env, llm):
    client, _, storage, *_ = env
    storage.upsert_page_state("b1", 2, note_md="СЕКРЕТНАЯ ЗАМЕТКА")
    r = client.post("/api/v1/tutor/ask", json={"book_id": "b1", "page_num": 2, "question": "Что такое шаг?"})
    assert r.status_code == 200 and len(r.json()["history"]) == 1
    client.post("/api/v1/tutor/ask", json={"book_id": "b1", "page_num": 2, "question": "А ещё?"})
    history = client.get("/api/v1/books/b1/pages/2/qa").json()
    assert [h["question"] for h in history] == ["Что такое шаг?", "А ещё?"]
    assert all("СЕКРЕТНАЯ" not in call[0] for call in llm.calls)
    assert client.post("/api/v1/tutor/ask", json={"book_id": "b1", "page_num": 2,
                                                  "question": "   "}).status_code == 422


def test_compare_uses_server_text(env, llm):
    client, *_ = env
    items = [{"book_id": "b1", "page_num": 1}, {"book_id": "b2", "page_num": 2}]
    r = client.post("/api/v1/tutor/compare", json={"query": "спуск", "items": items})
    assert r.status_code == 200 and "Фрагменты" in r.json()["content"]
    assert "Page 1" in llm.calls[-1][0] and "Page 2" in llm.calls[-1][0]
    assert client.post("/api/v1/tutor/compare",
                       json={"query": "x", "items": items[:1]}).status_code == 422
    bad = [{"book_id": "nope", "page_num": 1}, items[0]]
    assert client.post("/api/v1/tutor/compare", json={"query": "x", "items": bad}).status_code == 404


def test_state_bookmarks_export(env, llm):
    client, *_ = env
    url = "/api/v1/books/b1/pages/2/state"
    assert client.put(url, json={"note_md": "заметка", "bookmarked": True}).json()["bookmarked"] is True
    assert client.put(url, json={"bookmarked": False}).json() == {
        "note_md": "заметка", "bookmarked": False, "updated_at": client.get(
            "/api/v1/books/b1/pages/2").json()["state"]["updated_at"]}
    client.put("/api/v1/books/b2/pages/1/state", json={"bookmarked": True})
    marked = client.get("/api/v1/bookmarks").json()
    assert [(m["book_id"], m["page_num"], m["book_title"]) for m in marked] == [
        ("b1", 2, "Градиенты"), ("b2", 1, "Deep Nets")]
    assert [m["book_id"] for m in client.get("/api/v1/bookmarks?book_id=b2").json()] == ["b2"]
    assert client.put("/api/v1/books/b1/pages/9/state", json={"bookmarked": True}).status_code == 404
    assert client.put("/api/v1/books/nope/pages/1/state", json={}).status_code == 404
    explain(client)
    md = client.get("/api/v1/books/b1/pages/2/export.md")
    assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
    assert "Моя заметка" in md.text and "Ответ 1" in md.text and "Page 2" in md.text
    assert 'filename="b1_p2.md"' in md.headers["content-disposition"]


def test_prefs_roundtrip_reset_and_validation(env):
    client, _, _, cache, _ = env
    default = client.get("/api/v1/prefs").json()
    assert default["theme"] == "dark" and default["default_mode"] == "simple"
    changed = {**default, "theme": "sepia", "font_size": 20, "split": "65/35", "focus_reading": True}
    assert client.put("/api/v1/prefs", json=changed).json()["theme"] == "sepia"
    assert json.loads((cache / "ui_prefs.json").read_text(encoding="utf-8"))["font_size"] == 20
    assert client.get("/api/v1/prefs").json()["split"] == "65/35"
    assert client.put("/api/v1/prefs", json={**default, "font_size": 40}).status_code == 422
    assert client.put("/api/v1/prefs", json={**default, "theme": "neon"}).status_code == 422
    assert client.delete("/api/v1/prefs").json() == default
    assert client.get("/api/v1/prefs").json() == default
    (cache / "ui_prefs.json").write_text("{не json", encoding="utf-8")
    assert client.get("/api/v1/prefs").json() == default


def test_learning_overview(env, tmp_path):
    client, _, _, cache, _ = env
    program = tmp_path / "program.json"
    app.dependency_overrides[api_v1.get_program_path] = lambda: program
    empty = client.get("/api/v1/learning/overview").json()
    assert empty["has_program"] is False and empty["lessons"] == []

    program.write_text(json.dumps({
        "version": "v1", "books": {"Б": ["abc", "Бурков"]},
        "lessons": [{"id": "l1", "group": "Неделя 1", "title": "День 1", "hours": 7,
                     "readings": [{"book": "Б", "from": 1, "to": 2, "kind": "основное"}],
                     "practice": "", "questions": [{"text": "q1"}, {"text": "q2"}]},
                    {"id": "l2", "group": "Неделя 1", "title": "День 2", "hours": 7,
                     "readings": [], "practice": "", "questions": []}]}), encoding="utf-8")
    no_progress = client.get("/api/v1/learning/overview").json()
    assert no_progress["has_program"] and not no_progress["has_progress"]
    assert all(lesson["progress"] is None for lesson in no_progress["lessons"])
    assert no_progress["lessons"][0]["readings"][0]["book_name"] == "Бурков"

    (cache / "progress.json").write_text(json.dumps({"lessons": {"l1": {
        "read": ["Б:1", "Б:2"], "grades": {"0": "верно", "1": "частично"}, "hours": 3.5,
        "practice_done": False}}}), encoding="utf-8")
    data = client.get("/api/v1/learning/overview").json()
    progress = data["lessons"][0]["progress"]
    assert (progress["read"], progress["pages"], progress["score"], progress["hours"]) == (2, 2, 75, 3.5)
    assert progress["verdict"] == "пройдено" and data["lessons"][1]["progress"] is None
    before = (cache / "progress.json").read_bytes()
    client.get("/api/v1/learning/overview")
    assert (cache / "progress.json").read_bytes() == before  # только чтение

    (cache / "progress.json").write_text("{битый", encoding="utf-8")
    assert client.get("/api/v1/learning/overview").status_code == 500


def test_stage2_does_not_modify_main_db(env, llm):
    client, main, *_ = env
    before = sha(main)
    explain(client)
    client.post("/api/v1/tutor/ask", json={"book_id": "b1", "page_num": 1, "question": "?"})
    client.put("/api/v1/books/b1/pages/1/state", json={"note_md": "x", "bookmarked": True})
    client.get("/api/v1/bookmarks")
    client.get("/api/v1/books/b1/pages/1/export.md")
    assert sha(main) == before
    assert not main.with_name(main.name + "-wal").exists()


REAL_ID = "Kofler_Michael,_Öggl_Bernd,_Springer AI Assisted Coding..2025_78b5025ae11e " + "x" * 40


def test_real_world_book_ids_and_cache_names(env):
    client, main, _, cache, _ = env
    import sqlite3
    from urllib.parse import quote
    pdf = main.parent / "real.pdf"
    make_pdf(pdf)
    conn = sqlite3.connect(main)
    conn.execute("INSERT INTO books (book_id, title, authors, language, pdf_path, status, "
                 "metadata_status, needs_review) VALUES (?,?,?,?,?,?,?,0)",
                 (REAL_ID, "Реальная", "A", "en", str(pdf), "indexed", "manual_confirmed"))
    conn.commit()
    conn.close()
    key = quote(REAL_ID, safe="")
    assert client.get(f"/api/v1/books/{key}/cover").status_code == 200
    assert client.get(f"/api/v1/books/{key}/pages/1").status_code == 200
    assert client.get(f"/api/v1/books/{key}/pages/1/pdf-page").status_code == 200
    name = api_v1.cache_name(REAL_ID)
    assert name.startswith("h_") and (cache / "covers_cache" / f"{name}.png").is_file()
    assert (cache / "page_renders_cache" / name / "p_1.png").is_file()
    assert api_v1.cache_name("b1") == "b1" and api_v1.cache_name("..") .startswith("h_")
    assert client.get("/api/v1/books/..%2F..%2Fx/cover").status_code == 404


def test_cached_explanation_never_calls_model(env, llm):
    client, *_ = env
    url = "/api/v1/books/b1/pages/2/explanations/simple"
    first = client.get(url)
    assert first.status_code == 200 and first.json() is None
    assert llm.calls == []
    explain(client)
    saved = client.get(url).json()
    assert saved["cached"] is True and saved["content"] == "Ответ 1" and len(llm.calls) == 1
    assert client.get(url + "?style=rigorous").json() is None
    assert client.get("/api/v1/books/b1/pages/2/explanations/bad").status_code == 422
    assert client.get("/api/v1/books/nope/pages/2/explanations/simple").status_code == 404


PROGRAM = {
    "version": "v1", "books": {"Б": ["abc", "Бурков"]},
    "lessons": [{"id": "l1", "group": "Неделя 1", "title": "День 1", "hours": 7,
                 "readings": [{"book": "Б", "from": 1, "to": 2, "kind": "основное"},
                              {"book": "Б", "from": 9, "to": 9, "kind": "дополнительное"}],
                 "practice": "Сделайте таблицу",
                 "questions": [{"text": "q1", "answer": "эталон 1", "pages": "Б 1", "note": "прим."},
                               {"text": "q2", "answer": ""}]}]}


@pytest.fixture
def lessons(env, tmp_path):
    client, _, _, cache, _ = env
    program = tmp_path / "program.json"
    program.write_text(json.dumps(PROGRAM), encoding="utf-8")
    app.dependency_overrides[api_v1.get_program_path] = lambda: program
    return client, cache, program


def test_lesson_detail_and_save(lessons):
    client, cache, _ = lessons
    detail = client.get("/api/v1/learning/lessons/l1").json()
    assert [q["reference"] for q in detail["questions"]] == ["эталон 1", ""]
    assert detail["questions"][0]["pages"] == "Б 1" and detail["state"]["answers"] == {}
    assert detail["lesson"]["progress"]["verdict"] == "в работе"
    assert not (cache / "progress.json").exists()  # чтение файлов не создаёт

    changed = client.put("/api/v1/learning/lessons/l1/state", json={
        "pages": {"Б:1": True, "Б:2": True}, "answers": {"0": "мой ответ", "1": "ещё"},
        "grades": {"0": "верно", "1": "частично"}, "hours": 3.5, "practice_done": True,
        "notes": "было сложно"})
    assert changed.status_code == 200
    body = changed.json()
    assert body["state"]["read"] == ["Б:1", "Б:2"] and body["state"]["answers"]["0"] == "мой ответ"
    progress = body["lesson"]["progress"]
    assert (progress["read"], progress["graded"], progress["score"], progress["hours"]) == (2, 2, 75, 3.5)
    assert progress["verdict"] == "пройдено"
    saved = json.loads((cache / "progress.json").read_text(encoding="utf-8"))["lessons"]["l1"]
    assert saved["notes"] == "было сложно" and saved["practice_done"] is True

    # снять отметку и оценку; остальное не меняется
    again = client.put("/api/v1/learning/lessons/l1/state",
                       json={"pages": {"Б:2": False}, "grades": {"1": None}}).json()["state"]
    assert again["read"] == ["Б:1"] and again["grades"] == {"0": "верно"}
    assert again["answers"]["1"] == "ещё" and again["hours"] == 3.5

    overview = client.get("/api/v1/learning/overview").json()
    assert overview["lessons"][0]["progress"]["read"] == 1


def test_lesson_state_validation(lessons):
    client, cache, _ = lessons
    url = "/api/v1/learning/lessons/l1/state"
    for body in ({"pages": {"Б:99": True}}, {"answers": {"5": "x"}}, {"grades": {"7": "верно"}},
                 {"grades": {"0": "отлично"}}, {"hours": -1}, {"hours": 101}, {"unknown": 1},
                 {"notes": "я" * 20001}):
        assert client.put(url, json=body).status_code == 422, body
    assert client.put("/api/v1/learning/lessons/zzz/state", json={}).status_code == 404
    assert client.get("/api/v1/learning/lessons/zzz").status_code == 404
    assert not (cache / "progress.json").exists()  # ошибочные запросы файл не создают

    (cache / "progress.json").write_text("{битый", encoding="utf-8")
    assert client.get("/api/v1/learning/lessons/l1").status_code == 500
    assert client.put(url, json={"hours": 1}).status_code == 500
    assert (cache / "progress.json").read_text(encoding="utf-8") == "{битый"  # не затёрт


def test_lesson_without_program_and_report(lessons):
    client, cache, program = lessons
    client.put("/api/v1/learning/lessons/l1/state",
               json={"answers": {"0": "мой ответ"}, "grades": {"0": "верно"}, "notes": "трудно"})
    text = client.get("/api/v1/learning/report").json()["text"]
    assert "День 1" in text and "мой ответ" in text and "трудно" in text
    program.unlink()
    assert client.get("/api/v1/learning/lessons/l1").status_code == 404
    assert client.get("/api/v1/learning/report").status_code == 404
