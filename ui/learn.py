"""AKB: страница обучения «читать → проверить себя → отметить».

  .\\.venv\\Scripts\\python.exe -m streamlit run ui\\learn.py
"""
from __future__ import annotations

import pymupdf
import streamlit as st

import appearance
import free_read
import learn_core as core
import voice
from components import page_workbench as workbench
from akb.config import BASE_DIR, DATA_DIR, DB_PATH, PROGRAM_PATH
from akb.reader_service import ReaderService
from akb.tutor.llm_cascade import CascadeLLMClient
from akb.tutor.service import TutorService
from akb.tutor.storage import TutorStorage

PROGRAM = PROGRAM_PATH
PROGRESS = DATA_DIR / "learning" / "progress.json"
SETTINGS = DATA_DIR / "learning" / "settings.json"
MODELS_DIR = DATA_DIR / "models" / "whisper"
MODES = ("Обучение по программе", "Свободный поиск и чтение")


@st.cache_data(show_spinner=False, max_entries=60)
def render_page(pdf: str, page: int, dpi: int):
    with pymupdf.open(pdf) as doc:
        if not 1 <= page <= doc.page_count:
            return None
        return doc[page - 1].get_pixmap(dpi=dpi).tobytes("png")


def save_field(lesson_id: str, field: str, widget: str, key: str | None = None) -> None:
    core.update(PROGRESS, lesson_id, field, st.session_state[widget], key)


def save_read(lesson_id: str, page_id: str, widget: str) -> None:
    core.set_read(PROGRESS, lesson_id, page_id, st.session_state[widget])


def remember(name: str, widget: str) -> None:
    core.save_setting(SETTINGS, name, st.session_state[widget])


def preset(widget: str, value) -> None:
    """Начальное значение виджета; уже выбранное в этом сеансе не трогаем."""
    if widget not in st.session_state:
        st.session_state[widget] = value


def move(widget: str, step: int, last: int) -> None:
    st.session_state[widget] = min(max(st.session_state[widget] + step, 0), last)
    remember(widget, widget)


def recognize(lesson_id: str, k: str, audio_key: str, answer_key: str) -> None:
    """Дописывает распознанный текст к ответу и сохраняет его."""
    note = f"voice-note-{lesson_id}-{k}"
    recording = st.session_state.get(audio_key)
    if recording is None:
        return
    try:
        with st.spinner("Распознаю речь. Первый раз модель скачивается, это долго..."):
            text = voice.transcribe(recording.getvalue(),
                                    st.session_state["voice_model"], str(MODELS_DIR))
    except Exception as error:  # noqa: BLE001 - показываем причину пользователю
        st.session_state[note] = f"Не удалось распознать: {error}"
        return
    if not text:
        st.session_state[note] = "Речь не распознана. Проверьте микрофон и запишите ещё раз."
        return
    answer = core.append_text(st.session_state.get(answer_key, ""), text)
    st.session_state[answer_key] = answer
    core.update(PROGRESS, lesson_id, "answers", answer, k)
    st.session_state[note] = "Текст добавлен в ответ. Проверьте его."


def voice_block(lesson_id: str, k: str, answer_key: str) -> None:
    with st.expander("🎤 Ответить голосом"):
        if not voice.installed():
            st.info("Модуль распознавания не установлен: пакет faster-whisper.")
            return
        if not hasattr(st, "audio_input"):
            st.info("Нужна более новая версия Streamlit (нет st.audio_input).")
            return
        audio_key = f"audio-{lesson_id}-{k}"
        recording = st.audio_input("Запишите ответ", key=audio_key)
        st.button("Распознать и добавить в ответ", key=f"rec-{lesson_id}-{k}",
                  disabled=recording is None, on_click=recognize,
                  args=(lesson_id, k, audio_key, answer_key))
        note = st.session_state.get(f"voice-note-{lesson_id}-{k}")
        if note:
            st.caption(note)


def read_and_next(lesson_id: str, page_id: str, widget: str, last: int) -> None:
    core.set_read(PROGRESS, lesson_id, page_id, True)
    st.session_state.pop(f"read-{lesson_id}-{page_id}", None)
    move(widget, 1, last)


def reading_tab(program: dict, lesson: dict, state: dict) -> None:
    pages = core.pages_of(lesson)
    if not pages:
        st.info("В этом уроке нет нового чтения.")
        return
    books = program["books"]
    read = set(state["read"])
    lid = lesson["id"]
    pos = f"pos-{lid}"
    last = len(pages) - 1
    # Открываем запомненную страницу, а если её нет, первую непрочитанную.
    unread = next((i for i, (b, p, _) in enumerate(pages) if f"{b}:{p}" not in read), 0)
    preset(pos, core.pick(core.load_settings(SETTINGS).get(pos), range(len(pages)), unread))

    def label(i: int) -> str:
        b, p, kind = pages[i]
        extra = "" if kind == "основное" else " (дополнительно)"
        return f"{books[b][1]}, стр. {p}{extra}"

    st.selectbox("Страница", range(len(pages)), format_func=label, key=pos,
                 on_change=remember, args=(pos, pos))
    i = st.session_state[pos]
    book, page, _ = pages[i]
    page_id = f"{book}:{page}"

    left, middle, right = st.columns(3)
    left.button("← Назад", on_click=move, args=(pos, -1, last), disabled=i == 0,
                key=f"prev-{lid}")
    middle.button("Прочитано, дальше →", type="primary", on_click=read_and_next,
                  args=(lid, page_id, pos, last), key=f"next-{lid}")
    right.button("Пропустить →", on_click=move, args=(pos, 1, last), disabled=i == last,
                 key=f"skip-{lid}")
    check = f"read-{lid}-{page_id}"
    st.checkbox("Страница прочитана", value=page_id in read, key=check,
                on_change=save_read, args=(lid, page_id, check))

    if st.session_state.get("lesson_tutor"):
        try:
            book_id = reader().book_id_by_sha(books[book][0])
        except Exception as error:  # noqa: BLE001 - чтение урока важнее
            st.warning(f"Репетитор для этой страницы недоступен: {error}")
            book_id = None
        if book_id:
            workbench.open_page("lesson", book_id, page)
            workbench.render_page_workbench(
                reader(), render_page, st.session_state["dpi"], st.session_state["width"],
                "lesson", tutor=get_tutor(), local_only=st.session_state["tutor_local"],
                navigation=False)
            return

    pdf = core.find_pdf(DB_PATH, BASE_DIR, books[book][0])
    if pdf is None:
        st.error(f"Файл книги не найден: {books[book][1]} ({books[book][0]})")
        return
    image = render_page(str(pdf), page, st.session_state["dpi"])
    if image is None:
        st.error("В файле нет такой страницы.")
    else:
        st.image(image, width=st.session_state["width"])


def check_tab(lesson: dict, state: dict) -> None:
    lid = lesson["id"]
    st.caption("Сначала ответьте своими словами и без книги, затем откройте эталон.")
    for i, q in enumerate(lesson["questions"]):
        k = str(i)
        st.markdown(f"**{i + 1}. {q['text']}**")
        answer_key = f"ans-{lid}-{k}"
        preset(answer_key, state["answers"].get(k, ""))
        st.text_area("Ваш ответ", key=answer_key,
                     on_change=save_field, args=(lid, "answers", answer_key, k))
        voice_block(lid, k, answer_key)
        if not st.session_state.get(answer_key, "").strip():
            st.caption("Эталон откроется после ответа (Ctrl+Enter сохраняет).")
            continue
        with st.expander("Эталон и самооценка"):
            st.write(q["answer"] or "Эталона пока нет: сверьтесь с книгой.")
            if q["pages"]:
                st.caption(f"Страницы PDF: {q['pages']}")
            if q["note"]:
                st.caption(q["note"])
            grade_key = f"grade-{lid}-{k}"
            options = list(core.GRADES)
            saved = state["grades"].get(k)
            st.radio("Мой ответ", options, horizontal=True, key=grade_key,
                     index=options.index(saved) if saved in options else None,
                     on_change=save_field, args=(lid, "grades", grade_key, k))


def practice_tab(lesson: dict, state: dict) -> None:
    lid = lesson["id"]
    if lesson["practice"]:
        st.markdown(lesson["practice"])
        st.checkbox("Практика выполнена", value=state["practice_done"], key=f"pr-{lid}",
                    on_change=save_field, args=(lid, "practice_done", f"pr-{lid}"))
    else:
        st.info("Отдельного задания нет.")
    st.number_input("Потрачено часов на урок", 0.0, 100.0, float(state["hours"]), 0.5,
                    key=f"h-{lid}", on_change=save_field, args=(lid, "hours", f"h-{lid}"))
    st.text_area("Что было непонятно", value=state["notes"], key=f"n-{lid}",
                 on_change=save_field, args=(lid, "notes", f"n-{lid}"))


def settings_panel(saved: dict) -> None:
    appearance.panel(saved, SETTINGS)
    with st.sidebar.expander("⚙️ Настройки"):
        preset("voice_model", core.pick(saved.get("voice_model"), voice.MODELS,
                                        voice.DEFAULT_MODEL))
        st.selectbox("Распознавание речи", list(voice.MODELS), key="voice_model",
                     format_func=lambda m: f"{m}: {voice.MODELS[m]}",
                     on_change=remember, args=("voice_model", "voice_model"))
        preset("lesson_tutor", saved.get("lesson_tutor") is not False)
        st.checkbox("Репетитор и заметки в уроках", key="lesson_tutor",
                    on_change=remember, args=("lesson_tutor", "lesson_tutor"))
        preset("tutor_local", saved.get("tutor_local") is True)
        st.checkbox("Репетитор: только локальная модель", key="tutor_local",
                    on_change=remember, args=("tutor_local", "tutor_local"))


@st.cache_resource
def reader() -> ReaderService:
    return ReaderService(DB_PATH, BASE_DIR)


@st.cache_resource
def tutor_service() -> TutorService:
    return TutorService(reader(), TutorStorage(), CascadeLLMClient.from_env())


def get_tutor() -> TutorService | None:
    try:
        return tutor_service()
    except Exception as error:  # noqa: BLE001 - чтение работает и без репетитора
        st.sidebar.warning(f"Репетитор не запущен: {error}")
        return None


def main() -> None:
    st.set_page_config(page_title="AKB — Обучение", page_icon="🎓", layout="wide")
    try:
        program = core.load_program(PROGRAM)
        progress = core.load_progress(PROGRESS)
    except (OSError, ValueError) as error:
        st.error(f"Не удалось прочитать программу или прогресс: {error}")
        st.stop()
    if not DB_PATH.exists():
        st.error(f"База не найдена: {DB_PATH}")
        st.stop()

    lessons = {x["id"]: x for x in program["lessons"]}

    saved = core.load_settings(SETTINGS)
    preset("mode", core.pick(saved.get("mode"), MODES, MODES[0]))
    mode = st.sidebar.radio("Режим", MODES, key="mode",
                            on_change=remember, args=("mode", "mode"))
    if mode == MODES[1]:
        settings_panel(saved)
        free_read.render(reader(), render_page, st.session_state["dpi"],
                         st.session_state["width"], SETTINGS, tutor=get_tutor(),
                         local_only=st.session_state["tutor_local"])
        return

    groups = list(dict.fromkeys(x["group"] for x in program["lessons"]))
    preset("group", core.pick(saved.get("group"), groups, groups[0]))
    group = st.sidebar.radio("Раздел", groups, key="group",
                             on_change=remember, args=("group", "group"))
    ids = [i for i, x in lessons.items() if x["group"] == group]
    lesson_key = f"lesson-{group}"
    preset(lesson_key, core.pick(saved.get(lesson_key), ids, ids[0]))
    lid = st.sidebar.radio("Урок", ids, format_func=lambda i: lessons[i]["title"],
                           key=lesson_key, on_change=remember, args=(lesson_key, lesson_key))
    settings_panel(saved)
    for i in progress["lessons"]:
        if i in lessons:
            done = core.summary(lessons[i], core.lesson_state(progress, i))
            st.sidebar.caption(f"{lessons[i]['title']}: {done['verdict']}")
    lesson = lessons[lid]
    # Копия состояния для показа: сам просмотр урока ничего не записывает.
    state = core.lesson_state({"lessons": dict(progress["lessons"])}, lid)

    st.title(lesson["title"])
    s = core.summary(lesson, state)
    cols = st.columns(4)
    cols[0].metric("Страницы", f"{s['read']} / {s['pages']}")
    cols[1].metric("Ответы с оценкой", f"{s['graded']} / {s['questions']}")
    cols[2].metric("Самооценка", f"{s['score']}%")
    cols[3].metric("План, часов", lesson["hours"] or "—")
    st.caption(f"Статус: {s['verdict']}")

    read_t, check_t, practice_t, report_t = st.tabs(
        ["📖 Читать", "❓ Проверить себя", "🛠 Практика и отметки", "📋 Отчёт"])
    with read_t:
        reading_tab(program, lesson, state)
    with check_t:
        check_tab(lesson, state)
    with practice_t:
        practice_tab(lesson, state)
    with report_t:
        text = core.report(program, progress)
        st.download_button("Скачать отчёт для чата", text.encode("utf-8-sig"),
                           file_name="akb_report.txt")
        st.code(text, language=None)


main()
