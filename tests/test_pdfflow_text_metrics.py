from collections import Counter

from pdfflow.text_metrics import detect_language, garbage_ratio, mixed_per_10k, suggest_fix, text_stats

# Первая буква кириллическая (U+041A), остальные латинские: так выглядит
# поломанное имя автора в базе
MIXED_WORD = "Кlepplmann"


def test_mixed_script_word_detected():
    stats = text_stats(f"Автор книги {MIXED_WORD} и обычное слово book")
    assert stats["mixed_words"] == 1
    assert stats["words"] >= 5


def test_pure_words_are_not_mixed():
    stats = text_stats("Обычный русский текст и plain English text")
    assert stats["mixed_words"] == 0


def test_single_letters_ignored():
    stats = text_stats("a б x в")
    assert stats["words"] == 0
    assert stats["mixed_words"] == 0


def test_garbage_counts_replacement_and_private_use():
    stats = text_stats("abc��def ghi")
    assert stats["garbage"] == 3
    assert garbage_ratio(stats["garbage"], stats["chars"]) > 0.2


def test_clean_text_has_no_garbage():
    stats = text_stats("Clean line.\nAnother clean line.\tWith a tab.")
    assert stats["garbage"] == 0


def test_ratios_handle_zero():
    assert garbage_ratio(0, 0) == 0.0
    assert mixed_per_10k(0, 0) == 0.0
    assert mixed_per_10k(5, 1000) == 50.0


def test_language_detection():
    assert detect_language(900, 100) == "ru"
    assert detect_language(10, 990) == "en"
    assert detect_language(400, 600) == "mixed"
    assert detect_language(50, 50) == "unknown"


def test_suggest_fix_cyrillic_dominant_word():
    # «прoграмма» с латинской o внутри кириллического слова
    broken = "\u043f\u0440o\u0433\u0440\u0430\u043c\u043c\u0430"
    fixed = "\u043f\u0440\u043e\u0433\u0440\u0430\u043c\u043c\u0430"
    assert suggest_fix(broken) == fixed


def test_suggest_fix_latin_dominant_word():
    assert suggest_fix(MIXED_WORD) == "Klepplmann"


def test_suggest_fix_refuses_non_homoglyphs():
    # латинская «g» не имеет кириллического двойника
    assert suggest_fix("\u043f\u0440\u0438g") is None
    assert suggest_fix("plain") is None
    assert suggest_fix("\u043e\u0431\u044b\u0447\u043d\u043e") is None


def test_samples_are_collected_when_counters_given():
    mixed, garbage = Counter(), Counter()
    broken = "\u043f\u0440o\u0433\u0440\u0430\u043c\u043c\u0430"
    stats = text_stats(f"{broken} {broken} {MIXED_WORD} text\ue001\ufffd", mixed, garbage)
    assert mixed[broken] == 2 and mixed[MIXED_WORD] == 1
    assert garbage["\ue001"] == 1 and garbage["\ufffd"] == 1
    assert stats["mixed_words"] == 3
    assert stats["mixed_fixable"] == 3
