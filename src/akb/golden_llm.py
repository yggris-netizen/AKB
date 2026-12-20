"""Подключение очереди моделей (Gemini → Groq → Ollama) к составлению списков литературы."""
from __future__ import annotations

from .golden_gen import GenerationError, LlmReply
from .tutor.llm_cascade import AllProvidersFailed

SYSTEM_PROGRAM = ("Ты методист учебных программ. Строишь план обучения только по переданным книгам и их "
                  "оглавлениям, ничего не выдумывай. Отвечай только JSON.")
SYSTEM = ("Ты помощник по подбору учебной литературы. Называй только реально существующие книги и "
          "стандарты. Если не уверен в существовании книги, не включай её. Отвечай только JSON.")
LOCAL_NAMES = ("ollama",)


def make(cascade, system: str | None = None):
    """Возвращает функцию llm(prompt, allow_cloud) -> LlmReply поверх очереди моделей."""
    system = system or SYSTEM

    def call(prompt: str, allow_cloud: bool) -> LlmReply:
        try:
            result = cascade.generate(system, prompt, local_only=not allow_cloud)
        except AllProvidersFailed as error:
            detail = "; ".join(error.errors)[:400] or "нет настроенных моделей"
            raise GenerationError(f"Модели не ответили: {detail}", 502) from None
        return LlmReply(result.content, result.provider, result.provider not in LOCAL_NAMES)

    return call
