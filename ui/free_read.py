"""Режим «Свободный поиск и чтение». Прогресс уроков не меняет."""
from __future__ import annotations

import streamlit as st

import learn_core as core
from akb.reader_service import ReaderService
from components import page_workbench as workbench
from components.tutor_panel import privacy_note, show_failure, show_skipped

TAG = "free"
VIEWS = ("🔎 Поиск", "📖 Читалка", "🔖 Закладки и заметки")
LANGUAGES = {"all": "любой", "ru": "русский", "en": "английский"}


def keep(key: str, default) -> None:
    """Возвращает значение виджета после переключения режима или вида."""
    if key not in st.session_state:
        st.session_state[key] = st.session_state.get("_" + key, default)


def stash(*keys: str) -> None:
    for key in keys:
        st.session_state["_" + key] = st.session_state[key]


def open_and_show(book_id: str, page_num: int) -> None:
    workbench.open_page(TAG, book_id, page_num)
    st.session_state["free-view"] = VIEWS[1]


def compare_block(tutor, result, local_only: bool) -> None:
    privacy_note(tutor, local_only)
    if st.button("Сравнить топ-результаты", disabled=len(result.hits) < 2, key="free-compare"):
        try:
            with st.spinner("Репетитор сравнивает фрагменты..."):
                st.session_state["free-comparison"] = tutor.compare_sources(
                    st.session_state.get("_free-query", ""), result.hits, local_only=local_only)
        except Exception as error:  # noqa: BLE001
            show_failure(error)
    comparison = st.session_state.get("free-comparison")
    if comparison:
        with st.container(border=True):
            st.caption(f"{comparison.provider}/{comparison.model_name} · не сохраняется")
            st.markdown(comparison.content)
            show_skipped(comparison.skipped)


def search_view(service: ReaderService, tutor=None, local_only: bool = False) -> None:
    books = {b.book_id: b for b in service.books()}
    keep("free-query", "")
    keep("free-lang", "all")
    keep("free-book", "all")
    keep("free-hide", True)
    if st.session_state["free-book"] not in {"all", *books}:
        st.session_state["free-book"] = "all"
    with st.form("free-search"):
        st.text_input("Что найти", key="free-query")
        left, right = st.columns([1, 3])
        left.selectbox("Язык", list(LANGUAGES), format_func=LANGUAGES.get, key="free-lang")
        right.selectbox(
            "Книга", ["all", *books], key="free-book",
            format_func=lambda i: "все книги" if i == "all" else books[i].title)
        st.checkbox("Скрыть оглавления и указатели", key="free-hide")
        find, whole = st.columns(2)
        submitted = find.form_submit_button("Найти", type="primary")
        open_book = whole.form_submit_button("Открыть выбранную книгу")
    stash("free-query", "free-lang", "free-book", "free-hide")

    chosen = st.session_state["free-book"]
    if open_book:
        if chosen == "all":
            st.info("Сначала выберите книгу в списке.")
        else:
            workbench.open_page(TAG, chosen, 1)
            st.session_state["free-switch"] = True
            st.rerun()
    if submitted:
        st.session_state.pop("free-comparison", None)
        language = st.session_state["free-lang"]
        try:
            with st.spinner("Ищу..."):
                st.session_state["free-result"] = service.search(
                    st.session_state["free-query"],
                    language=None if language == "all" else language,
                    book_id=None if chosen == "all" else chosen,
                    exclude_toc_and_index=st.session_state["free-hide"])
        except Exception as error:  # noqa: BLE001
            st.session_state.pop("free-result", None)
            st.error(f"Поиск не выполнен: {error}")

    result = st.session_state.get("free-result")
    if result is None:
        return
    if not result.vector_used:
        st.warning("Смысловой поиск недоступен (проверьте, запущена ли Ollama): "
                   "показаны только совпадения по словам.")
    if result.hidden:
        st.caption(f"Скрыто фрагментов из оглавлений и указателей: {result.hidden}")
    if not result.hits:
        st.info("Ничего не найдено. Измените запрос или фильтры.")
    if tutor is not None and result.hits:
        compare_block(tutor, result, local_only)
    for i, hit in enumerate(result.hits):
        with st.container(border=True):
            st.markdown(f"**{i + 1}. {hit.book_title}**, стр. {hit.page_num}")
            details = " · ".join(x for x in (hit.author, hit.chapter_title) if x)
            if details:
                st.caption(details)
            st.text(hit.snippet)
            st.button("Открыть в читалке", key=f"free-hit-{i}-{hit.book_id}-{hit.page_num}",
                      on_click=open_and_show, args=(hit.book_id, hit.page_num))


def marks_view(service: ReaderService, tutor) -> None:
    if tutor is None:
        st.info("Заметки недоступны: репетитор не запущен.")
        return
    try:
        marked = tutor.storage.list_marked()
    except Exception as error:  # noqa: BLE001
        st.error(f"Не удалось прочитать заметки: {error}")
        return
    if not marked:
        st.info("Пока нет закладок и заметок: добавьте их в читалке.")
    titles: dict[str, str] = {}
    for item in marked:
        book_id, page = item["book_id"], item["page_num"]
        if book_id not in titles:
            try:
                titles[book_id] = service.book(book_id).title
            except LookupError:
                titles[book_id] = f"книга не найдена ({book_id})"
        with st.container(border=True):
            star = "★ " if item["bookmarked"] else ""
            st.markdown(f"{star}**{titles[book_id]}**, стр. {page}")
            if item["note_md"].strip():
                st.text(item["note_md"])
            st.caption(f"Изменено: {item['updated_at']}")
            st.button("Открыть в читалке", key=f"free-marked-{book_id}-{page}",
                      on_click=open_and_show, args=(book_id, page))


def render(service: ReaderService, render_png, dpi: int, width: int, settings,
           tutor=None, local_only: bool = False) -> None:
    st.title("Свободный поиск и чтение")
    st.caption("Чтение здесь не меняет отметки, часы и оценки уроков.")
    if workbench.current_page(TAG) is None:
        saved = core.load_settings(settings).get("free_open")
        if isinstance(saved, list) and len(saved) == 2 and isinstance(saved[1], int):
            workbench.open_page(TAG, str(saved[0]), saved[1])
    # Переключение вида кодом возможно только до создания переключателя.
    if st.session_state.pop("free-switch", False):
        st.session_state["free-view"] = VIEWS[1]
    keep("free-view", VIEWS[0])
    st.radio("Вид", VIEWS, horizontal=True, key="free-view", label_visibility="collapsed")
    stash("free-view")
    if st.session_state["free-view"] == VIEWS[0]:
        search_view(service, tutor, local_only)
    elif st.session_state["free-view"] == VIEWS[2]:
        marks_view(service, tutor)
    else:
        workbench.render_page_workbench(service, render_png, dpi, width, TAG,
                                        tutor=tutor, local_only=local_only)
    opened = workbench.current_page(TAG)
    if opened:
        core.save_setting(settings, "free_open", list(opened))
