"""Ставит книге признак качества текста (quality_status). Меняет это поле и updated_at.

Статусы: text_defects | ocr_unreliable | excluded | none (снять признак).
text_defects книгу из поиска не скрывает, поэтому не заменяет скрывающие статусы
ocr_unreliable и excluded: такая замена вернула бы книгу в поиск.
Без --apply ничего не меняет: показывает план.
С --apply: сначала копия БД через sqlite backup + integrity_check, затем UPDATE.

Примеры (PowerShell):
  python scripts\\set_quality.py text_defects 9c755f20e687
  python scripts\\set_quality.py text_defects 9c755f20e687 --apply
"""
import argparse
import sqlite3
import sys
from datetime import datetime

from akb.config import DB_PATH

STATUSES = ("text_defects", "ocr_unreliable", "excluded", "none")
HIDDEN = ("ocr_unreliable", "excluded")


def resolve(conn, token):
    rows = conn.execute(
        "SELECT book_id, title, quality_status FROM books WHERE book_id LIKE ?",
        (f"%{token}%",),
    ).fetchall()
    return rows


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("status", choices=STATUSES)
    ap.add_argument("tokens", nargs="+", help="часть book_id (например, 12 символов хэша)")
    ap.add_argument("--apply", action="store_true")
    args = ap.parse_args()

    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cols = {r["name"] for r in conn.execute("PRAGMA table_info(books)")}
    if "quality_status" not in cols:
        print("В таблице books нет колонки quality_status. Остановка.")
        return 2

    new_value = None if args.status == "none" else args.status
    plan, problems, seen = [], [], set()
    for token in args.tokens:
        rows = resolve(conn, token)
        if len(rows) != 1:
            problems.append(f"{token}: найдено {len(rows)} (нужна ровно 1)")
            continue
        row = rows[0]
        if row["book_id"] in seen:
            problems.append(f"{token}: книга указана повторно")
            continue
        seen.add(row["book_id"])
        if new_value == "text_defects" and row["quality_status"] in HIDDEN:
            problems.append(
                f"{token}: книга скрыта ({row['quality_status']}), "
                "text_defects вернул бы её в поиск")
            continue
        plan.append(row)

    print(f"План: quality_status -> {new_value!r}")
    for r in plan:
        print(f"  {r['book_id']} | {r['title']} | сейчас: {r['quality_status']!r}")
    print(f"Книг в плане: {len(plan)}")
    for p in problems:
        print("ПРОБЛЕМА:", p)
    if problems:
        print("Остановка: исправьте аргументы.")
        return 1

    if not args.apply:
        print("\nDRY-RUN: ничего не изменено. Для применения добавьте --apply.")
        return 0

    backup_path = DB_PATH.with_name(
        f"{DB_PATH.name}.pre-set-quality-{datetime.now():%Y-%m-%d_%H-%M-%S}")
    if backup_path.exists():
        print(f"Файл копии уже существует: {backup_path}")
        return 1
    dst = sqlite3.connect(backup_path)
    conn.backup(dst)
    ok = dst.execute("PRAGMA integrity_check").fetchone()[0]
    dst.close()
    if ok != "ok":
        print(f"Копия не прошла integrity_check ({ok}). Остановка, БД не тронута.")
        return 1
    print(f"Копия БД: {backup_path} (integrity_check: ok)")

    with conn:
        for r in plan:
            conn.execute(
                "UPDATE books SET quality_status = ?, updated_at = CURRENT_TIMESTAMP WHERE book_id = ?",
                (new_value, r["book_id"]),
            )
    print(f"Обновлено книг: {len(plan)}")
    for r in plan:
        now = conn.execute("SELECT quality_status FROM books WHERE book_id = ?", (r["book_id"],)).fetchone()[0]
        print(f"  {r['book_id']}: {now!r}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
