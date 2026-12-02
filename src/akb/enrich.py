import json
import re
from ollama import chat
from .config import CHAT_MODEL
from .models import BookMeta

PROMPT = """Ты библиотечный каталогизатор.
Извлеки метаданные учебника только из предоставленного текста.
Не придумывай данные.
Если поле не найдено, используй null или пустой список.
Оцени уверенность от 0 до 1 (число от 0.0 до 1.0, НЕ проценты).
Для важных полей укажи НЕ БОЛЕЕ 3 номеров страниц-доказательств.
Верни JSON строго по схеме.

ТЕКСТ:
{content}
"""

# Попытки: (символов текста, лимит ответа). При temperature=0 повтор должен отличаться.
ATTEMPTS = ((6000, 2048), (3000, 3072))
# ~6000 символов кириллицы ≈ 3600 токенов плюс ответ: контекста 4096 не хватает.
NUM_CTX = 8192


def _clamp_confidence(data: dict) -> None:
    """Если модель вернула confidence в процентах — приводим к 0..1."""
    if not isinstance(data, dict) or "confidence" not in data:
        return
    val = data["confidence"]
    if not isinstance(val, (int, float)):
        return
    if val > 1:
        val = val / 100.0
    data["confidence"] = max(0.0, min(1.0, float(val)))


def _ask(content: str, num_predict: int):
    kwargs = dict(
        model=CHAT_MODEL,
        messages=[{"role": "user", "content": PROMPT.format(content=content)}],
        format=BookMeta.model_json_schema(),
        options={"temperature": 0, "num_predict": num_predict, "num_ctx": NUM_CTX},
    )
    try:
        # без рассуждений: у deepseek-r1 они расходуют лимит ответа
        return chat(think=False, **kwargs)
    except Exception as e:  # старый клиент или модель без параметра think
        if "think" not in str(e).lower():
            raise
        return chat(**kwargs)


def _parse(text: str) -> BookMeta:
    text = re.sub(r"(?s)<think>.*?</think>", "", text or "")
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("в ответе нет JSON")
    data = json.loads(text[start:end + 1])
    _clamp_confidence(data)
    return BookMeta.model_validate(data)


def enrich_book(book_id: str, markdown: str) -> BookMeta:
    for attempt, (limit, num_predict) in enumerate(ATTEMPTS, 1):
        response = None
        try:
            response = _ask(markdown[:limit], num_predict)
            return _parse(response.message.content)
        except Exception as e:  # noqa: BLE001
            message = getattr(response, "message", None)
            print(f"  [WARN] enrich {book_id}, попытка {attempt}: {str(e)[:200]} "
                  f"(done_reason={getattr(response, 'done_reason', None)}, "
                  f"ответ={len(getattr(message, 'content', None) or '')}, "
                  f"рассуждения={len(getattr(message, 'thinking', None) or '')})")

    print("  [INFO] Возвращаю заглушку с пометкой needs_review=True")
    return BookMeta(
        title="Неизвестно (ошибка парсинга)",
        authors=[],
        year=None,
        language="unknown",
        topics=[],
        level="unknown",
        book_type="unknown",
        confidence=0.0,
        evidence_pages=[],
        needs_review=True,
    )