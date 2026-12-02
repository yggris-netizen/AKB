import sys
import hashlib
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from akb.db import connect
from akb.config import LIBRARY_DIR, DB_PATH

def compute_sha256(file_path: Path) -> str:
    """Вычисляет полный SHA-256 файла потоково (без загрузки в память)."""
    sha256 = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256.update(chunk)
    return sha256.hexdigest()

def main():
    print("=" * 80)
    print("📊 ЭТАП A: АУДИТ БАЗЫ ЗНАНИЙ (Dry-Run, без изменений)")
    print("=" * 80)
    
    if not DB_PATH.exists():
        print(f"⚠️ База данных не найдена по пути: {DB_PATH}")
        return

    with connect() as conn:
        # 1. Общая статистика
        books_count = conn.execute("SELECT count(*) FROM books").fetchone()[0]
        chunks_count = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
        fts_count = conn.execute("SELECT count(*) FROM chunks_fts").fetchone()[0]
        
        print(f"\n📚 Книг в базе: {books_count}")
        print(f"🧩 Чанков в базе: {chunks_count}")
        print(f"🔍 FTS-записей: {fts_count}")
        
        # 2. Проверка целостности (сиротские чанки)
        orphan_chunks = conn.execute("""
            SELECT count(*) FROM chunks 
            WHERE book_id NOT IN (SELECT book_id FROM books)
        """).fetchone()[0]
        
        if orphan_chunks > 0:
            print(f"\n⚠️  Сиротских чанков (без привязки к книге): {orphan_chunks}")
        else:
            print(f"\n✅ Целостность данных: все чанки привязаны к книгам")

        # 3. Анализ существующих book_id и подготовка к миграции SHA-256
        print(f"\n{'=' * 80}")
        print("📖 АНАЛИЗ СУЩЕСТВУЮЩИХ КНИГ И ИХ ИДЕНТИФИКАТОРОВ")
        print("=" * 80)
        
        books = conn.execute("""
            SELECT book_id, title, authors, pdf_path, status, confidence
            FROM books
            ORDER BY title
        """).fetchall()
        
        sha256_mapping_issues = []
        
        for i, book in enumerate(books, 1):
            print(f"\n{i}. {book['title']}")
            print(f"   Текущий book_id: {book['book_id']}")
            print(f"   Статус: {book['status']}, confidence: {book['confidence']:.2f}")
            
            pdf_path = Path(book['pdf_path'])
            if pdf_path.exists():
                full_sha256 = compute_sha256(pdf_path)
                short_hash = full_sha256[:12]
                
                # Проверяем, как сформирован текущий book_id
                # Ожидаемый формат из extract.py: {stem}_{short_hash}
                expected_prefix = f"{pdf_path.stem}_{short_hash}"
                
                if book['book_id'] == expected_prefix:
                    print(f"   ✅ book_id согласован с именем файла и коротким хэшем")
                else:
                    print(f"   ⚠️  book_id НЕ совпадает с ожидаемым форматом '{expected_prefix}'")
                    sha256_mapping_issues.append(book['book_id'])
                    
                print(f"   Полный SHA-256 (для Этапа B): {full_sha256}")
                print(f"   Размер PDF: {pdf_path.stat().st_size / 1024 / 1024:.1f} MB")
            else:
                print(f"   ❌ PDF не найден по пути: {pdf_path}")
                sha256_mapping_issues.append(book['book_id'])
        
        # 4. Рекомендации для Этапа B (Миграция схемы)
        print(f"\n{'=' * 80}")
        print("📋 РЕКОМЕНДАЦИИ ДЛЯ ЭТАПА B (Миграция схемы)")
        print("=" * 80)
        
        if sha256_mapping_issues:
            print(f"⚠️  Найдено {len(sha256_mapping_issues)} записей с проблемами путей или book_id.")
            print("   Действие: Перед добавлением поля sha256 TEXT в таблицу ooks,")
            print("   необходимо проверить эти записи вручную или запустить dry-run миграцию.")
        else:
            print("✅ Все записи имеют корректные пути и согласованные book_id.")
            
        print("\nСледующий шаг (Этап B):")
        print("1. Добавить в таблицу ooks поля: sha256 TEXT, isbn TEXT, metadata_status TEXT DEFAULT 'draft'")
        print("2. Заполнить поле sha256 для существующих записей на основе вычисленных хэшей.")
        print("3. НЕ менять существующие ook_id, чтобы не разорвать ссылки в ChromaDB и chunks.")
        
        print(f"\n{'=' * 80}")
        print("✅ АУДИТ ЗАВЕРШЁН УСПЕШНО")
        print("=" * 80)

if __name__ == "__main__":
    main()