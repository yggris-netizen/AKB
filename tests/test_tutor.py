import hashlib
import io
import urllib.error
from contextlib import closing

import pytest

from akb import db, search
from akb import reader_service as rs
from akb.tutor import llm_cascade as lc
from akb.tutor.service import PROMPT_VERSION, TutorError, TutorService, clean_answer
from akb.tutor.storage import TutorStorage

PAGE = "Градиентный спуск сдвигает параметры против градиента функции потерь. " * 4


class FakePage:
    def __init__(self, text):
        self.text = text

    def get_text(self, _kind):
        return self.text


class FakeDoc:
    def __init__(self, _path):
        self.page_count = 3

    def __getitem__(self, i):
        return FakePage(["", PAGE + " ВТОРАЯ", PAGE + " ТРЕТЬЯ"][i])

    def get_toc(self):
        return []

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


class Model:
    def __init__(self, name, *replies, key=""):
        self.name, self.model, self.key = name, name + "-model", key
        self.replies, self.calls = list(replies), []

    def complete(self, system, user):
        self.calls.append((system, user))
        reply = self.replies.pop(0) if len(self.replies) > 1 else self.replies[0]
        if isinstance(reply, Exception):
            raise reply
        return reply


def cascade(cloud, local, **kw):
    kw.setdefault("sleep", lambda _s: None)
    return lc.CascadeLLMClient(cloud, local, **kw)


LIMIT = lc.ProviderError("HTTP 429", retryable=True)
DENIED = lc.ProviderError("HTTP 400: location secret-key-123 is not supported")


def test_cascade_order_and_fallbacks():
    first, second, local = Model("gemini", "A"), Model("groq", "B"), Model("ollama", "C")
    assert cascade([first, second], local).generate("s", "u").content == "A"
    assert not second.calls and not local.calls

    first = Model("gemini", LIMIT)
    waits = []
    result = cascade([first, second], local, sleep=waits.append).generate("s", "u")
    assert result.content == "B" and len(first.calls) == 3 and waits == [1.0, 2.0]
    assert result.skipped == ("gemini (gemini-model): HTTP 429",)

    result = cascade([Model("gemini", LIMIT), Model("groq", DENIED)], local).generate("s", "u")
    assert result.provider == "ollama" and result.content == "C"


def test_refusal_is_not_retried_and_key_is_hidden():
    first = Model("gemini", DENIED, key="secret-key-123")
    result = cascade([first], Model("ollama", "C")).generate("s", "u")
    assert len(first.calls) == 1
    assert "secret-key-123" not in result.skipped[0] and "***" in result.skipped[0]


def test_long_retry_after_moves_on_at_once():
    first = Model("gemini", lc.ProviderError("HTTP 429", True, wait=3600))
    cascade([first], Model("ollama", "C")).generate("s", "u")
    assert len(first.calls) == 1


def test_all_failed():
    down = lc.ProviderError("нет связи")
    with pytest.raises(lc.AllProvidersFailed) as failure:
        cascade([Model("gemini", ""), Model("groq", down)], Model("ollama", down)).generate("s", "u")
    assert len(failure.value.errors) == 3


def test_offline_and_local_only_skip_cloud():
    cloud, local = Model("gemini", "A"), Model("ollama", "C")
    assert cascade([cloud], local, offline_only=True).generate("s", "u").content == "C"
    assert cascade([cloud], local).generate("s", "u", local_only=True).content == "C"
    assert not cloud.calls


def test_from_env_providers_and_keys():
    env = {"AKB_GEMINI_API_KEY": "g", "AKB_GROQ_API_KEY": "q"}
    client = lc.CascadeLLMClient.from_env(env)
    assert [p.name for p in client.providers()] == ["gemini", "groq", "ollama"]
    assert client.cloud[0].model == "gemini-3.8-flash" and client.cloud[1].key == "q"
    off = lc.CascadeLLMClient.from_env({**env, "AKB_TUTOR_GEMINI_ENABLED": "false"})
    assert [p.name for p in off.providers()] == ["groq", "ollama"]
    offline = lc.CascadeLLMClient.from_env({**env, "AKB_TUTOR_OFFLINE_ONLY": "true"})
    assert [p.name for p in offline.providers()] == ["ollama"]
    foreign = lc.CascadeLLMClient.from_env(
        {"AKB_GROQ_API_KEY": "q", "AKB_TUTOR_SECONDARY_BASE_URL": "https://example.org/v1"})
    assert [p.name for p in foreign.providers()] == ["ollama"]  # чужой ключ не отправляем


def test_provider_requests_and_parsing():
    sent = []

    def gemini_post(url, headers, body, timeout):
        sent.append((url, headers, body))
        return {"candidates": [{"content": {"parts": [
            {"text": "мысль", "thought": True}, {"text": "Ответ"}]}, "finishReason": "STOP"}]}

    assert lc.GeminiProvider("gemini-3.8-flash", "k", 5, gemini_post).complete("s", "u") == "Ответ"
    assert "k" not in sent[0][0] and sent[0][1] == {"x-goog-api-key": "k"}

    def chat_post(url, headers, body, timeout):
        sent.append(body)
        return {"choices": [{"message": {"content": "Часть"}, "finish_reason": "length"}]}

    text = lc.OpenAICompatibleProvider(lc.SECONDARY_URL, "openai/gpt-oss-120b", "k", 5,
                                       chat_post).complete("s", "u")
    assert text.startswith("Часть") and "оборван" in text
    assert sent[1]["include_reasoning"] is False
    for provider in (lc.GeminiProvider("m", "k", 5, lambda *a: {}),
                     lc.OpenAICompatibleProvider(lc.SECONDARY_URL, "m", "k", 5, lambda *a: {})):
        with pytest.raises(lc.ProviderError):
            provider.complete("s", "u")


@pytest.mark.parametrize("failure, retryable", [
    (urllib.error.HTTPError("u", 503, "x", {}, io.BytesIO(b"busy")), True),
    (urllib.error.HTTPError("u", 403, "x", {}, io.BytesIO(b"no")), False),
    (TimeoutError(), True),
    (urllib.error.URLError("no network"), False),
])
def test_network_errors(monkeypatch, failure, retryable):
    def broken(*_a, **_k):
        raise failure

    monkeypatch.setattr(lc.urllib.request, "urlopen", broken)
    with pytest.raises(lc.ProviderError) as caught:
        lc.post_json("https://example.org", {}, {}, 1)
    assert caught.value.retryable is retryable


def test_clean_answer():
    raw = ("<think>черновик</think>Формула \\(x^2\\) [1] ![a](https://x/p.png) "
           "[сайт](https://x.org)\n```\nurl = 'https://keep'\n```")
    text = clean_answer(raw)
    assert "черновик" not in text and "$x^2$" in text and "[1]" in text
    assert "x.org" not in text and "p.png" not in text and "https://keep" in text
    assert clean_answer("хвост рассуждений</think> Итог") == "Итог"
    assert clean_answer("<think>обрыв") == ""


def test_storage(tmp_path):
    store = TutorStorage(tmp_path / "notes.sqlite3", tmp_path / "main.sqlite3")
    assert store.get_explanation("b", 1, "simple", "1") is None
    store.save_explanation("b", 1, "simple", "1", "p", "m", "старое")
    store.save_explanation("b", 1, "simple", "1", "p2", "m2", "новое")
    store.save_explanation("b", 1, "simple", "2", "p", "m", "версия 2")
    assert store.get_explanation("b", 1, "simple", "1")["content_md"] == "новое"
    assert store.get_explanation("b", 1, "simple", "2")["content_md"] == "версия 2"
    store.delete_explanation("b", 1, "simple", "1")
    assert store.get_explanation("b", 1, "simple", "1") is None
    store.add_qa("b", 1, "q1", "a1", "p", "m")
    store.add_qa("b", 1, "q2", "a2", "p", "m")
    assert [r["question"] for r in store.list_qa("b", 1)] == ["q1", "q2"]
    store.upsert_page_state("b", 1, note_md="заметка")
    store.upsert_page_state("b", 1, bookmarked=True)
    state = store.get_page_state("b", 1)
    assert state["note_md"] == "заметка" and state["bookmarked"] == 1
    store.upsert_page_state("c", 2, bookmarked=True)
    assert len(store.list_bookmarks()) == 2 and len(store.list_bookmarks("c")) == 1
    store.upsert_page_state("c", 2, bookmarked=False)
    assert len(store.list_bookmarks()) == 1
    with store._connect() as conn:
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    with pytest.raises(ValueError):
        TutorStorage(tmp_path / "main.sqlite3", tmp_path / "main.sqlite3")


@pytest.fixture
def env(tmp_path, monkeypatch):
    path = tmp_path / "kb.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", path)
    monkeypatch.setattr(search, "INCLUDE_UNREVIEWED", False)
    monkeypatch.setattr(search, "embed", lambda **_: (_ for _ in ()).throw(ConnectionError()))
    (tmp_path / "book.pdf").write_bytes(b"%PDF")
    with closing(db.connect()) as conn:
        db.upsert_book(conn, {"book_id": "b", "title": "Книга", "authors": [], "language": "ru",
                              "pdf_path": "book.pdf", "status": "indexed",
                              "metadata_status": "manual_confirmed"})
        db.insert_chunks(conn, [
            {"chunk_id": f"b:{n}", "book_id": "b", "page_start": n, "page_end": n,
             "text": f"градиент на странице {n} " + PAGE} for n in (2, 3)])
    reader = rs.ReaderService(path, tmp_path, open_pdf=FakeDoc)
    storage = TutorStorage(tmp_path / "learning" / "tutor_notes.sqlite3", path)
    return path, reader, storage


def make(env, *replies):
    model = Model("ollama", *replies)
    return TutorService(env[1], env[2], cascade([], model)), model


def test_explain_uses_cache(env):
    tutor, model = make(env, "первый", "второй")
    first = tutor.explain("b", 2, "simple")
    again = tutor.explain("b", 2, "simple")
    assert (first.content, first.cached, again.content, again.cached) == (
        "первый", False, "первый", True)
    assert len(model.calls) == 1 and "ВТОРАЯ" in model.calls[0][1]
    assert tutor.explain("b", 2, "simple", force_refresh=True).content == "второй"
    assert env[2].get_explanation("b", 2, "simple", PROMPT_VERSION)["content_md"] == "второй"
    tutor.explain("b", 2, "self_check")
    assert len(model.calls) == 3
    with pytest.raises(ValueError):
        tutor.explain("b", 2, "unknown")


def test_empty_page_and_failure_save_nothing(env):
    tutor, model = make(env, "x")
    with pytest.raises(TutorError):
        tutor.explain("b", 1, "simple")
    assert not model.calls
    tutor, _ = make(env, lc.ProviderError("нет связи"))
    with pytest.raises(lc.AllProvidersFailed):
        tutor.explain("b", 2, "simple")
    with pytest.raises(lc.AllProvidersFailed):
        tutor.ask_on_page("b", 2, "что это")
    assert env[2].get_explanation("b", 2, "simple", PROMPT_VERSION) is None
    assert env[2].list_qa("b", 2) == []


def test_question_context_history_and_compare(env):
    tutor, model = make(env, "ответ")
    answer = tutor.ask_on_page("b", 2, "что такое градиент")
    assert answer.pages == (2, 3) and "страницы: 2, 3" in answer.content
    assert "страница=3" in model.calls[0][1] and "градиент на странице 3" in model.calls[0][1]
    assert env[2].list_qa("b", 2)[0]["answer_md"] == answer.content
    with pytest.raises(TutorError):
        tutor.ask_on_page("b", 2, "  ")
    hits = env[1].search("градиент").hits
    compared = tutor.compare_sources("градиент", hits)
    assert "[1] Книга" in compared.content and "[2] Книга" in compared.content
    with pytest.raises(TutorError):
        tutor.compare_sources("градиент", hits[:1])


def test_tutor_does_not_change_main_database(env):
    digest = lambda: hashlib.sha256(env[0].read_bytes()).hexdigest()  # noqa: E731
    before = digest()
    tutor, _ = make(env, "ответ")
    tutor.explain("b", 2, "simple")
    tutor.ask_on_page("b", 2, "градиент")
    tutor.compare_sources("градиент", env[1].search("градиент").hits)
    env[2].upsert_page_state("b", 2, note_md="n", bookmarked=True)
    assert digest() == before
    with closing(db.connect_readonly(env[0])) as conn:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master")}
    assert not tables & {"page_explanations", "page_qa_history", "page_notes"}


def test_marked_pages_and_export(env):
    from akb.tutor.export import page_summary

    tutor, _ = make(env, "разбор страницы")
    store = env[2]
    assert store.list_marked() == []
    store.upsert_page_state("b", 2, note_md="   ")
    assert store.list_marked() == []
    store.upsert_page_state("b", 2, note_md="моя мысль")
    store.upsert_page_state("b", 3, bookmarked=True)
    assert [r["page_num"] for r in store.list_marked()] == [2, 3]
    store.save_explanation("b", 2, "simple", "1", "p", "m", "старый разбор")
    tutor.explain("b", 2, "simple", force_refresh=True)
    tutor.ask_on_page("b", 2, "что\nэто")
    text = page_summary(env[1].page("b", 2), store)
    for part in ("# Книга, стр. 2", "моя мысль", "разбор страницы", "### что это", "ВТОРАЯ"):
        assert part in text
    empty = page_summary(env[1].page("b", 3), store)
    assert "Моя заметка" not in empty and "Разбор репетитора" not in empty


def test_notes_are_never_sent_to_model(env):
    tutor, model = make(env, "ответ")
    env[2].upsert_page_state("b", 2, note_md="ЛИЧНАЯ-ЗАМЕТКА")
    tutor.explain("b", 2, "simple")
    tutor.ask_on_page("b", 2, "градиент")
    tutor.compare_sources("градиент", env[1].search("градиент").hits)
    assert not any("ЛИЧНАЯ-ЗАМЕТКА" in system + user for system, user in model.calls)
    assert "Вне книги:" in model.calls[0][0]


def test_book_id_by_sha(env):
    from akb import db as database

    with closing(database.connect()) as conn:
        conn.execute("UPDATE books SET sha256='abc123' WHERE book_id='b'")
        conn.commit()
    assert env[1].book_id_by_sha("abc") == "b"
    assert env[1].book_id_by_sha("zzz") is None
