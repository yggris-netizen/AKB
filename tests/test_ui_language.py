from akb import api_v1
from akb.tutor import service as ts


def test_english_changes_prompt_and_cache_key():
    assert ts.system_prompt() == ts.SYSTEM
    english = ts.system_prompt("en")
    assert "answer in English" in english and "Отвечай по-русски" not in english
    assert "Outside the book:" in english and "Вне книги" not in english
    # ключи русского кэша не меняются, английские разборы хранятся отдельно
    assert ts.prompt_version() == ts.PROMPT_VERSION
    assert ts.prompt_version("concise") == f"{ts.PROMPT_VERSION}:concise"
    assert ts.prompt_version(None, "en") == f"{ts.PROMPT_VERSION}::en"
    assert ts.prompt_version("concise", "en") == f"{ts.PROMPT_VERSION}:concise:en"


def test_interface_language_defaults_to_russian():
    assert api_v1.UiPrefs().ui_language == "ru"
    assert api_v1.ExplainIn(book_id="b", page_num=1, mode="simple").language == "ru"
