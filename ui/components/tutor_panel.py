"""Панель «ИИ-репетитор» рядом со страницей. Запрос к модели только по кнопке."""
from __future__ import annotations

import streamlit as st

from akb.tutor.llm_cascade import AllProvidersFailed
from akb.tutor.service import MODES, TutorError, TutorService


def show_failure(error: Exception) -> None:
    if isinstance(error, AllProvidersFailed):
        st.error("Ни одна модель не ответила. Проверьте сеть и запущена ли Ollama.")
        for line in error.errors:
            st.caption(line)
    elif isinstance(error, TutorError):
        st.warning(str(error))
    else:
        st.error(f"Репетитор не выполнил запрос: {error}")


def show_skipped(skipped) -> None:
    if skipped:
        with st.expander("Почему ответила эта модель"):
            for line in skipped:
                st.caption(line)


def privacy_note(tutor: TutorService, local_only: bool) -> None:
    names = [p.name for p in tutor.llm.providers(local_only)]
    cloud = [n for n in names if n != "ollama"]
    if cloud:
        st.caption(f"Очередь: {' → '.join(names)}. Текст страницы и вопрос уходят в облачный сервис.")
    else:
        st.caption("Только локальная модель: ничего не отправляется в интернет.")


def render_tutor_panel(tutor: TutorService, book_id: str, page_num: int,
                       context_tag: str, local_only: bool) -> None:
    page = f"{book_id}-{page_num}"
    st.markdown("#### ИИ-репетитор")
    privacy_note(tutor, local_only)
    mode_key = f"{context_tag}-mode"
    if mode_key not in st.session_state:
        st.session_state[mode_key] = st.session_state.get("_" + mode_key, "simple")
    mode = st.radio("Режим разбора", list(MODES), format_func=MODES.get, key=mode_key,
                    horizontal=True)
    st.session_state["_" + mode_key] = mode

    try:
        shown = tutor.cached(book_id, page_num, mode)
        ask = st.button("Объяснить страницу", type="primary", disabled=shown is not None,
                        key=f"{context_tag}-explain-{page}-{mode}")
        renew = shown is not None and st.button(
            "Обновить разбор", key=f"{context_tag}-renew-{page}-{mode}")
        if ask or renew:
            with st.spinner("Репетитор готовит разбор. Локальная модель может думать минуты..."):
                shown = tutor.explain(book_id, page_num, mode, force_refresh=bool(renew),
                                      local_only=local_only)
        if shown:
            label = "Кэш" if shown.cached else "Новый разбор"
            st.caption(f"{label} · {shown.provider}/{shown.model_name}")
            st.markdown(shown.content)
            show_skipped(shown.skipped)
    except Exception as error:  # noqa: BLE001 - страница не должна падать
        show_failure(error)

    st.markdown("#### Уточнить по странице")
    with st.form(f"{context_tag}-ask-{page}"):
        question = st.text_area("Ваш вопрос", key=f"{context_tag}-question-{page}")
        submitted = st.form_submit_button("Спросить")
    if submitted:
        try:
            with st.spinner("Репетитор отвечает..."):
                answer = tutor.ask_on_page(book_id, page_num, question, local_only=local_only)
            show_skipped(answer.skipped)
        except Exception as error:  # noqa: BLE001
            show_failure(error)
    try:
        history = tutor.storage.list_qa(book_id, page_num)
    except Exception as error:  # noqa: BLE001
        show_failure(error)
        return
    for number, item in enumerate(reversed(history)):
        with st.expander(item["question"][:90], expanded=number == 0):
            st.caption(f"{item['created_at']} · {item['provider']}/{item['model_name']}")
            st.markdown(item["answer_md"])
