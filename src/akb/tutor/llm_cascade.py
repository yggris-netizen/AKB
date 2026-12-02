"""Очередь моделей: Gemini → OpenAI-совместимый сервис (Groq) → локальная Ollama.

Отказ, лимит, отсутствие сети или пустой ответ переводят запрос к следующей модели.
Ключи берутся из переменных окружения и в сообщения и журнал не попадают.
"""
from __future__ import annotations

import http.client
import json
import logging
import os
import socket
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field

from ..config import CHAT_MODEL, OLLAMA_URL

log = logging.getLogger(__name__)

GEMINI_URL = "https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent"
SECONDARY_URL = "https://api.groq.com/openai/v1/chat/completions"
RETRY_CODES = (429, 502, 503, 504)
MAX_WAIT = 10.0
CUT_NOTE = "\n\n*Ответ оборван по ограничению длины.*"


class ProviderError(Exception):
    def __init__(self, message: str, retryable: bool = False, wait: float | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.wait = wait


class AllProvidersFailed(Exception):
    def __init__(self, errors: list[str]):
        self.errors = errors
        super().__init__("; ".join(errors) or "нет настроенных моделей")


@dataclass(frozen=True)
class LLMResult:
    content: str
    provider: str
    model_name: str
    latency_ms: int
    skipped: tuple[str, ...] = field(default_factory=tuple)


def _flag(env: dict, name: str, default: bool) -> bool:
    value = (env.get(name) or "").strip().lower()
    return default if not value else value in ("1", "true", "yes", "да")


def _number(env: dict, name: str, default: float) -> float:
    try:
        return float(env.get(name) or default)
    except ValueError:
        log.warning("Переменная %s не число, взято %s", name, default)
        return default


def post_json(url: str, headers: dict, body: dict, timeout: float) -> dict:
    request = urllib.request.Request(
        url, data=json.dumps(body).encode("utf-8"), method="POST",
        headers={"Content-Type": "application/json", "User-Agent": "akb/0.1", **headers})
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        detail = " ".join(error.read().decode("utf-8", "replace").split())[:300]
        try:
            wait = float(error.headers.get("retry-after"))
        except (TypeError, ValueError, AttributeError):
            wait = None
        raise ProviderError(f"HTTP {error.code}: {detail}", error.code in RETRY_CODES, wait) from None
    except (socket.timeout, TimeoutError):
        raise ProviderError("истекло время ожидания", True) from None
    except urllib.error.URLError as error:
        timed_out = isinstance(error.reason, (socket.timeout, TimeoutError))
        raise ProviderError(f"нет связи: {error.reason}", timed_out) from None
    except (OSError, ValueError, http.client.HTTPException) as error:
        raise ProviderError(f"сбой обмена: {type(error).__name__}: {error}") from None


class GeminiProvider:
    name = "gemini"

    def __init__(self, model: str, key: str, timeout: float, post=post_json):
        self.model, self.key, self.timeout, self._post = model, key, timeout, post

    def complete(self, system: str, user: str) -> str:
        config: dict = {"maxOutputTokens": 8192}
        if self.model.startswith("gemini-3"):
            config["thinkingConfig"] = {"thinkingLevel": "low"}
        data = self._post(
            GEMINI_URL.format(model=self.model), {"x-goog-api-key": self.key},
            {"systemInstruction": {"parts": [{"text": system}]},
             "contents": [{"role": "user", "parts": [{"text": user}]}],
             "generationConfig": config}, self.timeout)
        try:
            candidate = data["candidates"][0]
            text = "".join(p.get("text", "") for p in candidate["content"]["parts"]
                           if not p.get("thought"))
        except (KeyError, IndexError, TypeError):
            raise ProviderError(f"ответ без текста: {json.dumps(data, ensure_ascii=False)[:200]}") from None
        if candidate.get("finishReason") == "MAX_TOKENS" and text.strip():
            text += CUT_NOTE
        return text


class OpenAICompatibleProvider:
    def __init__(self, url: str, model: str, key: str, timeout: float, post=post_json):
        self.url, self.model, self.key, self.timeout, self._post = url, model, key, timeout, post
        self.name = "groq" if "groq.com" in url else "openai-compatible"

    def complete(self, system: str, user: str) -> str:
        body = {"model": self.model, "temperature": 0.2,
                "messages": [{"role": "system", "content": system},
                             {"role": "user", "content": user}]}
        if "gpt-oss" in self.model:
            body.update(reasoning_effort="low", include_reasoning=False,
                        max_completion_tokens=2500)
        else:
            body["max_tokens"] = 2500
        data = self._post(self.url, {"Authorization": f"Bearer {self.key}"}, body, self.timeout)
        try:
            choice = data["choices"][0]
            text = choice["message"].get("content") or ""
        except (KeyError, IndexError, TypeError, AttributeError):
            raise ProviderError(f"ответ без текста: {json.dumps(data, ensure_ascii=False)[:200]}") from None
        if choice.get("finish_reason") == "length" and text.strip():
            text += CUT_NOTE
        return text


class OllamaProvider:
    name = "ollama"

    def __init__(self, model: str, url: str = OLLAMA_URL, timeout: float = 600,
                 num_ctx: int = 8192, client=None):
        self.model, self.url, self.timeout, self.num_ctx = model, url, timeout, num_ctx
        self._client = client

    def complete(self, system: str, user: str) -> str:
        try:
            if self._client is None:
                from ollama import Client

                self._client = Client(host=self.url, timeout=self.timeout)
            response = self._client.chat(
                model=self.model,
                messages=[{"role": "system", "content": system},
                          {"role": "user", "content": user}],
                options={"temperature": 0.1, "num_ctx": self.num_ctx})
            return response["message"]["content"] or ""
        except Exception as error:  # noqa: BLE001 - любая причина идёт в диагностику
            raise ProviderError(f"{type(error).__name__}: {str(error)[:200]}") from None


class CascadeLLMClient:
    def __init__(self, cloud: list, local, retries: int = 2, offline_only: bool = False,
                 sleep=time.sleep):
        self.cloud, self.local = cloud, local
        self.retries, self.offline_only, self._sleep = retries, offline_only, sleep

    @classmethod
    def from_env(cls, env: dict | None = None) -> "CascadeLLMClient":
        env = dict(os.environ if env is None else env)
        get = lambda name, default="": (env.get(name) or "").strip() or default  # noqa: E731
        timeout = _number(env, "AKB_TUTOR_TIMEOUT", 60)
        cloud: list = []
        gemini_key = get("AKB_GEMINI_API_KEY")
        if gemini_key and _flag(env, "AKB_TUTOR_GEMINI_ENABLED", True):
            cloud.append(GeminiProvider(
                get("AKB_TUTOR_GEMINI_MODEL", "gemini-3.8-flash"), gemini_key, timeout))
        url = get("AKB_TUTOR_SECONDARY_BASE_URL", SECONDARY_URL)
        key = get("AKB_TUTOR_SECONDARY_API_KEY")
        if not key:  # общий ключ берём только для своего сервиса
            key = get("AKB_GROQ_API_KEY") if "groq.com" in url else (
                get("AKB_XAI_API_KEY") if "x.ai" in url else "")
        if key and _flag(env, "AKB_TUTOR_SECONDARY_ENABLED", True):
            cloud.append(OpenAICompatibleProvider(
                url, get("AKB_TUTOR_SECONDARY_MODEL", "openai/gpt-oss-120b"), key, timeout))
        local = OllamaProvider(
            get("AKB_TUTOR_LOCAL_MODEL", CHAT_MODEL), get("AKB_OLLAMA_URL", OLLAMA_URL),
            _number(env, "AKB_TUTOR_LOCAL_TIMEOUT", 600))
        return cls(cloud, local, int(_number(env, "AKB_TUTOR_RETRIES", 2)),
                   _flag(env, "AKB_TUTOR_OFFLINE_ONLY", False))

    def providers(self, local_only: bool = False) -> list:
        cloud = [] if (local_only or self.offline_only) else self.cloud
        return [*cloud, *([self.local] if self.local else [])]

    def generate(self, system: str, user: str, local_only: bool = False,
                 clean=str.strip) -> LLMResult:
        failures: list[str] = []
        for provider in self.providers(local_only):
            key = getattr(provider, "key", "")
            for attempt in range(self.retries + 1):
                started = time.monotonic()
                try:
                    text = clean(provider.complete(system, user) or "")
                    if not text:
                        raise ProviderError("пустой ответ")
                    return LLMResult(text, provider.name, provider.model,
                                     int((time.monotonic() - started) * 1000), tuple(failures))
                except ProviderError as error:
                    message = str(error).replace(key, "***") if key else str(error)
                    wait = error.wait if error.wait is not None else 2.0 ** attempt
                    if error.retryable and attempt < self.retries and wait <= MAX_WAIT:
                        self._sleep(wait)
                        continue
                    failures.append(f"{provider.name} ({provider.model}): {message}")
                    log.warning("Модель недоступна: %s", failures[-1])
                    break
        raise AllProvidersFailed(failures)
