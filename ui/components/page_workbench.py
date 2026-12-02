"""Читалка страницы: навигация, изображение и текст, репетитор и заметки.

Используется свободным чтением и уроками программы.
Прогресс уроков эта часть не читает и не меняет.
"""
from __future__ import annotations

import streamlit as st

from akb.reader_service import ReaderService, chapter_index
from components.page_notes import bookmark_button, render_notes
from components.tutor_panel import render_tutor_panel

QUALITY_WARNINGS = {
    "empty": "На странице почти нет текстового слоя: это может быть рисунок или скан.",
    "garbled": "Текстовый слой страницы повреждён: поиск и пояснения по ней ненадёжны.",
}


def open_page(context_tag: str, book_id: str, page_num: int) -> None:
    st.session_state[f"{context_tag}-open"] = (book_id, int(page_num))


def current_page(context_tag: str):
    """(book_id, номер страницы) или None."""
    return st.session_state.get(f"{context_tag}-open")


def _from_widget(context_tag: str, book_id: str, widget: str) -> None:
    open_page(context_tag, book_id, st.session_state[widget])


def _from_chapter(context_tag: str, book_id: str, widget: str, pages: list[int]) -> None:
    index = st.session_state[widget]
    if index >= 0:
        open_page(context_tag, book_id, pages[index])


def render_page_workbench(service: ReaderService, render_png, dpi: int, width: int,
                          context_tag: str, tutor=None, local_only: bool = False,
                          navigation: bool = True) -> None:
    """Слева страница, справа репетитор и заметки (если доступны).

    navigation=False: страницей управляет вызывающий (уроки программы).
    """
    opened = current_page(context_tag)
    if opened is None:
        st.info("Выберите страницу в результатах поиска или откройте книгу.")
        return
    book_id, page_num = opened
    split = st.session_state.get("ui_split", 55)
    left, right = st.columns([split, 100 - split])
    with left:
        bundle = _render_page(service, render_png, dpi, width, context_tag,
                              book_id, page_num, tutor, navigation)
    if bundle is None:
        return
    with right:
        if tutor is None:
            st.info("Репетитор и заметки недоступны.")
        else:
            render_tutor_panel(tutor, book_id, bundle.page_num, context_tag, local_only)
            render_notes(tutor.storage, bundle, context_tag)


def _render_page(service, render_png, dpi, width, context_tag, book_id, page_num,
                 tutor, navigation):
    """Навигация и страница. Возвращает PageBundle показанной страницы или None."""
    try:
        page_num = min(max(page_num, 1), service.page_count(book_id))
        bundle = service.page(book_id, page_num)
        toc = service.toc(book_id) if navigation else []
        pdf = service.pdf_path(book_id)
    except Exception as error:  # noqa: BLE001 - причину показываем читателю
        st.error(f"Не удалось открыть страницу: {error}")
        return None
    open_page(context_tag, book_id, page_num)
    count = bundle.page_count

    st.subheader(bundle.book.title)
    st.caption(" · ".join(str(x) for x in (bundle.book.authors, bundle.book.year,
                                            bundle.chapter_title) if x))

    if navigation:
        back, number, forward = st.columns([1, 2, 1])
        back.button("← Назад", key=f"{context_tag}-back", disabled=page_num <= 1,
                    on_click=open_page, args=(context_tag, book_id, page_num - 1))
        num_key = f"{context_tag}-num-{book_id}"
        st.session_state[num_key] = page_num
        number.number_input("Страница PDF", 1, count, step=1, key=num_key,
                            on_change=_from_widget, args=(context_tag, book_id, num_key))
        forward.button("Вперёд →", key=f"{context_tag}-forward", disabled=page_num >= count,
                       on_click=open_page, args=(context_tag, book_id, page_num + 1))
    st.caption(f"Страница {page_num} из {count}")
    if tutor is not None:
        bookmark_button(tutor.storage, book_id, page_num, context_tag)

    if toc:
        toc_key = f"{context_tag}-toc-{book_id}"
        st.session_state[toc_key] = chapter_index(toc, page_num)
        st.selectbox(
            "Оглавление", [-1, *range(len(toc))], key=toc_key,
            format_func=lambda i: "—" if i < 0 else
            f"{'    ' * (toc[i].level - 1)}{toc[i].title} (стр. {toc[i].page})",
            on_change=_from_chapter,
            args=(context_tag, book_id, toc_key, [e.page for e in toc]))

    if bundle.quality in QUALITY_WARNINGS:
        st.warning(QUALITY_WARNINGS[bundle.quality])
    elif bundle.book.quality_status:
        st.warning("У книги отмечены дефекты текста: сверяйтесь с изображением страницы.")
    if bundle.is_toc_or_index:
        st.info("Похоже на оглавление, указатель или список литературы.")

    image = render_png(str(pdf), page_num, dpi)
    if image is None:
        st.error("Не удалось отрисовать страницу.")
    else:
        st.image(image, width=width)
    with st.expander("Текст страницы"):
        st.text(bundle.text or "Текста нет.")
    return bundle
