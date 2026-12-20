"""Ротация резервных копий: одна в data/backups и одна на E:.

  .\\.venv\\Scripts\\python.exe scripts\\rotate_backups.py           пробный прогон
  .\\.venv\\Scripts\\python.exe scripts\\rotate_backups.py --apply   выполнить

В набор входят основная БД, векторы Chroma и данные обучения (data/learning).
Старые копии удаляются только после проверки новых: в проекте и на E:.
Основная база открывается только на чтение.
"""
from __future__ import annotations

import argparse
import hashlib
import os
import re
import shutil
import sqlite3
import stat
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

STAMP_RE = r"\d{4}-\d{2}-\d{2}_\d{2}-\d{2}-\d{2}"
DB_NAME = "knowledge_base.sqlite3"
# Только эти имена скрипт считает копиями и вправе удалить.
LOCAL_COPY = re.compile(
    rf"^(?:{re.escape(DB_NAME)}\.(?:auto|backup)-{STAMP_RE}"
    rf"|(?:chroma|user)\.(?:auto|backup)-{STAMP_RE})$")
STRAY_COPY = re.compile(rf"^{re.escape(DB_NAME)}\.(?:bak_[\d_]+|pre-[\w.-]+)$")
EXTERNAL_SET = re.compile(rf"^{STAMP_RE}$")
SKIP_USER = ("-wal", "-shm", "-journal", ".tmp")
# Кэши интерфейса пересоздаются сами и в копии не нужны.
SKIP_DIRS = ("covers_cache", "page_renders_cache")


def digest(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while block := f.read(1 << 20):
            h.update(block)
    return h.hexdigest()


def size_of(path: Path) -> int:
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file())


def remove(path: Path) -> None:
    if not path.is_dir():
        os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
        path.unlink()
        return

    def force(func, name, _):
        os.chmod(name, stat.S_IWRITE | stat.S_IREAD)
        func(name)

    shutil.rmtree(path, onerror=force)


def read_only(path: Path) -> sqlite3.Connection:
    return sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)


def counts(path: Path) -> tuple[int, int]:
    """(книг, фрагментов); заодно проверка целостности файла."""
    with closing(read_only(path)) as conn:
        result = conn.execute("PRAGMA integrity_check").fetchone()[0]
        if result != "ok":
            raise RuntimeError(f"{path.name}: integrity_check = {result}")
        return (conn.execute("SELECT COUNT(*) FROM books").fetchone()[0],
                conn.execute("SELECT COUNT(*) FROM chunks").fetchone()[0])


def copy_sqlite(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    with closing(read_only(src)) as source, closing(sqlite3.connect(dst)) as target:
        source.backup(target)


def copy_file(src: Path, dst: Path) -> None:
    dst.parent.mkdir(parents=True, exist_ok=True)
    shutil.copy2(src, dst)
    if digest(src) != digest(dst):
        raise RuntimeError(f"копия не совпадает с оригиналом: {dst}")


def copy_tree(src: Path, dst: Path) -> None:
    dst.mkdir(parents=True, exist_ok=True)
    for path in sorted(src.rglob("*")):
        if path.is_file():
            copy_file(path, dst / path.relative_to(src))


def user_files(learning: Path) -> list[Path]:
    if not learning.is_dir():
        return []
    return [p for p in sorted(learning.rglob("*"))
            if p.is_file() and not p.name.endswith(SKIP_USER)
            and not any(part in SKIP_DIRS for part in p.relative_to(learning).parts)]


def old_copies(data: Path, external: Path, stamp: str) -> list[Path]:
    """Копии прежних наборов. Новый набор в список не попадает."""
    found = []
    backups = data / "backups"
    if backups.is_dir():
        found += [p for p in sorted(backups.iterdir())
                  if LOCAL_COPY.match(p.name) and not p.name.endswith(stamp)]
    found += [p for p in sorted(data.iterdir()) if p.is_file() and STRAY_COPY.match(p.name)]
    if (external / "db").is_dir():
        found += [p for p in sorted((external / "db").iterdir())
                  if p.is_dir() and EXTERNAL_SET.match(p.name) and p.name != stamp]
    return found


def unknown_items(data: Path, external: Path) -> list[Path]:
    found = []
    if (data / "backups").is_dir():
        found += [p for p in (data / "backups").iterdir() if not LOCAL_COPY.match(p.name)]
    if (external / "db").is_dir():
        found += [p for p in (external / "db").iterdir()
                  if not (p.is_dir() and EXTERNAL_SET.match(p.name))]
    return sorted(found)


def previous_counts(data: Path):
    """Счётчики самой свежей локальной копии или None."""
    copies = sorted((data / "backups").glob(f"{DB_NAME}.auto-*"),
                    key=lambda p: p.name) if (data / "backups").is_dir() else []
    if not copies:
        return None
    try:
        return counts(copies[-1])
    except (sqlite3.Error, RuntimeError):
        return None


def rotate(data: Path, db: Path, chroma: Path, external: Path, apply: bool = False,
           allow_shrink: bool = False, stamp: str | None = None, say=print) -> int:
    stamp = stamp or datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
    if not db.is_file() or not chroma.is_dir():
        say(f"ОСТАНОВЛЕНО: не найдены база {db} или векторы {chroma}")
        return 1
    if (data / ".ingest.lock").exists():
        say("ОСТАНОВЛЕНО: есть data/.ingest.lock, идёт импорт или прошлый оборвался")
        return 1
    if not external.is_dir():
        say(f"ОСТАНОВЛЕНО: нет папки внешней копии {external} (подключён ли диск?)")
        return 1
    try:
        now = counts(db)
        before = previous_counts(data)
        say(f"База: книг {now[0]}, фрагментов {now[1]}, целостность ok")
        if before and (now[0] < before[0] or now[1] < before[1]) and not allow_shrink:
            say(f"ОСТАНОВЛЕНО: в базе меньше, чем в прошлой копии (там книг {before[0]}, "
                f"фрагментов {before[1]}). Старые копии не тронуты. Если уменьшение "
                "намеренное, добавьте --allow-shrink.")
            return 1

        users = user_files(data / "learning")
        need = db.stat().st_size + size_of(chroma) + sum(p.stat().st_size for p in users)
        for place in (data, external):
            free = shutil.disk_usage(place).free
            if free < need * 1.1:
                say(f"ОСТАНОВЛЕНО: на диске с {place} свободно {free / 1e9:.2f} ГБ, "
                    f"нужно около {need * 1.1 / 1e9:.2f} ГБ")
                return 1

        local = data / "backups"
        remote = external / "db" / stamp
        new_db = local / f"{DB_NAME}.auto-{stamp}"
        new_chroma = local / f"chroma.auto-{stamp}"
        new_user = local / f"user.auto-{stamp}"
        if any(p.exists() for p in (new_db, new_chroma, new_user, remote)):
            say(f"ОСТАНОВЛЕНО: набор {stamp} уже существует")
            return 1
        say(f"\nНовый набор {stamp}, {need / 1e9:.2f} ГБ:")
        say(f"  {local}")
        say(f"  {remote}")
        say(f"  данные обучения: {', '.join(p.name for p in users) or 'пока нет'}")

        if apply:
            copy_sqlite(db, new_db)
            if counts(new_db) != now:
                raise RuntimeError("счётчики новой копии не совпали с базой")
            copy_tree(chroma, new_chroma)
            new_user.mkdir(parents=True)
            for path in users:
                target = new_user / path.relative_to(data / "learning")
                if path.suffix == ".sqlite3":
                    copy_sqlite(path, target)
                else:
                    copy_file(path, target)
            copy_file(new_db, remote / new_db.name)
            copy_tree(new_chroma, remote / new_chroma.name)
            copy_tree(new_user, remote / new_user.name)
            say("  копии созданы и сверены")

        old = old_copies(data, external, stamp)
        say(f"\n{'Удаляются' if apply else 'Будут удалены'} старые копии: {len(old)}")
        for path in old:
            say(f"  {size_of(path) / 1048576:9.1f} МБ  {path}")
            if apply:
                remove(path)
        extra = unknown_items(data, external)
        if extra:
            say("\nНе опознаны и не тронуты:")
            for path in extra:
                say(f"  {path}")
    except (OSError, RuntimeError, sqlite3.Error) as error:
        say(f"\nОСТАНОВЛЕНО: {error}")
        return 1
    say("\nРежим: " + ("ВЫПОЛНЕНО" if apply else "ПРОБНЫЙ ПРОГОН, ничего не изменено"))
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Ротация двух резервных копий AKB")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--allow-shrink", action="store_true")
    args = parser.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
    from akb.config import CHROMA_DIR, DATA_DIR, DB_PATH

    external = Path(os.getenv("AKB_BACKUP_E", str(Path.home() / "akb_backup")))
    return rotate(DATA_DIR, DB_PATH, CHROMA_DIR, external,
                  apply=args.apply, allow_shrink=args.allow_shrink)


if __name__ == "__main__":
    sys.exit(main())
