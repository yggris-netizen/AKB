import json

import pytest

from akb import quarantine


def test_move_file_and_log(tmp_path):
    src = tmp_path / "a.pdf"
    src.write_bytes(b"x")
    root = tmp_path / "q"
    target = quarantine.move(src, "uploads", root, actor="127.0.0.1", note="n")
    assert not src.exists() and target.read_bytes() == b"x"
    assert target.parent.name == "uploads"
    log = (target.parent.parent / "actions.log").read_text(encoding="utf-8").strip().splitlines()
    record = json.loads(log[0])
    assert record["actor"] == "127.0.0.1" and record["from"] == str(src) and record["to"] == str(target)


def test_collision_gets_suffix(tmp_path):
    root = tmp_path / "q"
    for _ in range(2):
        f = tmp_path / "a.pdf"
        f.write_bytes(b"x")
        quarantine.move(f, "uploads", root)
    names = sorted(p.name for p in (next(root.iterdir()) / "uploads").iterdir())
    assert names == ["a.pdf", "a.pdf_2"]


def test_move_directory(tmp_path):
    d = tmp_path / "job"
    (d / "artifacts").mkdir(parents=True)
    (d / "artifacts" / "f").write_text("1")
    target = quarantine.move(d, "intake_jobs", tmp_path / "q")
    assert not d.exists() and (target / "artifacts" / "f").exists()


def test_missing_source(tmp_path):
    with pytest.raises(quarantine.QuarantineError):
        quarantine.move(tmp_path / "none", "uploads", tmp_path / "q")


def test_unavailable_root(tmp_path):
    f = tmp_path / "a.pdf"
    f.write_bytes(b"x")
    blocker = tmp_path / "file"
    blocker.write_text("x")
    with pytest.raises(quarantine.QuarantineError):
        quarantine.move(f, "uploads", blocker / "q")
    assert f.exists()
