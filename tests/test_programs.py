import json

import pytest

from akb import learning, programs
from akb.programs import DEFAULT_ID, ProgramError, ProgramStore

PROGRAM = {"version": "t", "books": {}, "lessons": [
    {"id": "l1", "title": "Урок", "readings": [], "questions": [], "practice": ""}]}


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "learning"
    root.mkdir()
    default = tmp_path / "program.json"
    default.write_text(json.dumps(PROGRAM), encoding="utf-8")
    return ProgramStore(root, default)


def test_virtual_registry_without_file(store, tmp_path):
    assert [p.id for p in store.list()] == [DEFAULT_ID]
    assert store.active_id() == DEFAULT_ID
    program_id, paths = store.resolve(None)
    assert program_id == DEFAULT_ID
    assert paths.program == tmp_path / "program.json"
    assert paths.progress == tmp_path / "learning" / "progress.json"
    assert not store.registry_path.exists()


def test_register_and_activate(store):
    info = store.register("system_analysis", "Системный анализ", domain="sa", program=PROGRAM)
    assert info.available and info.status == "draft"
    assert [p.id for p in store.list()] == [DEFAULT_ID, "system_analysis"]
    assert store.active_id() == DEFAULT_ID
    store.activate("system_analysis")
    assert store.active_id() == "system_analysis"
    _, paths = store.resolve(None)
    assert paths.program == store.root / "programs" / "system_analysis" / "program.json"
    assert paths.progress == store.root / "programs" / "system_analysis" / "progress.json"
    assert store.resolve(DEFAULT_ID)[1].progress == store.root / "progress.json"


def test_progress_is_isolated(store):
    store.register("sa", "SA", program=PROGRAM)
    main = store.resolve(DEFAULT_ID)[1].progress
    other = store.resolve("sa")[1].progress
    learning.apply_changes(main, "l1", hours=3)
    learning.apply_changes(other, "l1", hours=5, notes="другая программа")
    assert learning.load_progress(main)["lessons"]["l1"]["hours"] == 3
    assert learning.load_progress(other)["lessons"]["l1"]["hours"] == 5
    assert learning.load_progress(main)["lessons"]["l1"]["notes"] == ""


@pytest.mark.parametrize("bad", ["../x", "A", "a b", "-a", "x" * 41, "a/b", "a\\b", ".."])
def test_bad_ids_rejected(store, bad):
    with pytest.raises(ProgramError) as error:
        store.resolve(bad)
    assert error.value.status == 422
    with pytest.raises(ProgramError):
        store.activate(bad)
    with pytest.raises(ProgramError):
        store.register(bad, "x")


def test_unknown_program_is_404(store):
    with pytest.raises(ProgramError) as error:
        store.resolve("nope")
    assert error.value.status == 404
    with pytest.raises(ProgramError) as error:
        store.activate("nope")
    assert error.value.status == 404


def test_register_conflicts(store):
    store.register("sa", "SA", program=PROGRAM)
    with pytest.raises(ProgramError) as error:
        store.register("sa", "SA again")
    assert error.value.status == 409
    with pytest.raises(ProgramError):
        store.register(DEFAULT_ID, "x")
    with pytest.raises(ProgramError):
        store.register("ok", "x", status="weird")


def test_register_does_not_overwrite_program_file(store):
    store.register("sa", "SA", program=PROGRAM)
    file = store.root / "programs" / "sa" / "program.json"
    file.write_text('{"mine": true}', encoding="utf-8")
    store2 = ProgramStore(store.root, store.default_program)
    with pytest.raises(ProgramError):
        store2.register("sa", "SA", program=PROGRAM)
    assert json.loads(file.read_text(encoding="utf-8")) == {"mine": True}


def test_folder_without_registry_entry_is_discovered(store):
    folder = store.root / "programs" / "drop_in"
    folder.mkdir(parents=True)
    (folder / "program.json").write_text(json.dumps(PROGRAM), encoding="utf-8")
    (store.root / "programs" / "empty").mkdir()
    ids = [p.id for p in store.list()]
    assert ids == [DEFAULT_ID, "drop_in"]
    store.activate("drop_in")
    assert store.active_id() == "drop_in"


def test_active_falls_back_when_file_disappears(store):
    store.register("sa", "SA", program=PROGRAM)
    store.activate("sa")
    (store.root / "programs" / "sa" / "program.json").unlink()
    assert store.active_id() == DEFAULT_ID
    with pytest.raises(ProgramError) as error:
        store.activate("sa")
    assert error.value.status == 404


def test_corrupt_registry_is_not_overwritten(store):
    store.registry_path.write_text("{ не json", encoding="utf-8")
    with pytest.raises(ProgramError) as error:
        store.list()
    assert error.value.status == 500
    with pytest.raises(ProgramError):
        store.register("sa", "SA", program=PROGRAM)
    assert store.registry_path.read_text(encoding="utf-8") == "{ не json"
    assert not (store.root / "programs" / "sa").exists()


def test_registry_keeps_backup_and_utf8(store):
    store.register("sa", "Системный анализ", program=PROGRAM)
    store.activate("sa")
    assert "Системный анализ" in store.registry_path.read_text(encoding="utf-8")
    assert store.registry_path.with_suffix(".bak").exists()


def test_missing_default_program_marked_unavailable(tmp_path):
    root = tmp_path / "learning"
    store = ProgramStore(root, tmp_path / "absent.json")
    assert store.list()[0].available is False
    assert store.active_id() == DEFAULT_ID


def test_default_id_constant():
    assert programs.valid_id(DEFAULT_ID)
