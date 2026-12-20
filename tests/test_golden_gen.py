import json
import urllib.error
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from akb import api_golden, booksearch, golden, golden_gen
from akb.golden_gen import GenerationError, LlmReply
from akb.usage import DailyBudget

BOOKS = [{"title": "Designing Data-Intensive Applications", "original_title": "Designing Data-Intensive Applications",
          "authors": ["Martin Kleppmann"], "year": 2017, "language": "en", "role": "core", "topic": "Данные",
          "why": "Основа"},
         {"title": "Выдуманная книга о системном анализе", "original_title": "The Invented Book of Analysis",
          "authors": ["Ivan Nobody"], "year": 2020, "language": "ru", "role": "deepening", "topic": "Тема", "why": "?"}]


def reply(books=None, text=None):
    return LlmReply(text if text is not None else "```json\n" + json.dumps({"books": books or BOOKS}, ensure_ascii=False) + "\n```",
                    "groq", True)


def fake_fetch(url):
    if "openlibrary.org" in url and ("Kleppmann" in url or "author=" not in url) and "Designing" in url:
        return {"docs": [{"key": "/works/OL1W", "title": "Designing Data-Intensive Applications: The Big Ideas",
                          "author_name": ["Martin Kleppmann"], "first_publish_year": 2017}]}
    if "openlibrary.org" in url:
        return {"docs": []}
    return {"message": {"items": []}}


def reader(*books):
    return SimpleNamespace(books=lambda: list(books))


def base_book(book_id, title, authors=""):
    return SimpleNamespace(book_id=book_id, title=title, authors=authors, language="ru", quality_status="")


# ---------------------------------------------------------------- сверка с каталогом

def test_verify_confirmed_weak_not_found():
    ok = booksearch.verify(["Designing Data-Intensive Applications"], ["Martin Kleppmann"], fake_fetch)
    assert ok.check == "confirmed" and ok.source == "Open Library" and ok.source_url.endswith("/works/OL1W")
    weak = booksearch.verify(["Designing Data-Intensive Applications"], ["Somebody Else"], fake_fetch)
    assert weak.check == "weak"
    assert booksearch.verify(["Totally Invented Title"], ["Ivan Nobody"], fake_fetch).check == "not_found"


def test_verify_network_failure_is_not_not_found():
    def broken(url):
        raise urllib.error.URLError("offline")
    verdict = booksearch.verify(["Anything"], ["A B"], broken)
    assert verdict.check == "unchecked"


def test_verify_one_source_down_is_not_unchecked():
    def half(url):
        if "openlibrary" in url:
            raise TimeoutError()
        return {"message": {"items": [{"title": ["Software Requirements"], "author": [{"given": "Karl", "family": "Wiegers"}],
                                       "issued": {"date-parts": [[2013]]}, "DOI": "10.1/x"}]}}
    verdict = booksearch.verify(["Software Requirements"], ["Karl Wiegers"], half)
    assert verdict.check == "confirmed" and verdict.source == "Crossref" and verdict.found_year == 2013


def test_title_and_author_matching():
    assert booksearch.title_matches("Domain-Driven Design", "Domain-driven design: tackling complexity")
    assert not booksearch.title_matches("Domain-Driven Design", "Cooking for beginners")
    assert booksearch.authors_match(["Eric Evans"], ["Evans, Eric"])
    assert not booksearch.authors_match(["Eric Evans"], ["Martin Fowler"])


# ---------------------------------------------------------------- разбор ответа

def test_parse_reply_drops_bad_and_duplicates():
    books = BOOKS + [dict(BOOKS[0]), {"title": "Без автора", "authors": [], "role": "core"},
                     {"title": "Чужая роль", "authors": ["A B"], "role": "boss"}, "мусор"]
    items, dropped = golden_gen.parse_reply(reply(books).text, 10, 2026)
    assert len(items) == 2 and dropped == 4
    assert items[0]["id"] == "designing-data-intensive-applicat" or items[0]["id"].startswith("designing")


def test_parse_reply_year_sanity_and_format_errors():
    items, _ = golden_gen.parse_reply(json.dumps({"books": [dict(BOOKS[0], year=1850)]}), 5, 2026)
    assert items[0]["year"] is None
    with pytest.raises(GenerationError):
        golden_gen.parse_reply("просто текст", 5, 2026)
    with pytest.raises(GenerationError):
        golden_gen.parse_reply('{"books": 5}', 5, 2026)
    with pytest.raises(GenerationError):
        golden_gen.parse_reply('{"books": [', 5, 2026)


def test_parse_reply_salvages_cut_answer():
    full = json.dumps({"books": BOOKS}, ensure_ascii=False)
    cut = full[: full.index('{"title": "Выдуманная') + 25] + "\n\n*Ответ оборван по ограничению длины.*"
    items, _ = golden_gen.parse_reply(cut, 10, 2026)
    assert [i["original_title"] for i in items] == ["Designing Data-Intensive Applications"]


def test_parse_reply_respects_limit():
    many = [dict(BOOKS[0], original_title=f"Book number {n}", title=f"Book number {n}") for n in range(8)]
    assert len(golden_gen.parse_reply(json.dumps({"books": many}), 3, 2026)[0]) == 3


# ---------------------------------------------------------------- генерация

def test_generate_flags_invented_and_finds_base():
    base = [base_book("b1", "Высоконагруженные приложения Designing Data-Intensive Applications")]
    out = golden_gen.generate("Системный анализ", "beginner", 10, base, lambda prompt, cloud: reply(), True,
                              fake_fetch, date(2026, 12, 6))
    by_title = {e["original_title"]: e for e in out["entries"]}
    assert by_title["Designing Data-Intensive Applications"]["check"] == "confirmed"
    assert by_title["Designing Data-Intensive Applications"]["in_base"] is True
    assert by_title["The Invented Book of Analysis"]["check"] == "not_found"
    assert out["summary"]["confirmed"] == 1 and out["summary"]["not_found"] == 1 and out["cloud"] is True


def test_generate_validates_input():
    for topic, level, count in [("ab", "beginner", 10), ("тема", "expert", 10), ("тема", "beginner", 2), ("тема", "beginner", 99)]:
        with pytest.raises(GenerationError):
            golden_gen.generate(topic, level, count, [], lambda p, c: reply(), True, fake_fetch)


def test_prompt_forbids_isbn_and_demands_json():
    prompt = golden_gen.build_prompt("Тема", "beginner", 7)
    assert "ISBN" in prompt and "JSON" in prompt and "7" in prompt


# ---------------------------------------------------------------- лимит

def test_daily_budget(tmp_path):
    day = {"d": date(2026, 12, 6)}
    budget = DailyBudget(tmp_path / "u.json", 2, today=lambda: day["d"])
    assert budget.left() == 2
    budget.spend()
    budget.spend()
    assert budget.left() == 0 and budget.used() == 2
    day["d"] = date(2026, 12, 7)
    assert budget.left() == 2


def test_budget_broken_file_counts_as_zero(tmp_path):
    path = tmp_path / "u.json"
    path.write_text("{ не json", encoding="utf-8")
    assert DailyBudget(path, 3).left() == 3


# ---------------------------------------------------------------- API

@pytest.fixture
def api(tmp_path, monkeypatch):
    monkeypatch.setattr(booksearch, "http_json", fake_fetch)
    monkeypatch.setattr(golden_gen.generate, "__defaults__", (fake_fetch, None))
    folder = tmp_path / "golden"
    calls = []

    def llm(prompt, allow_cloud):
        calls.append(allow_cloud)
        return LlmReply(reply().text, "groq" if allow_cloud else "local", allow_cloud)

    budget = DailyBudget(tmp_path / "usage.json", 1)
    app = FastAPI()
    app.include_router(api_golden.build_router(lambda: reader(), lambda: folder, lambda: llm, lambda: budget))
    return TestClient(app), folder, calls, budget


def test_api_generate_spends_budget_then_goes_local(api):
    client, _, calls, budget = api
    first = client.post("/golden/generate", json={"topic": "Системный анализ", "count": 8}).json()
    assert first["cloud"] is True and first["cloud_left"] == 0 and calls == [True]
    second = client.post("/golden/generate", json={"topic": "Системный анализ", "count": 8}).json()
    assert second["cloud"] is False and calls == [True, False] and budget.used() == 1
    assert client.get("/golden/usage").json() == {"limit": 1, "used": 1, "left": 0}


def test_api_generate_errors(api):
    client, *_ = api
    assert client.post("/golden/generate", json={"topic": "ab"}).status_code == 422
    assert client.post("/golden/generate", json={"topic": "тема", "level": "x"}).status_code == 422
    assert client.post("/golden/generate", json={"topic": "тема", "extra": 1}).status_code == 422


def test_api_llm_garbage_is_502_and_costs_nothing(tmp_path, monkeypatch):
    monkeypatch.setattr(golden_gen.generate, "__defaults__", (fake_fetch, None))
    budget = DailyBudget(tmp_path / "u.json", 5)
    app = FastAPI()
    app.include_router(api_golden.build_router(lambda: reader(), lambda: tmp_path, lambda: (lambda p, c: LlmReply("нет json", "groq", True)), lambda: budget))
    response = TestClient(app).post("/golden/generate", json={"topic": "тема тест"})
    assert response.status_code == 502 and budget.used() == 0


def test_api_save_draft_roundtrip(api):
    client, folder, *_ = api
    generated = client.post("/golden/generate", json={"topic": "Системный анализ"}).json()
    chosen = [e for e in generated["entries"] if e["check"] == "confirmed"]
    saved = client.post("/golden/drafts", json={"topic": "Системный анализ", "level": "beginner", "provider": "groq",
                                                "entries": chosen})
    assert saved.status_code == 200
    body = saved.json()
    assert body["id"].startswith("gen-") and body["status"] == "draft" and body["entries"][0]["check"] == "confirmed"
    assert (folder / f"{body['id']}.json").is_file()
    again = client.post("/golden/drafts", json={"topic": "Системный анализ", "entries": chosen}).json()
    assert again["id"] != body["id"]
    assert len(client.get("/golden").json()) == 2


def test_api_save_rejects_empty_and_bad_role(api):
    client, *_ = api
    assert client.post("/golden/drafts", json={"topic": "тема тест", "entries": []}).status_code == 422
    bad = {"id": "a", "title": "T", "role": "boss"}
    assert client.post("/golden/drafts", json={"topic": "тема тест", "entries": [bad]}).status_code == 500
