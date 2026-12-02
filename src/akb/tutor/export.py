"""Конспект страницы в Markdown: текст, разборы, вопросы и заметка."""
from __future__ import annotations

from datetime import datetime

from ..reader_service import PageBundle
from .service import MODES
from .storage import TutorStorage


def _fenced(text: str) -> str:
    """Текст книги в блоке кода; ограда длиннее любой встреченной внутри."""
    fence = "```"
    while fence in text:
        fence += "`"
    return f"{fence}text\n{text}\n{fence}"


def page_summary(bundle: PageBundle, storage: TutorStorage) -> str:
    book, page = bundle.book, bundle.page_num
    out = [f"# {book.title}, стр. {page}"]
    details = " · ".join(str(x) for x in (book.authors, book.year, bundle.chapter_title) if x)
    if details:
        out.append(details)
    out.append(f"Конспект составлен {datetime.now():%Y-%m-%d %H:%M}.")

    note = storage.get_page_state(book.book_id, page)["note_md"].strip()
    if note:
        out += ["## Моя заметка", note]
    explanations = storage.list_explanations(book.book_id, page)
    if explanations:
        out.append("## Разбор репетитора (проверяйте по книге)")
        for item in explanations:
            out += [f"### {MODES.get(item['mode'], item['mode'])}",
                    f"*{item['provider']}/{item['model_name']}, {item['updated_at']}*",
                    item["content_md"]]
    history = storage.list_qa(book.book_id, page)
    if history:
        out.append("## Вопросы по странице")
        for item in history:
            out += [f"### {' '.join(item['question'].split())}",
                    f"*{item['provider']}/{item['model_name']}, {item['created_at']}*",
                    item["answer_md"]]
    out += ["## Текст страницы", _fenced(bundle.text) if bundle.text else "Текста нет."]
    return "\n\n".join(out) + "\n"
