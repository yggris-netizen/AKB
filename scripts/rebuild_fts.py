import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from akb.db import connect

FTS_SCHEMA = """
CREATE VIRTUAL TABLE chunks_fts USING fts5(
    chunk_id UNINDEXED,
    book_id UNINDEXED,
    text,
    tokenize = "unicode61 remove_diacritics 2"
);
"""


def main() -> None:
    with connect() as conn:
        total_chunks = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
        print(f"Всего чанков в таблице chunks: {total_chunks}")

        print("Пересоздание FTS5-таблицы (без external content)...")
        conn.execute("DROP TABLE IF EXISTS chunks_fts")
        conn.executescript(FTS_SCHEMA)

        conn.execute("""
            INSERT INTO chunks_fts (chunk_id, book_id, text)
            SELECT chunk_id, book_id, text FROM chunks
        """)
        conn.commit()

        total_fts = conn.execute("SELECT count(*) FROM chunks_fts").fetchone()[0]
        print(f"Записей в chunks_fts: {total_fts}")

        print("\nПроверка JOIN по chunk_id (контроль целостности):")
        joined = conn.execute("""
            SELECT count(*)
            FROM chunks_fts f
            JOIN chunks c ON f.chunk_id = c.chunk_id
        """).fetchone()[0]
        print(f"  Успешно связано записей: {joined} (должно быть {total_chunks})")

        print("\nПроверка поиска по термину 'gradient':")
        rows = conn.execute("""
            SELECT b.title, c.page_start, bm25(chunks_fts) AS score,
                   substr(c.text, 1, 200) AS preview
            FROM chunks_fts
            JOIN chunks c ON chunks_fts.chunk_id = c.chunk_id
            JOIN books b ON c.book_id = b.book_id
            WHERE chunks_fts MATCH 'gradient'
            ORDER BY score
            LIMIT 3
        """).fetchall()

        if not rows:
            print("  [ОШИБКА] Поиск не вернул результатов — сообщите вывод целиком.")
            return

        for i, row in enumerate(rows, 1):
            print(f"  {i}. [{row['title']}, стр. {row['page_start']}] bm25={row['score']:.3f}")
            print(f"     {row['preview'].strip()}...")

        print("\nFTS5 индекс готов к гибридному поиску.")


if __name__ == "__main__":
    main()