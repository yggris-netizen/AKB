"""Показатели качества извлечённого текста: мусор, смесь алфавитов, язык."""

from __future__ import annotations

import re

_GARBAGE = re.compile("[�-\x00-\x08\x0b\x0e-\x1f\x7f]")
_WORD = re.compile(r"[^\W\d_]+")
_CYR = re.compile("[Ѐ-ӿ]")
_LAT = re.compile("[A-Za-z]")


# Латинские буквы, внешне неотличимые от кириллических (и наоборот): типичная
# ошибка распознавания, из-за которой слово не находится поиском.
_LAT_TO_CYR = {
    "A": "А", "B": "В", "C": "С", "E": "Е", "H": "Н", "K": "К", "M": "М",
    "O": "О", "P": "Р", "T": "Т", "X": "Х", "Y": "У",
    "a": "а", "c": "с", "e": "е", "o": "о", "p": "р", "x": "х", "y": "у",
}
_CYR_TO_LAT = {cyr: lat for lat, cyr in _LAT_TO_CYR.items()}

MAX_TRACKED_WORDS = 50000  # предел числа различных слов-примеров в памяти


def suggest_fix(word: str) -> str | None:
    """Исправление слова со смесью алфавитов или None, если оно не сводится к омоглифам.

    Преобладает кириллица: латинские двойники заменяются кириллическими.
    Преобладает латиница: наоборот. Слово, где «чужая» буква не имеет двойника,
    не исправляется.
    """
    cyr = [c for c in word if _CYR.match(c)]
    lat = [c for c in word if _LAT.match(c)]
    if not cyr or not lat:
        return None
    if len(cyr) >= len(lat):
        if all(c in _LAT_TO_CYR for c in lat):
            return "".join(_LAT_TO_CYR.get(c, c) for c in word)
    elif all(c in _CYR_TO_LAT for c in cyr):
        return "".join(_CYR_TO_LAT.get(c, c) for c in word)
    return None


def text_stats(text: str, mixed_words=None, garbage_chars=None) -> dict:
    """Счётчики по тексту одной страницы (их можно складывать по книге).

    mixed_words и garbage_chars: необязательные collections.Counter, в которые
    копятся примеры слов со смесью алфавитов и «мусорных» знаков.
    """
    non_space = len("".join(text.split()))
    garbage_found = _GARBAGE.findall(text)
    if garbage_chars is not None:
        garbage_chars.update(garbage_found)
    cyr = len(_CYR.findall(text))
    lat = len(_LAT.findall(text))
    words = 0
    mixed = 0
    fixable = 0
    for word in _WORD.findall(text):
        if len(word) < 2:
            continue
        words += 1
        if _CYR.search(word) and _LAT.search(word):
            mixed += 1
            if suggest_fix(word) is not None:
                fixable += 1
            if mixed_words is not None and (word in mixed_words or len(mixed_words) < MAX_TRACKED_WORDS):
                mixed_words[word] += 1
    return {
        "chars": non_space,
        "garbage": len(garbage_found),
        "cyr": cyr,
        "lat": lat,
        "words": words,
        "mixed_words": mixed,
        "mixed_fixable": fixable,
    }


def garbage_ratio(garbage: int, chars: int) -> float:
    return garbage / chars if chars else 0.0


def mixed_per_10k(mixed_words: int, words: int) -> float:
    return mixed_words / words * 10000 if words else 0.0


def detect_language(cyr: int, lat: int) -> str:
    """ru / en / mixed / unknown по соотношению букв (подсчёт только кириллицы и ASCII-латиницы)."""
    letters = cyr + lat
    if letters < 200:
        return "unknown"
    share = cyr / letters
    if share >= 0.6:
        return "ru"
    if share <= 0.1:
        return "en"
    return "mixed"
