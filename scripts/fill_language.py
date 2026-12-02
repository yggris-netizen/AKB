"""Заполняет язык у книг, где он не указан. Статус метаданных не меняется.

  python scripts\\fill_language.py            # dry-run: ничего не меняет
  python scripts\\fill_language.py --apply    # копия БД -> запись -> проверка

Язык определяется по служебным словам в чанках. Спорные случаи не записываются.
"""
import argparse
import re
import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from akb.config import DB_PATH  # noqa: E402
from akb.ingest import ingest_lock  # noqa: E402

EMPTY = "(language IS NULL OR trim(language) IN ('', 'unknown'))"
RU = {"и", "в", "не", "на", "что", "это", "для", "как", "по", "или", "из", "при"}
EN = {"the", "and", "of", "to", "is", "in", "that", "for", "with", "are", "this", "be"}
WORD = re.compile(r"[a-zа-яё]+")
BAD = re.compile("[�-\x00-\x08\x0b\x0c\x0e-\x1f]")


def ro():
    return sqlite3.connect(Path(DB_PATH).resolve().as_uri() + "?mode=ro", uri=True)


def detect(texts):
    """(язык или None, пояснение)."""
    ru = en = bad = chars = 0
    for t in texts:
        words = WORD.findall(t.lower())
        ru += sum(w in RU for w in words)
        en += sum(w in EN for w in words)
        bad += len(BAD.findall(t))
        chars += len(t)
    total = ru + en
    share = ru / total if total else 0.0
    note = f"русских служебных слов {share:.0%} из {total}, брак {bad / max(chars, 1):.1%}"
    if total < 200 or bad > 0.02 * chars:
        return None, note
    return ("ru" if share >= 0.7 else "en" if share <= 0.1 else None), note


def make_plan():
    plan = []
    with closing(ro()) as conn:
        books = conn.execute(
            f"SELECT book_id, title FROM books WHERE {EMPTY} ORDER BY title").fetchall()
        for book_id, title in books:
            texts = [r[0] or "" for r in conn.execute(
                "SELECT text FROM chunks WHERE chunk_id >= ? AND chunk_id < ?",
                (book_id + ":", book_id + ";"))]
            plan.append((book_id, title, *detect(texts)))
    return plan


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    plan = make_plan()
    for book_id, title, lang, note in plan:
        print(f"{lang or 'СПОРНО':<7} {book_id[:16]} {title}  [{note}]")
    todo = [(lang, book_id) for book_id, _, lang, _ in plan if lang]
    print(f"Без языка: {len(plan)}; будет записано: {len(todo)}; спорных: {len(plan) - len(todo)}")
    if not a.apply:
        print("DRY-RUN: ничего не изменено. Для записи добавьте --apply.")
        return 0
    if not todo:
        return 0
    with ingest_lock():
        db = Path(DB_PATH)
        copy = db.with_name(f"{db.name}.pre-language-{datetime.now():%Y-%m-%d_%H-%M-%S}")
        with closing(ro()) as src, closing(sqlite3.connect(copy)) as dst:
            src.backup(dst)
            check = dst.execute("PRAGMA integrity_check").fetchone()[0]
        if check != "ok":
            print(f"integrity_check копии: {check}. Ничего не записано.")
            return 1
        with closing(sqlite3.connect(db, timeout=30)) as conn:
            with conn:
                cur = conn.executemany(
                    f"UPDATE books SET language = ? WHERE book_id = ? AND {EMPTY}", todo)
                if cur.rowcount != len(todo):
                    raise SystemExit(f"изменено {cur.rowcount} из {len(todo)}, откат")
    with closing(ro()) as conn:
        counts = conn.execute(
            "SELECT language, COUNT(*) FROM books GROUP BY language ORDER BY 2 DESC").fetchall()
    print(f"ЗАПИСАНО: {len(todo)}; копия БД: {copy.name}")
    print("Языки в базе:", ", ".join(f"{k}={v}" for k, v in counts))
    return 0


if __name__ == "__main__":
    sys.exit(main())
