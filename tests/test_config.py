import sqlite3
import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from akb import config
from akb import db as dbm
from akb import ingest


def test_relative_path_resolved_from_project_root():
    p = config.resolve_path("data/x.sqlite3")
    assert p.is_absolute()
    assert p == config.BASE_DIR / "data" / "x.sqlite3"


def test_absolute_path_kept(tmp_path):
    assert config.resolve_path(str(tmp_path)) == tmp_path


def test_config_paths_are_absolute():
    for p in (config.DATA_DIR, config.DB_PATH, config.CHROMA_DIR,
              config.INBOX_DIR, config.LIBRARY_DIR):
        assert p.is_absolute()


def test_dry_run_plan_works_with_relative_db_path(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr(dbm, "DB_PATH", Path("rel.sqlite3"))
    with closing(dbm.connect()):
        pass
    pdf = tmp_path / "a.pdf"
    pdf.write_bytes(b"%PDF-1.4 x")
    res = ingest.ingest_file(pdf, dry_run=True)
    assert res["status"] == "would_ingest_new"