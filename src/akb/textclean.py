"""N4: склейка переносов слов на границе строк. Применяется при чанкинге;
book.md не меняется. Словарь строится из самой книги."""
from __future__ import annotations

import re
import unicodedata

SOFT = "­"
_L = r"[^\W\d_]"
_SOFT_RE = re.compile(SOFT + r"[ \t]*\n?[ \t]*")
_WRAP_RE = re.compile(rf"({_L}+)-[ \t]*\n[ \t]*({_L}+)")
_TOKEN = re.compile(rf"{_L}{{3,}}")
_HYPH_INLINE = re.compile(rf"({_L}+-{_L}+)")
_LIG_RE = re.compile("[\ufb00-\ufb06]")
PARTICLES = {"то", "либо", "нибудь", "таки", "ка", "де", "с", "тка"}


def normalize_ligatures(s: str) -> str:
    return _LIG_RE.sub(lambda m: unicodedata.normalize("NFKC", m.group()), s)


def _n(s: str) -> str:
    return s.lower().replace("ё", "е")


def _alpha(w: str) -> str:
    return "cyr" if re.match(r"[А-Яа-яЁё]", w) else "lat" if re.match(r"[A-Za-z]", w) else "oth"


class Vocab:
    def __init__(self, words: set[str], hyphenated: set[str]):
        self.words, self.hyphenated = words, hyphenated


def build_vocab(markdown: str) -> Vocab:
    text = _SOFT_RE.sub("", re.sub(r"<!-- PAGE \d+ -->", " ", markdown))
    text = _WRAP_RE.sub(" ", normalize_ligatures(text))  # места переноса в словарь не попадают
    words = {_n(w) for w in _TOKEN.findall(text)}
    hyph = {_n(h) for h in _HYPH_INLINE.findall(text)}
    return Vocab(words, hyph)


def join_hyphenated(text: str, vocab: Vocab | None = None) -> str:
    text = normalize_ligatures(_SOFT_RE.sub("", text))
    vocab = vocab or build_vocab(text)

    def repl(m: re.Match) -> str:
        left, right = m.group(1), m.group(2)
        keep = f"{left}-{right}"
        if _alpha(left) != _alpha(right):
            return keep
        if right[0].isupper() or right.isupper() and len(right) > 1:
            return keep
        if _n(right) in PARTICLES:
            return keep
        joined = _n(left + right)
        if joined in vocab.words:
            return left + right
        if _n(keep) in vocab.hyphenated:
            return keep
        if len(left) <= 2:
            return keep
        return left + right

    return _WRAP_RE.sub(repl, text)
