import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from akb import learning  # noqa: E402


def test_apply_changes_merges_and_keeps_old(tmp_path):
    path = tmp_path / "learning" / "progress.json"
    learning.apply_changes(path, "l1", pages={"Б:1": True}, answers={"0": "a"}, hours=1.0)
    state = learning.apply_changes(path, "l1", pages={"Б:2": True}, grades={"0": "верно"}, notes="n")
    assert state["read"] == ["Б:1", "Б:2"] and state["answers"] == {"0": "a"}
    assert state["grades"] == {"0": "верно"} and state["hours"] == 1.0 and state["notes"] == "n"
    state = learning.apply_changes(path, "l1", pages={"Б:1": False}, grades={"0": None}, practice_done=True)
    assert state["read"] == ["Б:2"] and state["grades"] == {} and state["practice_done"] is True
    assert "updated" in json.loads(path.read_text(encoding="utf-8"))["lessons"]["l1"]


def test_apply_changes_threads_do_not_lose_updates(tmp_path):
    path = tmp_path / "progress.json"
    errors = []

    def work(i):
        try:
            learning.apply_changes(path, "l1", answers={str(i): f"ответ {i}"})
        except Exception as error:  # noqa: BLE001
            errors.append(error)

    threads = [threading.Thread(target=work, args=(i,)) for i in range(12)]
    [t.start() for t in threads]
    [t.join() for t in threads]
    assert not errors
    answers = json.loads(path.read_text(encoding="utf-8"))["lessons"]["l1"]["answers"]
    assert len(answers) == 12


def test_broken_file_is_not_overwritten(tmp_path):
    path = tmp_path / "progress.json"
    path.write_text("{битый", encoding="utf-8")
    try:
        learning.apply_changes(path, "l1", hours=2)
    except ValueError:
        pass
    else:
        raise AssertionError("ожидалась ошибка чтения")
    assert path.read_text(encoding="utf-8") == "{битый"


def test_summary_tolerates_missing_fields():
    lesson = {"readings": [{"book": "Б", "from": 1, "to": 1, "kind": "основное"}], "questions": [{"text": "q"}]}
    assert learning.summary(lesson, {})["verdict"] == "в работе"
