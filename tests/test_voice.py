from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from akb import api_v1, voice
from akb.api import app

URL = "/api/v1/voice/transcribe"


class FakeModel:
    def __init__(self):
        self.calls = []

    def transcribe(self, audio, language=None, vad_filter=False):
        self.calls.append((audio.read(), language))
        return [SimpleNamespace(text=" градиентный "), SimpleNamespace(text="спуск")], None


@pytest.fixture
def env(tmp_path, monkeypatch):
    monkeypatch.delenv("AKB_API_TOKEN", raising=False)
    model, loaded = FakeModel(), []
    monkeypatch.setattr(voice, "installed", lambda: True)
    monkeypatch.setattr(voice, "load_model",
                        lambda name, root: loaded.append((name, root)) or model)
    app.dependency_overrides[api_v1.get_voice_root] = lambda: tmp_path
    yield TestClient(app, client=("127.0.0.1", 50000)), model, loaded, tmp_path
    app.dependency_overrides.clear()


def test_transcribe_passes_audio_model_and_language(env):
    client, model, loaded, root = env
    response = client.post(f"{URL}?model=base&language=en", content=b"audio")
    assert response.json() == {"text": "градиентный спуск"}
    assert loaded == [("base", str(root))]
    assert model.calls == [(b"audio", "en")]
    client.post(f"{URL}?language=auto", content=b"x")
    assert model.calls[-1] == (b"x", None)
    assert list(root.iterdir()) == []  # запись на диск не сохраняется


def test_transcribe_rejects_bad_requests(env, monkeypatch):
    client, model, *_ = env
    assert client.post(URL, content=b"").status_code == 422
    assert client.post(f"{URL}?model=large", content=b"a").status_code == 422
    assert client.post(f"{URL}?language=de", content=b"a").status_code == 422
    monkeypatch.setattr(api_v1, "AUDIO_LIMIT", 4)
    assert client.post(URL, content=b"12345").status_code == 413
    assert model.calls == []


def test_transcribe_errors(env, monkeypatch):
    client, model, *_ = env

    def broken(*args, **kwargs):
        raise ValueError("bad audio")

    monkeypatch.setattr(model, "transcribe", broken)
    assert client.post(URL, content=b"a").status_code == 422
    monkeypatch.setattr(voice, "load_model", broken)
    assert client.post(URL, content=b"a").status_code == 503
    monkeypatch.setattr(voice, "installed", lambda: False)
    assert client.get("/api/v1/voice").json() == {"installed": False}
    assert client.post(URL, content=b"a").status_code == 503


def test_voice_is_local_only_and_prefs(env):
    remote = TestClient(app, client=("10.0.0.5", 50000))
    assert remote.post(URL, content=b"a").status_code == 403
    prefs = api_v1.UiPrefs()
    assert (prefs.voice_model, prefs.voice_language) == ("small", "ru")
