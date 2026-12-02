import sys
from contextlib import closing
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from akb.db import connect


def show_queue() -> None:
    print("=" * 80)
    print("📋 ОЧЕРЕДЬ ПРОВЕРКИ МЕТАДАННЫХ")
    print("=" * 80)
    with closing(connect()) as conn:
        books = conn.execute("""
            SELECT book_id, title, authors, year, isbn, metadata_status, needs_review, confidence
            FROM books
            WHERE needs_review = 1 OR metadata_status IN ('needs_review', 'draft')
            ORDER BY title
        """).fetchall()

    if not books:
        print("✅ Очередь пуста.")
        return

    for i, b in enumerate(books, 1):
        print(f"\n{i}. {b['title']}")
        print(f"   book_id: {b['book_id']}")
        print(f"   Авторы: {b['authors'] or 'не указаны'} | год: {b['year'] or '?'} | ISBN: {b['isbn'] or 'нет'}")
        print(f"   Статус: {b['metadata_status']}, needs_review={b['needs_review']}, confidence={b['confidence']}")

    print("\n" + "=" * 80)
    print("Подтвердить после проверки (достаточно последних 12 символов book_id):")
    print("  python scripts/review.py confirm <book_id или хеш>")
    print("=" * 80)


def confirm(ident: str) -> int:
    with closing(connect()) as conn:
        rows = conn.execute(
            "SELECT book_id, title FROM books WHERE book_id = ?1 OR substr(book_id, -length(?1)) = ?1",
            (ident,),
        ).fetchall()
        if len(rows) == 0:
            print(f"❌ Книга не найдена: {ident}")
            return 1
        if len(rows) > 1:
            print("❌ Идентификатору соответствует несколько книг, уточните:")
            for r in rows:
                print("  ", r["book_id"])
            return 1
        book_id, title = rows[0]["book_id"], rows[0]["title"]
        conn.execute(
            "UPDATE books SET metadata_status = 'manual_confirmed', needs_review = 0, "
            "updated_at = CURRENT_TIMESTAMP WHERE book_id = ?",
            (book_id,),
        )
        conn.commit()
    print(f"✅ Подтверждено вручную: {title} ({book_id})")
    return 0


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "confirm":
        if len(sys.argv) < 3:
            print("❌ Использование: python scripts/review.py confirm <book_id или хеш>")
            sys.exit(1)
        sys.exit(confirm(sys.argv[2]))
    show_queue()