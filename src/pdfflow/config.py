"""Настройки конвейера: значения по умолчанию и переопределение через PDFFLOW_*."""

from __future__ import annotations

import os
from dataclasses import dataclass, fields, replace
from pathlib import Path


@dataclass(frozen=True)
class Config:
    # Где лежат задачи: <work_dir>/jobs/<job_id>/
    work_dir: Path = Path("pdfflow_work")
    # Как материализовать исходный файл в папке задачи: link (жёсткая ссылка, при
    # невозможности копия) или copy.
    copy_source: str = "link"
    # Сколько страниц анализировать (0 = все; иначе равномерная выборка).
    max_pages: int = 0

    # JSON-снимок известных книг проекта для сверки дубликатов (None = сверка выключена).
    known_books_file: Path | None = None
    # Названия считаются совпавшими при сходстве слов не ниже этого значения (0..1).
    title_match_ratio: float = 0.7
    # Допустимое расхождение числа страниц при поиске дубликата (доля).
    pages_tolerance: float = 0.05

    # Распознавание сканов (этап ocr). Скрипт по умолчанию scripts/ocr_scan_pdf.py проекта;
    # ocr_python пусто = тот же интерпретатор; ocr_jobs 0 = значение по умолчанию скрипта.
    # Распознавание выключено по умолчанию: оно долгое и нагружает процессор.
    ocr_enabled: bool = False
    # Минимальное разрешение страниц-картинок для распознавания, dpi (0 = не проверять).
    ocr_min_dpi: int = 150
    ocr_script: Path | None = None
    ocr_python: str = ""
    ocr_lang: str = "rus+eng"
    ocr_jobs: int = 0
    tessdata_prefix: Path | None = None
    # Распознавать смешанные файлы без отдельного решения владельца.
    ocr_mixed: bool = False

    # Страница считается «с текстом», если в ней не меньше стольких знаков.
    min_chars_per_page: int = 50
    # Изображение занимает не меньше этой доли страницы -> «страница-картинка».
    image_page_ratio: float = 0.8
    # Класс «scan»: доля страниц с текстом ниже порога.
    scan_text_ratio: float = 0.3
    # Класс «mixed»: доля страниц с текстом ниже порога или доля страниц-картинок
    # без текста не ниже порога.
    mixed_text_ratio: float = 0.6
    mixed_image_ratio: float = 0.1
    # Флаг «много пустых страниц».
    sparse_flag_ratio: float = 0.2
    # Доля «мусорных» знаков: предупреждение и тяжёлый случай.
    garbage_warn: float = 0.01
    garbage_bad: float = 0.20
    # Слов со смесью кириллицы и латиницы на 10 000 слов.
    mixed_script_warn_per_10k: float = 5.0
    # Меньше страниц: вероятно, не книга.
    few_pages: int = 10
    # Границы вердикта по баллу: ok / review / poor.
    ok_score: int = 80
    review_score: int = 50
    # Блокировка задачи считается устаревшей через столько минут.
    lock_ttl_minutes: int = 180

    @classmethod
    def from_env(cls, **overrides) -> "Config":
        """Читает PDFFLOW_<ИМЯ_ПОЛЯ> из окружения; overrides важнее окружения."""
        base = cls()
        values = {}
        for f in fields(cls):
            raw = os.environ.get("PDFFLOW_" + f.name.upper())
            if raw is None or raw == "":
                continue
            default = getattr(base, f.name)
            if default is None:  # необязательные пути (known_books_file)
                values[f.name] = Path(raw)
            elif isinstance(default, Path):
                values[f.name] = Path(raw)
            elif isinstance(default, bool):
                values[f.name] = raw.strip().lower() in ("1", "true", "yes", "on")
            elif isinstance(default, int):
                values[f.name] = int(raw)
            elif isinstance(default, float):
                values[f.name] = float(raw)
            else:
                values[f.name] = raw
        values.update({k: v for k, v in overrides.items() if v is not None})
        if "work_dir" in values:
            values["work_dir"] = Path(values["work_dir"])
        for name in ("known_books_file", "ocr_script", "tessdata_prefix"):
            if values.get(name) is not None:
                values[name] = Path(values[name])
        return replace(base, **values)
