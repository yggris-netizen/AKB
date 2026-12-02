from akb.metacheck import verify_metadata
from akb.models import BookMeta


def meta(**kw):
    base = dict(title="Понимание SQL", authors=["Мартин Грубер"], year=1993,
                language="ru", confidence=0.95)
    base.update(kw)
    return BookMeta(**base)


RU = ("<!-- PAGE 1 -->\n\nМартин Грубер\n\nПонимание SQL\n\nМосква 1993\n\n"
      + "Эта книга учит работать с базами данных на языке запросов. " * 20)


def test_good_ru():
    assert verify_metadata(meta(), RU) == ("auto_confirmed", [])


def test_high_confidence_is_not_enough():
    s, r = verify_metadata(meta(title="Совсем другое название", confidence=1.0), RU)
    assert s == "needs_review" and any(x.startswith("title_not_in_text") for x in r)


def test_latin_title_in_russian_book():
    s, r = verify_metadata(meta(title="Data Science from Scratch",
                                authors=["Joel Grus"]), RU + " Data Science from Scratch Joel Grus")
    assert s == "needs_review"
    assert "title_latin_in_russian_book" in r and "authors_latin_in_russian_book" in r


def test_placeholder():
    assert verify_metadata(meta(title="Неизвестно (ошибка парсинга)"), RU) == ("needs_review", ["title_placeholder"])


def test_year_missing_and_not_in_text():
    assert "year_missing" in verify_metadata(meta(year=None), RU)[1]
    assert any(x.startswith("year_not_in_text") for x in verify_metadata(meta(year=2005), RU)[1])


def test_no_authors():
    assert "authors_missing" in verify_metadata(meta(authors=[]), RU)[1]


def test_language_mismatch():
    assert any(x.startswith("language_mismatch") for x in verify_metadata(meta(language="en"), RU)[1])


def test_good_en():
    en = ("<!-- PAGE 1 -->\n\nAI Systems Performance Engineering\n\nChris Fregly\n\n2026\n\n"
          + "This book explains how to optimize systems for training. " * 20)
    m = BookMeta(title="AI Systems Performance Engineering", authors=["Chris Fregly"],
                 year=2026, language="en", confidence=0.9)
    assert verify_metadata(m, en) == ("auto_confirmed", [])


FILLER = "Обычный текст введения без названия. " * 20


def book(*pages):
    return "".join(f"<!-- PAGE {i} -->\n\n{p}\n\n" for i, p in enumerate(pages, 1))


def reasons_for(*pages, title="Понимание SQL"):
    return verify_metadata(meta(title=title), book(*pages))[1]


TITLE_PAGE = "Мартин Грубер\n\nПонимание\nSQL\n\nМосква 1993"


def test_title_split_by_lines_passes():
    assert reasons_for(TITLE_PAGE, FILLER) == []


def test_scattered_words_rejected():
    page = "Мартин Грубер 1993. Понимание приходит не сразу. " + FILLER + " Потом изучают SQL."
    assert "title_not_on_title_pages" in reasons_for(page)


def test_title_only_deep_in_book_rejected():
    pages = ["Мартин Грубер 1993"] + [FILLER] * 5 + ["Понимание SQL"]
    assert "title_not_on_title_pages" in reasons_for(*pages)


def test_title_only_in_contents_rejected():
    toc = "Оглавление\n\nПрименение нейронных алгоритмов ........ 5"
    r = reasons_for(TITLE_PAGE, toc, title="Применение нейронных алгоритмов")
    assert "title_not_on_title_pages" in r


def test_empty_pages_do_not_count():
    assert reasons_for("", "", "", "", "", TITLE_PAGE) == []


AD_PAGE = 'Учебный курс "Применение нейронных алгоритмов". http://www.example.org'


def test_title_from_advertisement_rejected():
    r = reasons_for(AD_PAGE, TITLE_PAGE, title="Применение нейронных алгоритмов")
    assert r == ["title_page_without_author_or_year"]


def test_real_title_passes_after_advertisement():
    assert reasons_for(AD_PAGE, TITLE_PAGE) == []

