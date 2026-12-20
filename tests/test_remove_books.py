import importlib.util
import json
import sqlite3
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "remove_books.py"
spec = importlib.util.spec_from_file_location("remove_books", SCRIPT)
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)


def project(tmp_path):
    root = tmp_path / "p"
    (root / "data" / "library").mkdir(parents=True)
    for b in ("a, ö", "keep"):
        (root / "data" / "library" / b).mkdir()
        (root / "data" / "library" / b / "source.pdf").write_bytes(b"x")
    con = sqlite3.connect(root / "data" / "knowledge_base.sqlite3")
    con.execute("CREATE TABLE books (book_id TEXT PRIMARY KEY, title TEXT)")
    con.execute("CREATE TABLE chunks (chunk_id INTEGER PRIMARY KEY, book_id TEXT, text TEXT)")
    con.execute("CREATE TABLE pages (id INTEGER PRIMARY KEY, book_id TEXT, n INTEGER)")
    con.execute("CREATE VIRTUAL TABLE chunks_fts USING fts5(text)")
    con.executemany("INSERT INTO books VALUES (?,?)", [("a, ö", "Manga"), ("keep", "Good")])
    for i, (b, t) in enumerate([("a, ö", "alpha"), ("a, ö", "beta"), ("keep", "gamma")], 1):
        con.execute("INSERT INTO chunks (chunk_id, book_id, text) VALUES (?,?,?)", (i, b, t))
        con.execute("INSERT INTO chunks_fts (rowid, text) VALUES (?,?)", (i, t))
    con.execute("INSERT INTO pages (book_id, n) VALUES ('a, ö', 1)")
    con.commit()
    con.close()
    return root


def counts(root):
    con = sqlite3.connect(root / "data" / "knowledge_base.sqlite3")
    r = (con.execute("SELECT COUNT(*) FROM books").fetchone()[0],
         con.execute("SELECT COUNT(*) FROM chunks").fetchone()[0],
         con.execute("SELECT COUNT(*) FROM chunks_fts").fetchone()[0],
         con.execute("SELECT COUNT(*) FROM pages").fetchone()[0])
    con.close()
    return r


def test_dry_run_changes_nothing(tmp_path):
    root = project(tmp_path)
    before = (root / "data" / "knowledge_base.sqlite3").read_bytes()
    assert mod.main(["--root", str(root), "--ids", "a, ö", "--skip-vectors"]) == 0
    assert (root / "data" / "knowledge_base.sqlite3").read_bytes() == before
    assert (root / "data" / "library" / "a, ö").exists()


def test_apply_and_restore(tmp_path):
    root = project(tmp_path)
    q = tmp_path / "q"
    assert mod.main(["--root", str(root), "--ids", "a, ö", "--skip-vectors", "--quarantine", str(q), "--apply"]) == 0
    assert counts(root) == (1, 1, 1, 0)
    assert not (root / "data" / "library" / "a, ö").exists()
    assert (q / "a, ö" / "source.pdf").exists()
    assert (root / "data" / "library" / "keep").exists()
    assert mod.main(["--root", str(root), "--restore", str(q / "journal.json")]) == 0
    assert counts(root)[:2] == (2, 3) and counts(root)[3] == 1
    assert (root / "data" / "library" / "a, ö" / "source.pdf").exists()


def test_unknown_id_stops_everything(tmp_path):
    root = project(tmp_path)
    assert mod.main(["--root", str(root), "--ids", "a, ö", "nope", "--skip-vectors", "--apply",
                     "--quarantine", str(tmp_path / "q")]) == 1
    assert counts(root) == (2, 3, 3, 1)


def test_chroma_backup_is_never_chosen(tmp_path):
    root = project(tmp_path)
    b = root / "data" / "backups" / "chroma.auto-1"
    b.mkdir(parents=True)
    (b / "chroma.sqlite3").write_bytes(b"")
    assert mod.find_chroma_dir(root) is None
    assert mod.main(["--root", str(root), "--ids", "a, ö"]) == 1
    assert mod.main(["--root", str(root), "--ids", "a, ö", "--chroma-dir", str(b)]) == 1
    real = root / "data" / "chroma"
    real.mkdir()
    (real / "chroma.sqlite3").write_bytes(b"")
    assert mod.find_chroma_dir(root) == real
