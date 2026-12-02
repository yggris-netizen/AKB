from akb.textclean import build_vocab, join_hyphenated


def test_ligatures_replaced():
    assert join_hyphenated("di\ufb00erence \ufb01rst") == "difference first"


def test_ligature_words_in_vocab():
    assert "different" in build_vocab("di\ufb00erent").words
