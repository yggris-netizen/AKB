"""Голосовые ответы: распознавание речи на этом компьютере (faster-whisper).

Запись никуда не отправляется и на диск этим модулем не сохраняется.
Интернет нужен только для первой загрузки модели в data/models/whisper.
"""
from __future__ import annotations

import io
from functools import lru_cache
from importlib.util import find_spec

MODELS = {"base": "быстрее, менее точно", "small": "рекомендуется",
          "medium": "точнее, заметно медленнее"}
DEFAULT_MODEL = "small"


def installed() -> bool:
    return find_spec("faster_whisper") is not None


@lru_cache(maxsize=1)
def load_model(name: str, root: str):
    from faster_whisper import WhisperModel

    options = {"device": "cpu", "compute_type": "int8", "download_root": root}
    try:
        # Уже скачанная модель открывается без сети.
        return WhisperModel(name, local_files_only=True, **options)
    except Exception:  # noqa: BLE001 - модели ещё нет на диске
        return WhisperModel(name, **options)


def transcribe(audio: bytes, name: str, root: str, language: str | None = "ru",
               loader=load_model) -> str:
    if not audio:
        return ""
    model = loader(name, root)
    segments, _ = model.transcribe(io.BytesIO(audio), language=language, vad_filter=True)
    return " ".join(s.text.strip() for s in segments if s.text.strip())
