import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from akb.search import answer_from_hits, page_label, search


def main() -> None:
    if len(sys.argv) < 2:
        print('Использование: python scripts/ask.py "ваш вопрос здесь"')
        return

    question = " ".join(sys.argv[1:])

    print("\n" + "=" * 80)
    print("🔍 НАЙДЕННЫЕ ФРАГМЕНТЫ")
    print("=" * 80 + "\n")

    hits = search(question, top_k=4)
    if not hits:
        print("Релевантные фрагменты не найдены.")
    else:
        for i, hit in enumerate(hits, 1):
            dist = f"distance: {hit['distance']:.4f}, " if hit["distance"] is not None else ""
            print(
                f"[{i}] {hit['book_title']}, {page_label(hit['page_start'], hit['page_end'])} "
                f"({dist}rrf: {hit['rrf_score']:.4f}) [источник: {hit['sources']}]"
            )
            print(f"    {hit['text'][:400]}...")
            print("-" * 80)

    print("\n" + "=" * 80)
    print("🤖 ОТВЕТ СИСТЕМЫ (загрузка модели может занять 15-30 сек)...")
    print("=" * 80 + "\n")

    print(answer_from_hits(question, hits))
    print("\n" + "=" * 80 + "\n")


if __name__ == "__main__":
    main()