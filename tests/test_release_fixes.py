import argparse
import sqlite3

from akb import api_intake, cli


def test_empty_override_is_accepted():
    assert api_intake.validate_override("metadata", {}) == {}
    assert api_intake.validate_override("package", {}) == {}


def _setup(tmp_path, monkeypatch, chroma_bytes=None):
    data = tmp_path / "data"
    chroma = data / "chroma"
    chroma.mkdir(parents=True)
    sqlite3.connect(data / "kb.sqlite3").close()
    if chroma_bytes is None:
        conn = sqlite3.connect(chroma / "chroma.sqlite3")
        conn.execute("CREATE TABLE t (x)")
        conn.commit()
        conn.close()
    else:
        (chroma / "chroma.sqlite3").write_bytes(chroma_bytes)
    monkeypatch.setattr(cli, "DATA_DIR", data)
    monkeypatch.setattr(cli, "DB_PATH", data / "kb.sqlite3")
    monkeypatch.setattr(cli, "CHROMA_DIR", chroma)
    return argparse.Namespace(with_chroma=True, prune=False, keep=0)


def test_backup_checks_chroma_copy(tmp_path, monkeypatch, capsys):
    assert cli.cmd_backup(_setup(tmp_path, monkeypatch)) == 0
    assert "Chroma integrity_check: ok" in capsys.readouterr().out


def test_backup_fails_on_broken_chroma(tmp_path, monkeypatch):
    args = _setup(tmp_path, monkeypatch, chroma_bytes=b"not a database" * 100)
    try:
        code = cli.cmd_backup(args)
    except sqlite3.DatabaseError:
        code = 1  # повреждённый файл: загрузка всё равно не начнётся
    assert code == 1
