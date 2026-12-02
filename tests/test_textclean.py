from akb.textclean import join_hyphenated, build_vocab
from akb.chunking import make_chunks


def j(t, ctx=""):
    return join_hyphenated(t, build_vocab(ctx + " " + t))


def test_soft_hyphen():
    assert j("работа си­\nстемы") == "работа системы"
    assert j("ab­cd") == "abcd"


def test_plain_wrap():
    assert j("мно-\nго слов") == "много слов"
    assert j("инфор-\nмация") == "информация"


def test_short_left_in_vocab_joins():
    assert j("на-\nчать", ctx="можно начать работу") == "начать"


def test_short_left_unknown_keeps():
    assert j("по-\nрусски") == "по-русски"
    assert j("из-\nза") == "из-за"


def test_particles_keep():
    assert j("кто-\nто") == "кто-то"
    assert j("что-\nнибудь") == "что-нибудь"
    assert j("как-\nлибо") == "как-либо"
    assert j("всё-\nтаки") == "всё-таки"


def test_case_digit_alphabet_keep():
    assert j("обуче-\nНие") == "обуче-Ние"
    assert j("Python-\nскрипт") == "Python-скрипт"
    assert "тест-\n2" in j("тест-\n2")


def test_book_hyphenated_form_kept():
    assert j("и интернет-\nмагазин", ctx="наш интернет-магазин") == "и интернет-магазин"


def test_idempotent():
    s = "мно-\nго и си­\nстемы"
    assert j(j(s)) == j(s)


def test_chunking_cleans_but_not_across_pages():
    md = "<!-- PAGE 1 -->\n\nконец стра-\nницы мно-\n<!-- PAGE 2 -->\n\nго слов"
    ch = make_chunks("b", md)
    assert "страницы" in ch[0].text and ch[0].page_start == 1
    assert "мно-" in ch[0].text          # через границу страницы не склеиваем
    raw = make_chunks("b", md, clean=False)
    assert "стра-\nницы" in raw[0].text
