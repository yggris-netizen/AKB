import sqlite3
import sys
from contextlib import closing
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import rotate_backups as rb  # noqa: E402

OLD = "2026-01-01_10-00-00"
NEW = "2026-02-02_10-00-00"


def make_db(path, chunks=3):
    with closing(sqlite3.connect(path)) as conn:
        conn.executescript("CREATE TABLE books(book_id TEXT); CREATE TABLE chunks(chunk_id TEXT);")
        conn.execute("INSERT INTO books VALUES ('b')")
        conn.executemany("INSERT INTO chunks VALUES (?)", [(str(i),) for i in range(chunks)])
        conn.commit()


@pytest.fixture
def env(tmp_path):
    data, external = tmp_path / "data", tmp_path / "ext"
    (data / "chroma" / "seg").mkdir(parents=True)
    (data / "chroma" / "seg" / "v.bin").write_bytes(b"vectors")
    (data / "learning").mkdir()
    (data / "learning" / "progress.json").write_text('{"lessons": {}}', encoding="utf-8")
    (data / "learning" / "progress.tmp").write_text("x", encoding="utf-8")
    make_db(data / rb.DB_NAME)
    backups = data / "backups"
    backups.mkdir()
    make_db(backups / f"{rb.DB_NAME}.auto-{OLD}")
    (backups / f"chroma.auto-{OLD}").mkdir()
    (backups / "my_notes.txt").write_text("keep", encoding="utf-8")
    (data / f"{rb.DB_NAME}.bak_20260101_100000_000001").write_bytes(b"old")
    (external / "db" / OLD).mkdir(parents=True)
    (external / "db" / "hand-made").mkdir()
    (external / "library").mkdir()
    return data, external


def run(env, **kw):
    data, external = env
    log = []
    code = rb.rotate(data, data / rb.DB_NAME, data / "chroma", external,
                     stamp=NEW, say=log.append, **kw)
    return code, "\n".join(log)


def snapshot(root):
    return {p.relative_to(root).as_posix(): p.read_bytes() if p.is_file() else None
            for p in root.rglob("*")}


def test_dry_run_changes_nothing(env, tmp_path):
    before = snapshot(tmp_path)
    code, log = run(env)
    assert code == 0 and "ПРОБНЫЙ ПРОГОН" in log
    assert snapshot(tmp_path) == before


def test_apply_leaves_one_set_in_each_place(env):
    data, external = env
    db_hash = rb.digest(data / rb.DB_NAME)
    code, log = run(env, apply=True)
    assert code == 0, log
    assert sorted(p.name for p in (data / "backups").iterdir()) == [
        f"chroma.auto-{NEW}", f"{rb.DB_NAME}.auto-{NEW}", "my_notes.txt", f"user.auto-{NEW}"]
    assert sorted(p.name for p in (external / "db").iterdir()) == [NEW, "hand-made"]
    assert (external / "db" / NEW / f"chroma.auto-{NEW}" / "seg" / "v.bin").read_bytes() == b"vectors"
    users = external / "db" / NEW / f"user.auto-{NEW}"
    assert [p.name for p in users.iterdir()] == ["progress.json"]
    assert not list(data.glob("*.bak_*"))
    assert (external / "library").is_dir()
    assert rb.digest(data / rb.DB_NAME) == db_hash


def test_wal_notes_database_is_copied_with_data(env):
    data, external = env
    notes = data / "learning" / "tutor_notes.sqlite3"
    with closing(sqlite3.connect(notes)) as live:
        live.execute("PRAGMA journal_mode=WAL")
        live.execute("CREATE TABLE n(t TEXT)")
        live.execute("INSERT INTO n VALUES ('x')")
        live.commit()
        code, log = run(env, apply=True)
    assert code == 0, log
    copy = external / "db" / NEW / f"user.auto-{NEW}" / "tutor_notes.sqlite3"
    with closing(sqlite3.connect(copy)) as conn:
        assert conn.execute("SELECT t FROM n").fetchall() == [("x",)]


def test_no_external_disk_keeps_old_copies(env, tmp_path):
    data, _ = env
    before = snapshot(tmp_path)
    code, log = run((data, tmp_path / "absent"), apply=True)
    assert code == 1 and snapshot(tmp_path) == before


def test_shrunk_database_is_refused(env):
    data, external = env
    (data / rb.DB_NAME).unlink()
    make_db(data / rb.DB_NAME, chunks=1)
    code, log = run(env, apply=True)
    assert code == 1 and "меньше" in log
    assert (external / "db" / OLD).is_dir()
    assert run(env, apply=True, allow_shrink=True)[0] == 0


def test_failed_external_copy_keeps_old_copies(env, monkeypatch):
    data, external = env
    real = rb.copy_file

    def broken(src, dst):
        if external in dst.parents:
            raise OSError("диск отключён")
        real(src, dst)

    monkeypatch.setattr(rb, "copy_file", broken)
    code, _ = run(env, apply=True)
    assert code == 1
    assert (external / "db" / OLD).is_dir()
    assert (data / "backups" / f"{rb.DB_NAME}.auto-{OLD}").is_file()


def test_ingest_lock_blocks(env):
    (env[0] / ".ingest.lock").write_text("", encoding="utf-8")
    assert run(env, apply=True)[0] == 1


def test_ui_caches_are_not_backed_up(env):
    data, external = env
    for cache in ("covers_cache", "page_renders_cache"):
        (data / "learning" / cache).mkdir()
        (data / "learning" / cache / "x.png").write_bytes(b"png")
    (data / "learning" / "ui_prefs.json").write_text("{}", encoding="utf-8")
    code, log = run(env, apply=True)
    assert code == 0, log
    user = data / "backups" / f"user.auto-{NEW}"
    names = sorted(p.relative_to(user).as_posix() for p in user.rglob("*") if p.is_file())
    assert "ui_prefs.json" in names
    assert not any("cache" in n for n in names), names
