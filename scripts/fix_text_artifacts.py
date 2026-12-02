"""Чистит артефакты PDF в чанках: SQLite, FTS и Chroma.

  python scripts\\fix_text_artifacts.py            # dry-run: ничего не меняет
  python scripts\\fix_text_artifacts.py --apply    # векторы -> бэкап -> запись -> проверка

Правила:
  1. все книги: слитные буквы U+FB00..U+FB06 заменяются обычными;
  2. «Фулстек-тестирование»: удаляется ссылка https://t.me/javalib;
  3. «Регулярные выражения»: U+0013 перед переносом строки склеивает слово,
     в остальных местах это дефис; U+0002 это дефис; U+F8EE и U+F8FB это угловые скобки.
Чанки, которые после очистки стали бы пустыми, не меняются.
chunk_id и метаданные остаются прежними, PDF и book.md не трогаются.
Порядок записи: Chroma, затем SQLite. Повторный запуск --apply доделывает работу.
"""
import argparse
import math
import re
import shutil
import sqlite3
import sys
import tempfile
import time
import unicodedata
from collections import Counter
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import chromadb  # noqa: E402

from akb import cli  # noqa: E402
from akb.config import CHROMA_DIR, DB_PATH  # noqa: E402
from akb.index import _generate_embeddings  # noqa: E402
from akb.ingest import ingest_lock  # noqa: E402

COLLECTION = "textbooks"
BATCH = 500
SAMPLE = 20          # чанков для проверки модели и оценки времени
MIN_COSINE = 0.99    # старый вектор и пересчитанный для того же текста


def ro():
    return sqlite3.connect(Path(DB_PATH).resolve().as_uri() + "?mode=ro", uri=True)


def batches(items):
    for i in range(0, len(items), BATCH):
        yield items[i:i + BATCH]


def cosine(a, b):
    dot = sum(x * y for x, y in zip(a, b))
    norm = math.sqrt(sum(x * x for x in a)) * math.sqrt(sum(y * y for y in b))
    return dot / norm if norm else 0.0


FULLSTACK = "pdf_6ab0080a40f5"
FRIEDL = "pdf_6a80b1203d93"
LIGATURE = re.compile("[\ufb00-\ufb06]")
LINK = re.compile(r"\s*https://t\.me/javalib")
BREAK = re.compile("\x13\n(?=[а-яёa-z])")


def clean(chunk_id, text):
    """Возвращает (новый текст, названия сработавших правил)."""
    rules = []

    def step(name, new):
        nonlocal text
        if new != text:
            rules.append(name)
            text = new

    step("слитные буквы", LIGATURE.sub(lambda m: unicodedata.normalize("NFKC", m.group()), text))
    if chunk_id.startswith(FULLSTACK):
        step("ссылка t.me", LINK.sub("", text))
    if chunk_id.startswith(FRIEDL):
        step("Фридл: склейка переносов", BREAK.sub("", text))
        step("Фридл: дефисы", text.replace("\x13", "-").replace("\x02", "-"))
        step("Фридл: скобки", text.replace("\uf8ee", "\u231c").replace("\uf8fb", "\u231f"))
    return text, rules


def scan():
    """(план [(chunk_id, старый, новый)], правила по чанкам, число пропущенных пустых)."""
    plan, used, empty = [], {}, 0
    with closing(ro()) as conn:
        for cid, old in conn.execute("SELECT chunk_id, text FROM chunks ORDER BY chunk_id"):
            new, rules = clean(cid, old or "")
            if not rules:
                continue
            if not new.strip():
                empty += 1
                continue
            plan.append((cid, old, new))
            used[cid] = rules
    return plan, used, empty


def load_plan():
    return scan()[0]


def check_chroma(path, plan):
    """Все ли чанки есть в Chroma и совпадает ли модель векторов. Возвращает список проблем."""
    col = chromadb.PersistentClient(path=str(path)).get_collection(COLLECTION)
    old = {cid: text for cid, text, _ in plan}
    new = {cid: text for cid, _, text in plan}
    found, differ = set(), 0
    for part in batches([p[0] for p in plan]):
        got = col.get(ids=part, include=["documents"])
        for cid, doc in zip(got["ids"], got["documents"]):
            found.add(cid)
            if doc not in (old[cid], new[cid]):
                differ += 1
    problems = []
    if len(found) != len(plan):
        problems.append(f"нет в Chroma: {len(plan) - len(found)} чанков")
    if differ:
        problems.append(f"текст в Chroma отличается от SQLite: {differ} чанков")

    step = max(1, len(plan) // SAMPLE)
    ids = [p[0] for p in plan[::step][:SAMPLE] if p[0] in found]
    if ids:
        got = col.get(ids=ids, include=["documents", "embeddings"])
        started = time.time()
        fresh = _generate_embeddings(list(got["documents"]))
        seconds = (time.time() - started) / len(ids)
        sims = [cosine(a, b) for a, b in zip(got["embeddings"], fresh)]
        print(f"Проверка модели на {len(ids)} чанках: косинус мин. {min(sims):.4f}, "
              f"размерность {len(fresh[0])}")
        print(f"Оценка времени пересчёта: около {seconds * len(plan) / 60:.0f} мин "
              "(грубо, по малой выборке)")
        if min(sims) < MIN_COSINE:
            problems.append("пересчитанные векторы не совпадают с сохранёнными: "
                            "другая модель или другие настройки")
    return problems


def report(plan, used, empty):
    books = {cid.rsplit(":", 1)[0] for cid, _, _ in plan}
    print(f"Чанков к изменению: {len(plan)}, книг: {len(books)}")
    print(f"Не меняются, так как стали бы пустыми: {empty}")
    counts = Counter(r for rules in used.values() for r in rules)
    for name, n in counts.items():
        print(f"  {name}: {n} чанков")
        examples = [p for p in plan if name in used[p[0]]]
        for cid, old, new in examples[:: max(1, len(examples) // 3)][:3]:
            pos = next((i for i, (x, y) in enumerate(zip(old, new)) if x != y), len(new))
            for label, t in (("было ", old), ("стало", new)):
                piece = t[max(0, pos - 40):pos + 40].replace("\n", "\\n")
                piece = re.sub("[\x00-\x1f\ue000-\uf8ff]", lambda m: f"[{ord(m.group()):04X}]", piece)
                print(f"      {label}: {piece}")


def apply(plan):
    total = len(plan)
    print(f"Пересчёт векторов ({total}), база пока не меняется...")
    vectors = []
    for part in batches(plan):
        vectors += _generate_embeddings([p[2] for p in part])
        print(f"  {len(vectors)}/{total}", flush=True)
    if len(vectors) != total:
        print("Число векторов не совпало с числом чанков. Ничего не записано.")
        return 1

    with ingest_lock():
        if load_plan() != plan:
            print("База изменилась во время пересчёта. Ничего не записано.")
            return 1
        if cli.main(["backup", "--with-chroma"]) != 0:
            print("Бэкап не выполнен. Ничего не записано.")
            return 1

        print("Запись в Chroma...")
        col = chromadb.PersistentClient(path=str(CHROMA_DIR)).get_collection(COLLECTION)
        for i in range(0, total, BATCH):
            part = plan[i:i + BATCH]
            col.update(ids=[p[0] for p in part], documents=[p[2] for p in part],
                       embeddings=vectors[i:i + BATCH])

        print("Запись в SQLite и FTS...")
        with closing(sqlite3.connect(DB_PATH, timeout=30)) as conn:
            with conn:  # одна транзакция
                conn.execute("BEGIN IMMEDIATE")
                rowids = {}
                for rowid, cid in conn.execute("SELECT rowid, chunk_id FROM chunks_fts"):
                    rowids.setdefault(cid, []).append(rowid)
                bad = [p[0] for p in plan if len(rowids.get(p[0], [])) != 1]
                if bad:
                    raise SystemExit(f"FTS: не ровно одна строка у {len(bad)} чанков, откат SQLite")
                conn.executemany("UPDATE chunks SET text = ? WHERE chunk_id = ?",
                                 [(new, cid) for cid, _, new in plan])
                conn.executemany("UPDATE chunks_fts SET text = ? WHERE rowid = ?",
                                 [(new, rowids[cid][0]) for cid, _, new in plan])

        print("=== Проверка ===")
        new = {cid: text for cid, _, text in plan}
        mismatch = 0
        for part in batches(list(new)):
            got = col.get(ids=part, include=["documents"])
            mismatch += len(part) - sum(new[c] == d for c, d in zip(got["ids"], got["documents"]))
    with closing(ro()) as conn:
        fts = dict(conn.execute("SELECT chunk_id, text FROM chunks_fts"))
        integrity = conn.execute("PRAGMA integrity_check").fetchone()[0]
    left = len(load_plan())
    fts_bad = sum(fts.get(c) != t for c, t in new.items())
    print(f"Осталось к очистке: {left}")
    print(f"FTS, несовпадений текста: {fts_bad}")
    print(f"Chroma, несовпадений текста: {mismatch}")
    print(f"integrity_check: {integrity}")
    ok = left == 0 and fts_bad == 0 and mismatch == 0 and integrity == "ok"
    print("ГОТОВО" if ok else "ПРОВЕРКА НЕ ПРОЙДЕНА")
    return 0 if ok else 1


def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8")
        except Exception:  # noqa: BLE001
            pass

    plan, used, empty = scan()
    if not plan:
        print("Исправлять нечего.")
        return 0
    report(plan, used, empty)

    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        work = Path(tmp) / "chroma"
        print("Копирую Chroma во временную папку для проверки...")
        shutil.copytree(CHROMA_DIR, work)
        problems = check_chroma(work, plan)
    for p in problems:
        print("ПРОБЛЕМА:", p)
    if problems:
        print("Остановка, ничего не изменено.")
        return 1

    if not a.apply:
        print("\nDRY-RUN: ничего не изменено. Для записи добавьте --apply.")
        return 0
    return apply(plan)


if __name__ == "__main__":
    sys.exit(main())
