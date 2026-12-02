import pytest

from akb import routing as r

LONG = "word " * 100  # 500 символов


def test_sample_indices_small_and_large():
    assert r.sample_indices(0) == []
    assert r.sample_indices(5) == [0, 1, 2, 3, 4]
    idx = r.sample_indices(1000)
    assert idx[0] == 0 and idx[-1] == 999 and len(idx) <= r.SAMPLE_PAGES
    assert idx == sorted(set(idx))


def test_decide_ready():
    d = r.decide([LONG] * 30, 300)
    assert d.route == r.ROUTE_READY and d.text_ratio == 1.0


def test_decide_no_text():
    d = r.decide(["", " ", "12", "\n"] * 7, 400)
    assert d.route == r.ROUTE_DEFERRED and d.text_pages == 0


def test_decide_mixed_half_text():
    d = r.decide([LONG, ""] * 15, 400)
    assert d.route == r.ROUTE_MIXED


def test_decide_mixed_short_pages():
    d = r.decide(["x" * 60] * 30, 400)  # текст есть, но слишком короткий
    assert d.route == r.ROUTE_MIXED


def test_decide_threshold_boundaries():
    # ровно 80% текстовых страниц и достаточная длина -> ready
    d = r.decide([LONG] * 24 + [""] * 6, 300)
    assert d.route == r.ROUTE_READY
    # ровно 10% текстовых -> deferred
    d = r.decide([LONG] * 3 + [""] * 27, 300)
    assert d.route == r.ROUTE_DEFERRED


def test_decide_empty_is_unreadable():
    assert r.decide([], 0).route == r.ROUTE_UNREADABLE


def test_filename_parse_and_isbn():
    f = r._parse_filename("Иванов И. - Нейронные сети 2019")
    assert f["year"] == "2019" and f["title_guess"].startswith("Нейронные")
    assert f["author_guess"] == "Иванов И."
    assert r.find_isbns("isbn 978-5-496-02536-4") == ["9785496025364"]
    assert r.find_isbns("номер 12345") == []


# ---- тесты с реальными PDF (нужен PyMuPDF; без него пропускаются) ----
try:
    import pymupdf as fitz
except ImportError:
    try:
        import fitz
    except ImportError:
        fitz = None

needs_fitz = pytest.mark.skipif(fitz is None, reason="PyMuPDF не установлен")


def _make_pdf(path, pages):
    doc = fitz.open()
    for text in pages:
        p = doc.new_page()
        if text:
            p.insert_textbox(fitz.Rect(40, 40, 550, 800), text, fontsize=10)
    doc.set_metadata({"title": "Test Title", "author": "Test Author"})
    doc.save(str(path))
    doc.close()


@needs_fitz
def test_pdf_text(tmp_path):
    f = tmp_path / "a.pdf"
    _make_pdf(f, [LONG] * 10)
    d = r.classify_pdf(f)
    assert d.route == r.ROUTE_READY and d.pages == 10 and d.facts == {}


@needs_fitz
def test_pdf_no_text_collects_facts(tmp_path):
    f = tmp_path / "Автор - Название 2020.pdf"
    _make_pdf(f, [""] * 10)
    d = r.classify_pdf(f)
    assert d.route == r.ROUTE_DEFERRED
    assert d.facts["title"] == "Test Title" and d.facts["year"] == "2020"
    assert d.facts["sources"]["year"] == "filename_guess"


@needs_fitz
def test_pdf_encrypted_and_broken(tmp_path):
    f = tmp_path / "e.pdf"
    doc = fitz.open()
    doc.new_page()
    doc.save(str(f), encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="u", owner_pw="o")
    doc.close()
    assert r.classify_pdf(f).route == r.ROUTE_UNREADABLE
    b = tmp_path / "b.pdf"
    b.write_bytes(b"not a pdf")
    assert r.classify_pdf(b).route == r.ROUTE_UNREADABLE


@needs_fitz
def test_classify_does_not_modify_file(tmp_path):
    f = tmp_path / "a.pdf"
    _make_pdf(f, [LONG] * 3)
    before = f.read_bytes()
    r.classify_pdf(f)
    assert f.read_bytes() == before
