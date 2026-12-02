import sys
import shutil
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from akb.db import connect
from akb.catalog.naming import generate_export_name

def main():
    if len(sys.argv) < 3:
        print("Использование: python scripts/export_book.py <book_id> <output_dir> [--apply]")
        return
        
    book_id = sys.argv[1]
    output_dir = Path(sys.argv[2])
    apply = "--apply" in sys.argv
    
    with connect() as conn:
        row = conn.execute("""
            SELECT book_id, title, authors, year, language, sha256, pdf_path, metadata_status
            FROM books WHERE book_id = ?
        """, (book_id,)).fetchone()
        
        if not row:
            print(f"❌ Книга с book_id '{book_id}' не найдена.")
            return
            
        # Преобразуем sqlite3.Row в обычный словарь для использования .get()
        book = dict(row)
        
        pdf_path = Path(book["pdf_path"])
        if not pdf_path.exists():
            print(f"❌ Исходный PDF не найден: {pdf_path}")
            return
            
        export_name = generate_export_name(book, book["sha256"])
        target_path = output_dir / export_name
        
        print(f"📖 Книга: {book['title']}")
        print(f"📁 Исходный путь: {pdf_path}")
        print(f"📤 Целевое имя: {export_name}")
        print(f"📍 Целевой путь: {target_path}")
        
        if not apply:
            print("\n⚠️ Запущен dry-run. Файл НЕ будет скопирован.")
            print("Добавьте флаг --apply для реального экспорта.")
        else:
            output_dir.mkdir(parents=True, exist_ok=True)
            if target_path.exists():
                print(f"\n⚠️ Файл уже существует: {target_path}. Пропуск (безопасность).")
            else:
                shutil.copy2(pdf_path, target_path)
                print(f"\n✅ Файл успешно экспортирован в: {target_path}")

if __name__ == "__main__":
    main()