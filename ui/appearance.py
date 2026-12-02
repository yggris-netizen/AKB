"""Оформление страницы: размеры текста и кнопок, поля, сохранение и сброс.

Пока значение базовое, правило CSS для него не добавляется: сброс возвращает
исходный вид Streamlit.
"""
from __future__ import annotations

from typing import NamedTuple

import streamlit as st

import learn_core as core


class Option(NamedTuple):
    name: str
    label: str
    low: int
    high: int
    default: int
    step: int
    help: str


GROUPS = {
    "Размеры": (
        Option("ui_font", "Размер шрифта, %", 80, 160, 100, 5,
               "Весь интерфейс: текст, меню, подписи."),
        Option("ui_button", "Размер кнопок, %", 80, 180, 100, 10,
               "Надпись и сама кнопка."),
    ),
    "Поля и границы": (
        Option("ui_margin", "Боковые поля страницы", 0, 10, 5, 1,
               "Чем меньше, тем шире рабочая область. На узком экране почти не влияет."),
        Option("ui_split", "Доля страницы книги, %", 35, 75, 55, 5,
               "Остальное занимает репетитор с заметками."),
        Option("ui_field", "Высота полей ввода, пикс.", 0, 500, 0, 20,
               "Поля ответа, вопроса и заметки. 0 — обычная высота."),
        Option("ui_border", "Толщина рамки полей", 0, 4, 0, 1,
               "0 — обычный вид."),
    ),
    "Страница книги": (
        Option("dpi", "Чёткость страницы", 80, 220, 130, 10, "Выше — резче и медленнее."),
        Option("width", "Ширина страницы", 400, 1400, 800, 50,
               "Не шире отведённой колонки."),
    ),
}
OPTIONS = tuple(option for group in GROUPS.values() for option in group)
DEFAULTS = {option.name: option.default for option in OPTIONS}


def css(values: dict) -> str:
    """Правила только для значений, отличных от базовых. Принимаются только числа."""
    v = {o.name: core.clamp(values.get(o.name), o.low, o.high, o.default) for o in OPTIONS}
    changed = {name for name, value in v.items() if value != DEFAULTS[name]}
    rules = []
    if "ui_font" in changed:
        rules.append(f"html {{ font-size: {v['ui_font']}% !important; }}")
    if "ui_button" in changed:
        k = v["ui_button"] / 100
        buttons = (".stButton button", ".stDownloadButton button", ".stFormSubmitButton button")
        rules.append(f"{', '.join(buttons)} {{ min-height: {2.5 * k:.2f}rem; "
                     f"padding: {0.25 * k:.2f}rem {0.75 * k:.2f}rem; }}")
        rules.append(f"{', '.join(b + ' p' for b in buttons)} "
                     f"{{ font-size: {k:.2f}rem !important; }}")
    if "ui_margin" in changed:
        rules.append('.block-container, [data-testid="stMainBlockContainer"] '
                     f"{{ padding-left: {v['ui_margin']}rem !important; "
                     f"padding-right: {v['ui_margin']}rem !important; }}")
    if "ui_field" in changed:
        rules.append(f".stTextArea textarea {{ height: {v['ui_field']}px !important; "
                     f"min-height: {v['ui_field']}px !important; }}")
    if "ui_border" in changed:
        rules.append(".stTextArea textarea, .stTextInput input, .stNumberInput input, "
                     '.stSelectbox [data-baseweb="select"] > div '
                     f"{{ border: {v['ui_border']}px solid rgba(128, 128, 128, 0.8) !important; }}")
    return "\n".join(rules)


def _remember(path, name: str) -> None:
    core.save_setting(path, name, st.session_state[name])


def reset(path) -> None:
    """Возвращает оформлению базовые значения; остальные настройки не трогает."""
    for name, value in DEFAULTS.items():
        st.session_state[name] = value
        core.save_setting(path, name, value)


def panel(saved: dict, path) -> None:
    """Блок настроек в боковой панели и применение оформления."""
    with st.sidebar.expander("🎨 Оформление"):
        for title, options in GROUPS.items():
            st.caption(title)
            for o in options:
                if o.name not in st.session_state:
                    st.session_state[o.name] = core.clamp(
                        saved.get(o.name), o.low, o.high, o.default)
                st.slider(o.label, o.low, o.high, step=o.step, key=o.name, help=o.help,
                          on_change=_remember, args=(path, o.name))
        st.button("Сбросить оформление", key="ui-reset", on_click=reset, args=(path,))
        st.caption("Изменения сохраняются сразу и действуют после перезапуска.")
    rules = css(st.session_state)
    if rules:
        st.markdown(f"<style>\n{rules}\n</style>", unsafe_allow_html=True)
