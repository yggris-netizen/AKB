import hashlib
from contextlib import closing

import pytest

from akb import db, search
from akb import reader_service as rs

PROSE = ("Градиентный спуск — это метод оптимизации. На каждом шаге параметры модели "
         "сдвигаются против градиента функции потерь. В 2012, 2014 и 2017 годах метод "
         "получил новые варианты, см. рис. 4.1 и формулу 4.2. Скорость обучения задаёт "
         "размер шага, и её подбирают на проверочной выборке.")
CODE = ("def train(x, y, lr=0.01):\n    for epoch in range(100):\n"
        "        w = w - lr * grad(w, x, y)  # шаг 1, 2, 3\n    return w, 0.5, 10")
TOC = ("Оглавление\n1.1. Что такое обучение .......... 18\n1.2. Типы обучения .......... 19\n"
       "1.3. Как это работает .......... 22\n1.4. Почему это работает .......... 25")
TOC_NO_DOTS = "\n".join(f"{i}.{j} Раздел книги {i * 10 + j}" for i in range(1, 4) for j in range(1, 4))
INDEX = ("Предметный указатель Автокодировщик, 312 Активация, 45, 47 Бустинг, 201 Вектор, 22, 31 "
         "Градиент, 88 Дисперсия, 105 Дерево решений, 190 Энтропия, 193 Ядро, 150 "
         "Выборка, 12, 14 Метрика, 77")
BIBLIO = ("Список литературы\n[1] Smith J. (2015). Deep nets. Proceedings, pp. 10-20.\n"
          "[2] Brown K. (2016). Learning. Journal of ML.\n[3] Lee A. (2017). arXiv:1706.\n"
          "[4] Иванов И. Обучение. — М.: Наука, 2018.\n[5] Wang L. (2019). MIT Press.")


@pytest.mark.parametrize("text", [TOC, TOC_NO_DOTS, INDEX, BIBLIO])
def test_service_pages_detected(text):
    assert rs.is_toc_or_index(text)


@pytest.mark.parametrize("text", [PROSE, CODE, "", "Содержание урока: градиент и шаг обучения."])
def test_ordinary_pages_not_detected(text):
    assert not rs.is_toc_or_index(text)


def test_text_quality():
    assert rs.text_quality(PROSE) == "ok"
    assert rs.text_quality("  7 ") == "empty"
    assert rs.text_quality(" " * 40) == "garbled"


def test_chapter_index_and_snippet():
    toc = [rs.TocEntry(1, "A", 3), rs.TocEntry(2, "B", 10)]
    assert [rs.chapter_index(toc, p) for p in (1, 3, 9, 10, 99)] == [-1, 0, 0, 1, 1]
    text = "вступление " * 100 + "градиентный спуск сходится " + "конец " * 100
    snippet = rs.make_snippet(text, "градиентного спуска")
    assert "градиентный спуск" in snippet and len(snippet) <= rs.SNIPPET_CHARS + 2


class FakePage:
    def __init__(self, text):
        self.text = text

    def get_text(self, _kind):
        return self.text


class FakeDoc:
    pages = [PROSE + " ПЕРВАЯ", PROSE + " ВТОРАЯ", TOC]

    def __init__(self, _path):
        self.page_count = len(self.pages)

    def __getitem__(self, i):
        return FakePage(self.pages[i])

    def get_toc(self):
        return [[1, "Глава  1", 1], [1, "Вне книги", 50]]

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


@pytest.fixture
def library(tmp_path, monkeypatch):
    path = tmp_path / "kb.sqlite3"
    monkeypatch.setattr(db, "DB_PATH", path)
    (tmp_path / "book.pdf").write_bytes(b"%PDF")
    with closing(db.connect()) as conn:
        for book_id, language, meta in (("ru1", "ru", "manual_confirmed"),
                                        ("en1", "en", "manual_confirmed"),
                                        ("hidden", "ru", "draft")):
            db.upsert_book(conn, {
                "book_id": book_id, "title": book_id, "authors": ["Автор"], "language": language,
                "pdf_path": "book.pdf", "status": "indexed", "metadata_status": meta,
                "sha256": book_id})
        db.insert_chunks(conn, [
            {"chunk_id": f"{b}:{n}", "book_id": b, "text": text, "page_start": n, "page_end": n}
            for b in ("ru1", "en1", "hidden")
            for n, text in ((1, PROSE), (3, TOC + " обучения градиент"))])
    return path


def service(path, **kw):
    return rs.ReaderService(path, path.parent, open_pdf=FakeDoc, **kw)


def fake_search(items, vector=True):
    def run(query, top_k, book_ids, status):
        status["vector"] = vector
        return [i for i in items if i["book_id"] in book_ids]
    return run


def hit(book, page, text=PROSE, score=1.0):
    return {"book_id": book, "page_start": page, "text": text, "rrf_score": score}


def test_books_only_searchable(library):
    assert [b.book_id for b in service(library).books()] == ["en1", "ru1"]


def test_page_context_and_boundaries(library):
    reader = service(library)
    first = reader.page("ru1", 1)
    assert first.prev_tail == "" and first.next_head.startswith("Градиентный")
    assert first.chapter_title == "Глава 1" and first.page_count == 3
    middle = reader.page("ru1", 2)
    assert middle.prev_tail.endswith("ПЕРВАЯ") and "Оглавление" in middle.next_head
    last = reader.page("ru1", 3)
    assert last.next_head == "" and last.is_toc_or_index
    for wrong in (0, 4):
        with pytest.raises(ValueError):
            reader.page("ru1", wrong)
    with pytest.raises(LookupError):
        reader.page("absent", 1)


def test_missing_pdf(library):
    (library.parent / "book.pdf").unlink()
    with pytest.raises(FileNotFoundError):
        service(library).page("ru1", 1)


def test_search_filters(library):
    items = [hit("ru1", 3, TOC), hit("ru1", 1), hit("ru1", 1), hit("en1", 2),
             hit("hidden", 1), hit("ru1", None)]
    reader = service(library, search_fn=fake_search(items, vector=False))
    result = reader.search("градиент")
    assert [(h.book_id, h.page_num) for h in result.hits] == [("ru1", 1), ("en1", 2)]
    assert result.hidden == 1 and not result.vector_used
    assert result.hits[0].author == "Автор" and result.hits[0].chapter_title == "Глава 1"
    shown = reader.search("градиент", exclude_toc_and_index=False)
    assert shown.hits[0].is_toc_or_index and shown.hidden == 0
    assert [h.book_id for h in reader.search("x", language="en").hits] == ["en1"]
    assert [h.book_id for h in reader.search("x", book_id="en1").hits] == ["en1"]
    assert reader.search("x", language="ru", book_id="en1").hits == []
    assert reader.search("   ").hits == []
    assert len(reader.search("x", top_k=1).hits) == 1


def test_reading_and_search_do_not_change_main_database(library, monkeypatch):
    def no_ollama(**_):
        raise ConnectionError("нет Ollama")

    monkeypatch.setattr(search, "embed", no_ollama)
    monkeypatch.setattr(search, "INCLUDE_UNREVIEWED", False)
    digest = lambda: hashlib.sha256(library.read_bytes()).hexdigest()  # noqa: E731
    before = digest()
    reader = service(library)
    reader.page("ru1", 2)
    result = reader.search("градиент спуск")
    assert [(h.book_id, h.page_num) for h in result.hits] in ([("ru1", 1), ("en1", 1)],
                                                              [("en1", 1), ("ru1", 1)])
    assert not result.vector_used
    assert digest() == before
    with closing(db.connect_readonly(library)) as conn, pytest.raises(Exception, match="readonly"):
        conn.execute("DELETE FROM books")
