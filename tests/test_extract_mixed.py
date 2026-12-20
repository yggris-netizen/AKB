from akb.extract import _assess_quality, _mixed_word_ratio


def test_cyrillic_lookalike_junk_is_not_clean():
    junk = "HeMpOHHble CeTИ O6y4aOTCA npaBИnbHO ИcKycCTBO " * 300
    result = _assess_quality(junk, 1)
    assert result["mixed_ratio"] > 0.5
    assert result["is_clean"] is False


def test_normal_russian_and_english_text_is_clean():
    ru = "Нейронные сети обучаются на данных и находят закономерности. " * 300
    en = "Neural networks learn patterns from data and generalise well. " * 300
    for text in (ru, en, ru + en):
        result = _assess_quality(text, 1)
        assert result["mixed_ratio"] == 0.0
        assert result["is_clean"] is True


def test_mixed_word_ratio_empty_text():
    assert _mixed_word_ratio("") == 0.0
