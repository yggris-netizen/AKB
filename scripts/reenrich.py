"""Повторное заполнение метаданных у книг с заглушкой «Неизвестно…». Приём не повторяется.
  python scripts/reenrich.py            # спросить модель, показать и сохранить предложения
  python scripts/reenrich.py --apply    # бэкап БД и запись ровно того, что было показано"""
import argparse
import json
import sqlite3
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from akb import cli  # noqa: E402
from akb.config import DATA_DIR, DB_PATH, resolve_path  # noqa: E402
from akb.enrich import enrich_book  # noqa: E402
from akb.ingest import _metadata_status  # noqa: E402
from akb.metacheck import detect_language, is_placeholder_title  # noqa: E402

PLAN = ROOT / "audit" / "reenrich.json"
WHERE = "metadata_status <> 'manual_confirmed' AND title LIKE 'Неизвестно%'"


def propose() -> list[dict]:
    uri = Path(DB_PATH).resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as conn:
        rows = conn.execute(f"SELECT book_id, markdown_path FROM books WHERE {WHERE}").fetchall()
    plan = []
    print(f"Книг с заглушкой: {len(rows)}")
    for book_id, md_path in rows:
        path = resolve_path(md_path) if md_path else None
        if path is None or not Path(path).is_file():
            print(f"{book_id[-12:]}: нет book.md")
            continue
        markdown = Path(path).read_text(encoding="utf-8")
        meta = enrich_book(book_id, markdown)
        if is_placeholder_title(meta.title):
            print(f"{book_id[-12:]}: снова не удалось")
            continue
        if meta.language not in ("ru", "en"):
            meta.language = detect_language(markdown[:30000])
        status, reasons = _metadata_status(meta, markdown)
        item = {"book_id": book_id, "title": meta.title, "authors": ", ".join(meta.authors),
                "year": meta.year, "language": meta.language, "metadata_status": status,
                "needs_review": 0 if status == "auto_confirmed" else 1,
                "status_reason": "; ".join(reasons) or None}
        plan.append(item)
        print(f"\n{book_id[-12:]}: {item['title']} | {item['authors']} | {item['year']}"
              f" | {status} {item['status_reason'] or ''}")
    return plan


def apply(plan: list[dict]) -> int:
    if cli.main(["backup"]) != 0:
        print("Бэкап не удался, запись отменена")
        return 1
    with closing(sqlite3.connect(DB_PATH)) as conn, conn:
        written = 0
        for item in plan:
            fields = [k for k in item if k != "book_id"]
            sets = ", ".join(f"{k} = ?" for k in fields)
            written += conn.execute(
                f"UPDATE books SET {sets}, updated_at = CURRENT_TIMESTAMP "
                f"WHERE book_id = ? AND {WHERE}",
                [*(item[k] for k in fields), item["book_id"]]).rowcount
    print(f"записано: {written} из {len(plan)}")
    return 0


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if (Path(DATA_DIR) / ".ingest.lock").exists():
        print("Идёт приём (или остался .ingest.lock). Дождитесь окончания")
        return 2
    if a.apply:
        if not PLAN.is_file():
            print("Сначала запустите без --apply")
            return 2
        return apply(json.loads(PLAN.read_text(encoding="utf-8")))
    plan = propose()
    PLAN.parent.mkdir(exist_ok=True)
    PLAN.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"\nПредложений: {len(plan)}. В базу ничего не записано. Файл: {PLAN}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
