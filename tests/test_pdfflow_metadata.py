"""Тесты извлечения метаданных (этап metadata). PDF создаются на лету."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import pytest

try:
    import pymupdf
except ImportError:
    import fitz as pymupdf

from pdfflow.config import Config
from pdfflow.jobs import JobStore
from pdfflow.metadata_extract import (
    _choose_candidate,
    _clean_line,
    _looks_like_title,
    find_biblio_title,
    _name_lines,
    _pick_isbn,
    _title_line_ok,
    OVERRIDE_NAME,
    detect_language_text,
    effective_metadata,
    extract_metadata,
    find_edition,
    find_isbns,
    find_year,
    isbn_valid,
)
from pdfflow.pipeline import run_job

BODY = ("Models are trained by minimizing an error function over many examples. "
        "Each pass adjusts the parameters a little. ") * 6
ISBN13 = "9783161484100"  # 978-3-16-148410-0
ISBN10 = "0306406152"  # 0-306-40615-2


def _book(path: Path, title="Machine Learning Basics", author="John Smith", pages=14, meta=None,
          front_extra="Copyright © 2019 Acme Press\nISBN 978-3-16-148410-0\nSecond Edition") -> Path:
    doc = pymupdf.open()
    first = doc.new_page()
    first.insert_text((72, 120), title, fontsize=30)
    if author:
        first.insert_text((72, 180), author, fontsize=14)
    second = doc.new_page()
    y = 100
    for line in front_extra.splitlines():
        second.insert_text((72, y), line, fontsize=10)
        y += 16
    for _ in range(pages - 2):
        doc.new_page().insert_textbox(pymupdf.Rect(40, 40, 555, 800), BODY, fontsize=10)
    if meta:
        doc.set_metadata(meta)
    doc.save(path)
    doc.close()
    return path


def test_isbn_checksums():
    assert isbn_valid(ISBN13) and isbn_valid(ISBN10)
    assert not isbn_valid("9783161484101") and not isbn_valid("0306406153")
    assert not isbn_valid("1234567890123") and not isbn_valid("12345")


def test_find_isbns_labeled_bare_and_multiple():
    text = "ISBN 978-3-16-148410-0 (vol. 1)\nISBN-10: 0-306-40615-2\nrandom 9783161484101 number"
    found = dict(find_isbns(text))
    assert found[ISBN13] is True and found[ISBN10] is True
    assert "9783161484101" not in found
    bare = find_isbns("printed 978 3 16 148410 0 somewhere")
    assert bare == [(ISBN13, False)]


def test_year_prefers_copyright_line_and_ignores_future():
    assert find_year("© 2021 Pearson\nПерепечатка 1999")["value"] == 2021
    assert find_year("Издание 2018 года")["value"] == 2018
    assert find_year("© 2999 nobody")["value"] is None
    assert find_year("nothing here")["value"] is None


def test_edition_detection():
    assert "Second" in find_edition("the Second Edition of")["value"]
    assert find_edition("4-е издание, переработанное")["value"].startswith("4")
    assert find_edition("Printed in 2021")["value"] is None


def test_language_from_letters():
    ru = "Это учебник по машинному обучению. " * 20
    en = "This is a book about machine learning. " * 20
    assert detect_language_text(ru)["value"] == "ru"
    assert detect_language_text(en)["value"] == "en"
    assert detect_language_text("abc")["value"] is None


def test_extract_from_title_page_and_copyright_page(tmp_path):
    result = extract_metadata(_book(tmp_path / "b.pdf"))
    f = result["fields"]
    assert f["title"]["value"] == "Machine Learning Basics" and f["title"]["source"] == "title_page"
    assert f["authors"]["value"] == "John Smith" and f["authors"]["confidence"] == "low"
    assert f["isbn"]["value"] == ISBN13 and f["isbn"]["confidence"] == "high"
    assert f["year"]["value"] == 2019 and "Second" in f["edition"]["value"]
    assert f["language"]["value"] == "en"
    assert result["needs_review"] is True and "title:medium" in result["review_reasons"]


def test_pdf_meta_confirms_title_and_author(tmp_path):
    pdf = _book(tmp_path / "b.pdf", meta={"title": "Machine Learning Basics", "author": "John Smith"})
    f = extract_metadata(pdf)["fields"]
    assert f["title"]["confidence"] == "high" and f["title"]["source"] == "pdf_meta+title_page"
    assert f["authors"]["confidence"] == "high"


def test_junk_pdf_meta_is_ignored(tmp_path):
    pdf = _book(tmp_path / "b.pdf", meta={"title": "Microsoft Word - doc1.docx", "author": "admin"})
    f = extract_metadata(pdf)["fields"]
    assert f["title"]["source"] == "title_page" and f["authors"]["source"] == "title_page"


def test_conflicting_meta_title_is_kept_with_alternative(tmp_path):
    pdf = _book(tmp_path / "b.pdf", meta={"title": "Completely Different Cookbook"})
    result = extract_metadata(pdf)
    assert result["fields"]["title"]["value"] == "Completely Different Cookbook"
    assert result["fields"]["title"]["confidence"] == "medium"
    assert result["title_alternatives"] == ["Machine Learning Basics"]


def test_two_labeled_isbns_make_alternatives_and_review(tmp_path):
    extra = "ISBN 978-3-16-148410-0\nISBN 0-306-40615-2"
    result = extract_metadata(_book(tmp_path / "b.pdf", front_extra=extra))
    assert result["fields"]["isbn"]["value"] == ISBN13 and result["fields"]["isbn"]["confidence"] == "medium"
    assert result["isbn_alternatives"] == [ISBN10] and "isbn:multiple" in result["review_reasons"]


def test_nothing_is_invented(tmp_path):
    result = extract_metadata(_book(tmp_path / "b.pdf", author=None, front_extra="no data here"))
    f = result["fields"]
    assert f["isbn"]["value"] is None and f["year"]["value"] is None and f["edition"]["value"] is None
    assert f["authors"]["value"] is None and "authors:none" in result["review_reasons"]


def test_image_only_pdf_reports_no_text(tmp_path):
    doc = pymupdf.open()
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 100, 140))
    pix.set_rect(pix.irect, (240, 240, 240))
    for _ in range(3):
        doc.new_page().insert_image(pymupdf.Rect(0, 0, 595, 842), pixmap=pix)
    path = tmp_path / "scan.pdf"
    doc.save(path)
    doc.close()
    result = extract_metadata(path)
    assert "text:none" in result["review_reasons"] and result["fields"]["language"]["value"] is None


def test_unreadable_file_does_not_raise(tmp_path):
    bad = tmp_path / "bad.pdf"
    bad.write_bytes(b"not a pdf")
    result = extract_metadata(bad)
    assert result["needs_review"] is True and result["review_reasons"] == ["file:unreadable"]


def _job(tmp_path: Path, pdf: Path):
    config = Config(work_dir=tmp_path / "work")
    job, _ = JobStore(config.work_dir).add(pdf, copy_mode="copy")
    return job, config, run_job(job, config)


def test_stage_runs_in_pipeline_and_never_stops(tmp_path):
    job, _, out = _job(tmp_path, _book(tmp_path / "b.pdf"))
    assert out.status == "done" and out.executed.index("metadata") == out.executed.index("ocr") + 1
    art = job.read_artifact("metadata")
    assert art["file"] == "source/source.pdf" and art["fields"]["isbn"]["value"] == ISBN13


def test_override_wins_and_unknown_keys_are_reported(tmp_path):
    job, config, _ = _job(tmp_path, _book(tmp_path / "b.pdf"))
    (job.dir / OVERRIDE_NAME).write_text(
        json.dumps({"title": "Правильное название", "year": 2021, "bogus": 1}, ensure_ascii=False), encoding="utf-8")
    fields = effective_metadata(JobStore(config.work_dir).get(job.job_id))
    assert fields["title"] == {"value": "Правильное название", "source": "override", "confidence": "high"}
    assert fields["year"]["value"] == 2021 and fields["isbn"]["value"] == ISBN13
    # повторный запуск этапа записывает перечень ключей решений
    reloaded = JobStore(config.work_dir).get(job.job_id)
    reloaded.reset_stage("metadata")
    reloaded.save()
    run_job(reloaded, config)
    art = JobStore(config.work_dir).get(job.job_id).read_artifact("metadata")
    assert art["override_keys"] == ["title", "year"] and art["override_ignored"] == ["bogus"]


def test_broken_override_fails_stage_with_reason(tmp_path):
    job, config, _ = _job(tmp_path, _book(tmp_path / "b.pdf"))
    (job.dir / OVERRIDE_NAME).write_text("{not json", encoding="utf-8")
    reloaded = JobStore(config.work_dir).get(job.job_id)
    reloaded.reset_stage("metadata")
    reloaded.save()
    out = run_job(reloaded, config)
    assert out.status == "failed" and OVERRIDE_NAME in out.error


# --- правила, добавленные по сверке с базой (110 книг) ------------------------------------

@pytest.mark.parametrize("line", [
    "Boston Farnham Sebastopol",
    "New York; San Francisco",
    "ББК 32.973.2-018 УДК 004.422.63 Л29",
    "Посвящается памяти ПАТРИЦИИ КУПОЛИ (25.05.1948 — 28.07.2015),",
    "Моей маме. Ты вложила так много сил и времени, чтобы",
    "Версия от 22 апреля 2008 г.",
    "Перевел c английского Е. Матвеев Заведующий редакцией Руководитель проекта",
    "«Великолепное руководство по стилю программирования и конструированию ПО». Мартин Фаулер, автор книги",
    "Крис Ричардсон",
])
def test_non_title_lines_are_rejected(line):
    assert not _title_line_ok(_clean_line(line))


@pytest.mark.parametrize("line, expected", [
    ("Хориков Владимир 16+ (В соответствии с Федеральным законом от 29 декабря 2010 г. № 436-ФЗ.)", "Хориков Владимир"),
    ("Р56 Микросервисы. Паттерны разработки и рефакторинга", "Микросервисы. Паттерны разработки и рефакторинга"),
    ("Дж. Клейнберг, Е. Тардос Алгоритмы: разработка и применение", "Алгоритмы: разработка и применение"),
    ("Python для профи", "Python для профи"),
])
def test_clean_line(line, expected):
    assert _clean_line(line) == expected


def test_real_titles_are_kept():
    for line in ("Python для профи", "Reinforcement Learning: An Introduction", "Deep Learning", "Генетические алгоритмы на Python"):
        assert _title_line_ok(line)


def test_fragment_is_replaced_by_fuller_title_from_other_page():
    cands = [{"page": 1, "title": "на Python", "authors": None},
             {"page": 3, "title": "Математика на Python", "authors": "Сергей Криволапов"}]
    best = _choose_candidate(cands)
    assert best["title"] == "Математика на Python" and best["authors"] == "Сергей Криволапов"


def test_unrelated_later_page_does_not_replace_cover_title():
    cands = [{"page": 1, "title": "Python для профи", "authors": None},
             {"page": 3, "title": "Глава 1. Введение", "authors": None}]
    best = _choose_candidate(cands)
    assert best["title"] == "Python для профи" and best["agree"] is False
    assert best["alternatives"] == ["Глава 1. Введение"]


def test_title_repeated_on_two_pages_is_high_confidence(tmp_path):
    doc = pymupdf.open()
    for _ in range(2):
        doc.new_page().insert_text((72, 120), "Applied Graph Theory Handbook", fontsize=28)
    for _ in range(12):
        doc.new_page().insert_textbox(pymupdf.Rect(40, 40, 555, 800), BODY, fontsize=10)
    path = tmp_path / "rep.pdf"
    doc.save(path)
    doc.close()
    title = extract_metadata(path)["fields"]["title"]
    assert title["value"] == "Applied Graph Theory Handbook" and title["confidence"] == "high"


def test_publisher_city_line_and_dedication_are_skipped_on_cover(tmp_path):
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 80), "Boston Farnham Sebastopol", fontsize=34)
    page.insert_text((72, 160), "Practical Cooking Science", fontsize=28)
    page.insert_text((72, 220), "Anna Petrova", fontsize=14)
    for _ in range(12):
        doc.new_page().insert_textbox(pymupdf.Rect(40, 40, 555, 800), BODY, fontsize=10)
    path = tmp_path / "city.pdf"
    doc.save(path)
    doc.close()
    f = extract_metadata(path)["fields"]
    assert f["title"]["value"] == "Practical Cooking Science" and f["authors"]["value"] == "Anna Petrova"


@pytest.mark.parametrize("line", ["New York; San Francisco", "Your Monolith", "Neural Networks", "With Solutions",
                                   "Object Modeling Language", "Build Intelligent Systems", "Leading Thinkers Reveal"])
def test_subtitle_fragments_are_not_authors(line):
    assert _name_lines([(10, line, 0, 1)]) == []


def test_translators_after_role_label_are_not_authors():
    items = [(10, "Перевел с английского", 0, 1), (10, "Е. Матвеев", 1, 2), (10, "Роберт Мартин", 2, 3)]
    assert _name_lines(items) == ["Роберт Мартин"]


def test_russian_text_prefers_russian_isbn_and_is_not_ambiguous():
    found = [("9780132350884", True), ("9785496000000", True)]
    value, alternatives = _pick_isbn(found, "ru")
    assert value["value"] == "9785496000000" and alternatives == ["9780132350884"]


def test_english_text_keeps_first_isbn():
    found = [("9780132350884", True), ("9785496000000", True)]
    assert _pick_isbn(found, "en")[0]["value"] == "9780132350884"


def test_file_like_meta_titles_are_ignored(tmp_path):
    for junk in ("sicp.dvi", "UML.book", "Boston Farnham Sebastopol"):
        pdf = _book(tmp_path / "j.pdf", meta={"title": junk})
        assert extract_metadata(pdf)["fields"]["title"]["source"] == "title_page"


# --- вторая партия правил (сверка 2026-12-11) ----------------------------------------------

@pytest.mark.parametrize("line", [
    "Ведущий редактор Художественный редактор Корректор Верстка",
    "Оглавление 2.1.2. Приближенные алгоритмы",
    "СОДЕРЖАНИЕ СПЕЦИФИКАЦИИ НА ПРОГРАММНЫЙ ПРОДУКТ",
    "Мартин Фаулер, автор книги «Refactoring»",
    "ПАТРИЦИИ КУПОЛИ (25.05.1948 — 28.07.2015), посвятившей жизнь делу управления данными",
    "Harold Abelson and Gerald Jay Sussman with Julie Sussman",
    "/^77/ПЕР",
])
def test_more_non_title_lines(line):
    cleaned = _clean_line(line)
    assert not (_title_line_ok(cleaned) and _looks_like_title(cleaned))


def test_long_dedication_is_not_a_title():
    assert not _looks_like_title("И папе. " + "Спасибо, что любишь нас так сильно и нашел время. " * 4)


def test_real_titles_survive_second_batch():
    for line in ("Введение в глубокое обучение", "Pride and Prejudice", "Machine Learning and Data Science"):
        assert _title_line_ok(_clean_line(line)) and _looks_like_title(line)


def test_bibliographic_record_gives_title():
    record = ("Плас Дж. Вандер П37 Python для сложных задач: наука о данных и машинное обучение. "
              "— СПб.: Питер, 2018. — 576 с.: ил.")
    assert find_biblio_title(record) == "Python для сложных задач: наука о данных и машинное обучение"
    assert _clean_line(record) == "Python для сложных задач: наука о данных и машинное обучение"
    assert find_biblio_title("Обычный текст без записи") is None


def test_textbook_header_is_cut():
    assert _clean_line("Математика на Python : учебник / С.Я. Криволапов, М.Б. Хрипунова") == "Математика на Python"


def test_short_repeated_title_is_not_high_confidence():
    cands = [{"page": 1, "title": "Python", "authors": None}, {"page": 2, "title": "Python", "authors": None}]
    assert _choose_candidate(cands)["agree"] is False
    cands = [{"page": 1, "title": "Python для сложных задач", "authors": None},
             {"page": 2, "title": "Python для сложных задач", "authors": None}]
    assert _choose_candidate(cands)["agree"] is True
