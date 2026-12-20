import json
from datetime import date
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from akb import api_builder, golden_gen, program_builder, programs
from akb.golden_gen import GenerationError, LlmReply
from akb.program_builder import BuildError
from akb.usage import DailyBudget


def toc(level, title, page):
    return SimpleNamespace(level=level, title=title, page=page)


TOCS = {
    "b-one": [toc(1, "Введение", 5), toc(1, "Требования", 20), toc(2, "Сбор требований", 24),
              toc(2, "Анализ требований", 30), toc(1, "Моделирование", 60)],
    "b-two": [toc(1, "Данные", 10), toc(1, "Интеграции", 50)],
    "b-none": [],
}


class Reader:
    def __init__(self, hits=None, fail=False):
        self.hits, self.fail = hits or {}, fail

    def books(self):
        return [SimpleNamespace(book_id=k, title=f"Книга {k}", authors="Автор") for k in TOCS]

    def toc(self, book_id):
        return TOCS[book_id]

    def search(self, query, language=None, book_id=None, exclude_toc_and_index=True, top_k=5):
        if self.fail:
            raise RuntimeError("поиск недоступен")
        return SimpleNamespace(hits=[SimpleNamespace(page_num=p) for p in self.hits.get(book_id, [])])


def reply(lessons):
    return lambda prompt, cloud: LlmReply(json.dumps({"lessons": lessons}, ensure_ascii=False), "groq", True)


LESSON = {"title": "Сбор требований", "hours": 6, "main": [{"book": "b1", "sections": [2]}], "extra": [],
          "practice": "Описать 5 требований", "questions": ["Что такое требование?", "Чем отличаются виды?", "Зачем?", "Лишний"]}


def run(lessons, reader=None, ids=("b-one", "b-two"), **kw):
    return program_builder.build("Системный анализ", "beginner", 4, ids, reader or Reader(), reply(lessons), True,
                                 date(2026, 12, 7), **kw)


def test_ranges_come_from_toc_not_from_model():
    out = run([LESSON])
    lesson = out["program"]["lessons"][0]
    assert lesson["readings"][0] == {"book": "b1", "from": 24, "to": 29, "kind": "основное"}
    assert lesson["id"] == "l01" and lesson["hours"] == 6.0 and len(lesson["questions"]) == 3
    assert lesson["questions"][0]["answer"] == "" and out["program"]["status"] == "draft"
    assert out["program"]["books"]["b1"] == ["", "Книга b-one", "b-one"]


def test_unknown_book_and_section_are_dropped_with_warning():
    bad = dict(LESSON, main=[{"book": "zzz", "sections": [0]}, {"book": "b1", "sections": [99, 2]}])
    out = run([bad])
    assert [r["from"] for r in out["program"]["lessons"][0]["readings"]] == [24]
    assert any("неизвестная книга" in w for w in out["warnings"]) and any("#99" in w for w in out["warnings"])


def test_search_fills_main_when_model_chose_nothing():
    lesson = dict(LESSON, main=[{"book": "b1", "sections": [99]}])
    out = run([lesson], Reader(hits={"b-one": [31]}))
    readings = out["program"]["lessons"][0]["readings"]
    assert readings == [{"book": "b1", "from": 30, "to": 59, "kind": "основное"}] and out["summary"]["from_search"] == 1


def test_search_adds_one_extra_section():
    out = run([LESSON], Reader(hits={"b-two": [12]}))
    kinds = [(r["book"], r["kind"]) for r in out["program"]["lessons"][0]["readings"]]
    assert kinds == [("b1", "основное"), ("b2", "дополнительное")]


def test_lesson_without_any_reading_is_skipped_and_all_empty_fails():
    empty = dict(LESSON, main=[])
    out = run([LESSON, empty])
    assert len(out["program"]["lessons"]) == 1 and any("пропущен" in w for w in out["warnings"])
    with pytest.raises(BuildError):
        run([empty])


def test_search_failure_is_warning_only():
    out = run([LESSON], Reader(fail=True))
    assert len(out["program"]["lessons"]) == 1 and any("поиск" in w for w in out["warnings"])


def test_input_validation():
    with pytest.raises(BuildError):
        program_builder.build("ab", "beginner", 4, ["b-one"], Reader(), reply([]), True)
    with pytest.raises(BuildError):
        program_builder.build("Тема тест", "beginner", 1, ["b-one"], Reader(), reply([]), True)
    with pytest.raises(BuildError) as missing:
        program_builder.build("Тема тест", "beginner", 4, ["nope"], Reader(), reply([]), True)
    assert missing.value.status == 404
    with pytest.raises(BuildError):
        program_builder.build("Тема тест", "beginner", 4, ["b-none"], Reader(), reply([]), True)


def test_bad_model_answers():
    with pytest.raises(GenerationError):
        program_builder.build("Тема тест", "beginner", 4, ["b-one"], Reader(),
                              lambda p, c: LlmReply("нет json", "groq", True), True)
    with pytest.raises(GenerationError):
        program_builder.build("Тема тест", "beginner", 4, ["b-one"], Reader(),
                              lambda p, c: LlmReply('{"lessons": []}', "groq", True), True)


def test_cut_answer_is_salvaged():
    full = json.dumps({"lessons": [LESSON, dict(LESSON, title="Второй урок")]}, ensure_ascii=False)
    cut = full[: full.index('"Второй урок"') + 10]
    out = program_builder.build("Тема тест", "beginner", 4, ["b-one"], Reader(),
                                lambda p, c: LlmReply(cut, "groq", True), True)
    assert len(out["program"]["lessons"]) == 1


def test_prompt_lists_toc_with_indexes():
    sections = program_builder.load_sections(Reader(), "b-one")
    prompt = program_builder.build_prompt("Тема", "beginner", 4, [{"code": "b1", "title": "Книга", "sections": sections}])
    assert "#2 L2 Сбор требований, с. 24" in prompt and "JSON" in prompt


def test_validate_rejects_broken_programs():
    good = run([LESSON])["program"]
    program_builder.validate(good)
    for mutate in (lambda p: p.update(lessons=[]), lambda p: p["lessons"][0]["readings"][0].update(book="x"),
                   lambda p: p["lessons"][0]["readings"][0].update(to=1), lambda p: p.update(books={}),
                   lambda p: p["lessons"][0].update(id="Bad Id")):
        broken = json.loads(json.dumps(good))
        mutate(broken)
        with pytest.raises(BuildError):
            program_builder.validate(broken)


@pytest.fixture
def api(tmp_path):
    store = programs.ProgramStore(tmp_path / "learning", tmp_path / "program.json")
    budget = DailyBudget(tmp_path / "u.json", 1)
    app = FastAPI()
    app.include_router(api_builder.build_router(lambda: Reader(), lambda: reply([LESSON]), lambda: budget, lambda: store))
    return TestClient(app), store, budget


def test_api_preview_then_save(api):
    client, store, budget = api
    body = {"topic": "Системный анализ", "lessons": 4, "book_ids": ["b-one", "b-two"]}
    preview = client.post("/program-builder/preview", json=body).json()
    assert preview["summary"]["lessons"] == 1 and preview["cloud"] is True and budget.used() == 1
    assert store.list()[-1].id == "ai_ml"  # предпросмотр ничего не сохраняет
    saved = client.post("/program-builder/save", json={"program_id": "system_analysis", "title": "Системный анализ",
                                                       "program": preview["program"]})
    assert saved.status_code == 200 and saved.json()["status"] == "draft"
    assert [p.id for p in store.list()] == ["ai_ml", "system_analysis"]
    again = client.post("/program-builder/save", json={"program_id": "system_analysis", "title": "X",
                                                       "program": preview["program"]})
    assert again.status_code == 409


def test_api_save_rejects_bad_program_and_id(api):
    client, store, _ = api
    assert client.post("/program-builder/save", json={"program_id": "ok", "title": "T", "program": {"x": 1}}).status_code == 422
    assert client.post("/program-builder/save", json={"program_id": "../x", "title": "T", "program": {"x": 1}}).status_code == 422
    assert client.post("/program-builder/preview", json={"topic": "ab", "book_ids": ["b-one"]}).status_code == 422
    assert client.post("/program-builder/preview", json={"topic": "тема тест", "book_ids": []}).status_code == 422


def test_overlapping_sections_are_merged():
    lesson = dict(LESSON, hours=10, main=[{"book": "b1", "sections": [1, 2, 3]}])
    readings = run([lesson])["program"]["lessons"][0]["readings"]
    assert readings == [{"book": "b1", "from": 20, "to": 59, "kind": "основное"}]


def test_reading_is_trimmed_to_page_budget():
    lesson = dict(LESSON, hours=1, main=[{"book": "b1", "sections": [0, 1, 4]}])
    out = run([lesson])
    readings = out["program"]["lessons"][0]["readings"]
    assert sum(r["to"] - r["from"] + 1 for r in readings) == 8 and any("сокращено" in w for w in out["warnings"])


def test_same_extra_section_is_not_repeated_across_lessons():
    second = dict(LESSON, title="Второй урок", main=[{"book": "b1", "sections": [4]}])
    out = run([LESSON, second], Reader(hits={"b-two": [12]}))
    extras = [r for l in out["program"]["lessons"] for r in l["readings"] if r["kind"] == "дополнительное"]
    assert len(extras) == 1


def test_book_without_toc_is_read_from_search_page():
    out = program_builder.build("Системный анализ", "beginner", 4, ["b-one", "b-none"], Reader(hits={"b-none": [40]}),
                                reply([LESSON]), True, date(2026, 12, 7))
    extras = [r for r in out["program"]["lessons"][0]["readings"] if r["kind"] == "дополнительное"]
    assert extras == [{"book": "b2", "from": 40, "to": 45, "kind": "дополнительное"}]


def test_section_numbers_are_removed_from_texts():
    assert program_builder.clean_text("Создать модель, используя рекомендации из раздела 36.", 300) == "Создать модель, используя рекомендации."
    assert program_builder.clean_text("Сравнить методы из раздела #58 и свои", 300) == "Сравнить методы и свои"
    lesson = dict(LESSON, practice="Практика по разделу 12", questions=["Что в разделе 5?", "Второй", "Третий"])
    out = run([lesson])["program"]["lessons"][0]
    assert out["practice"] == "Практика" and out["questions"][0]["text"] == "Что?"


class EnReader(Reader):
    """Книга без оглавления на английском: находится только английским запросом."""
    def __init__(self, hits=None):
        super().__init__(hits)
        self.queries = []

    def books(self):
        return [SimpleNamespace(book_id=k, title=("Head First Analysis" if k == "b-none" else f"Книга {k}"), authors="")
                for k in TOCS]

    def search(self, query, language=None, book_id=None, exclude_toc_and_index=True, top_k=5):
        self.queries.append((book_id, query))
        if book_id == "b-none" and query != "requirements gathering":
            return SimpleNamespace(hits=[])
        return super().search(query, language, book_id, exclude_toc_and_index, top_k)


def test_book_without_toc_wins_extra_slot_with_english_query():
    lesson = dict(LESSON, search=["сбор требований", "requirements gathering"])
    reader = EnReader(hits={"b-two": [12], "b-none": [40]})
    out = program_builder.build("Системный анализ", "beginner", 4, ["b-one", "b-two", "b-none"], reader,
                                reply([lesson]), True, date(2026, 12, 7))
    extras = [(r["book"], r["from"]) for r in out["program"]["lessons"][0]["readings"] if r["kind"] == "дополнительное"]
    assert extras == [("b3", 40), ("b2", 10)]
    assert reader.queries[[b for b, _ in reader.queries].index("b-none")] == ("b-none", "requirements gathering")
    assert not any("не попала" in w for w in out["warnings"])


def test_prompt_marks_book_without_toc_and_asks_search_phrases():
    prompt = program_builder.build_prompt("Тема", "beginner", 4, [{"code": "b2", "title": "Head First", "sections": []}])
    assert "оглавления нет" in prompt and '"search"' in prompt


def test_unused_book_is_reported():
    out = run([LESSON], ids=("b-one", "b-none"))
    assert any("не попала" in w and "b-none" in w for w in out["warnings"])


def test_no_toc_pages_not_repeated_across_lessons():
    second = dict(LESSON, title="Второй урок", main=[{"book": "b1", "sections": [4]}])
    out = run([LESSON, second], Reader(hits={"b-none": [40]}), ids=("b-one", "b-none"))
    extras = [r for l in out["program"]["lessons"] for r in l["readings"] if r["book"] == "b2"]
    assert len(extras) == 1
