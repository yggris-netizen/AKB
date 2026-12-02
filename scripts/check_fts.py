import sys
from pathlib import Path

sys.path.append(str(Path(__file__).parent.parent / "src"))

from akb.db import connect

def main() -> None:
    with connect() as conn:
        print("="*60)
        print("🔍 ДИАГНОСТИКА FTS5 ИНДЕКСА")
        print("="*60)
        
        # 1. Общее количество записей
        total = conn.execute("SELECT count(*) FROM chunks_fts").fetchone()[0]
        print(f"\n1. Всего записей в chunks_fts: {total}")
        
        # 2. Проверка наличия ключевых слов
        words_to_check = ["gradient", "descent", "optimizer", "neural", "network"]
        print("\n2. Проверка наличия слов в индексе:")
        for word in words_to_check:
            count = conn.execute(
                f"SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH ?",
                (word,)
            ).fetchone()[0]
            print(f"   - '{word}': {count} фрагментов")
        
        # 3. Проверка запроса с двумя словами
        print("\n3. Проверка запроса 'gradient descent':")
        count = conn.execute(
            "SELECT count(*) FROM chunks_fts WHERE chunks_fts MATCH ?",
            ("gradient descent",)
        ).fetchone()[0]
        print(f"   Найдено фрагментов: {count}")
        
        # 4. Пример найденного фрагмента со словом "gradient"
        print("\n4. Пример фрагмента со словом 'gradient':")
        row = conn.execute("""
            SELECT c.text, c.page_start, c.page_end, b.title
            FROM chunks_fts
            JOIN chunks c ON chunks_fts.chunk_id = c.chunk_id
            JOIN books b ON c.book_id = b.book_id
            WHERE chunks_fts MATCH 'gradient'
            LIMIT 1
        """).fetchone()
        
        if row:
            print(f"   Книга: {row['title']}, стр. {row['page_start']}-{row['page_end']}")
            print(f"   Текст (первые 300 символов):")
            print(f"   {row['text'][:300]}...")
        else:
            print("   ⚠️ Фрагменты со словом 'gradient' не найдены!")
        
        print("\n" + "="*60)

if __name__ == "__main__":
    main()