"""Закладка, заметка и конспект страницы. Заметки в модели не отправляются."""
from __future__ import annotations

import streamlit as st

from akb.reader_service import PageBundle
from akb.tutor.export import page_summary
from akb.tutor.storage import TutorStorage


def _toggle(storage: TutorStorage, book_id: str, page_num: int, value: bool) -> None:
    try:
        storage.upsert_page_state(book_id, page_num, bookmarked=value)
    except Exception as error:  # noqa: BLE001
        st.session_state["notes-error"] = f"Закладка не сохранена: {error}"


def _save_note(storage: TutorStorage, book_id: str, page_num: int, widget: str) -> None:
    try:
        storage.upsert_page_state(book_id, page_num, note_md=st.session_state[widget])
    except Exception as error:  # noqa: BLE001
        st.session_state["notes-error"] = f"Заметка не сохранена: {error}"


def bookmark_button(storage: TutorStorage, book_id: str, page_num: int,
                    context_tag: str) -> None:
    try:
        marked = bool(storage.get_page_state(book_id, page_num)["bookmarked"])
    except Exception as error:  # noqa: BLE001
        st.warning(f"Закладки недоступны: {error}")
        return
    st.button("★ Убрать из закладок" if marked else "☆ В закладки",
              key=f"{context_tag}-mark-{book_id}-{page_num}", on_click=_toggle,
              args=(storage, book_id, page_num, not marked))


def render_notes(storage: TutorStorage, bundle: PageBundle, context_tag: str) -> None:
    book_id, page_num = bundle.book.book_id, bundle.page_num
    st.markdown("#### Заметка к странице")
    failure = st.session_state.pop("notes-error", None)
    if failure:
        st.error(failure)
    try:
        widget = f"{context_tag}-note-{book_id}-{page_num}"
        if widget not in st.session_state:
            st.session_state[widget] = storage.get_page_state(book_id, page_num)["note_md"]
        st.text_area("Моя заметка", key=widget, on_change=_save_note,
                     args=(storage, book_id, page_num, widget))
        st.caption("Сохраняется при выходе из поля или по Ctrl+Enter. Остаётся на компьютере.")
        st.download_button(
            "Скачать конспект страницы (.md)",
            page_summary(bundle, storage).encode("utf-8-sig"),
            file_name=f"akb_{bundle.book.book_id[-12:]}_p{page_num}.md",
            key=f"{context_tag}-export-{book_id}-{page_num}")
    except Exception as error:  # noqa: BLE001 - страница не должна падать
        st.error(f"Заметки недоступны: {error}")
