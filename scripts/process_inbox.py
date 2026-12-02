import argparse
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent.parent / "src"))

from akb.config import INBOX_DIR
from akb.ingest import IngestLocked, run_batch


def main() -> int:
    parser = argparse.ArgumentParser(description="Обработка PDF из data/inbox")
    parser.add_argument("--limit", type=int, default=0, help="Только первые N PDF (0 = все)")
    parser.add_argument("--only", type=str, default="", help="Только PDF, в имени которых есть эта подстрока")
    parser.add_argument("--dry-run", action="store_true",
                        help="Только план: считает хеши, ничего не пишет и не запускает модели")
    parser.add_argument("--archive", action="store_true",
                        help="После успеха переносить PDF из inbox в inbox_archive")
    args = parser.parse_args()

    files = sorted(INBOX_DIR.glob("*.pdf"))
    if args.only:
        needle = args.only.lower()
        files = [p for p in files if needle in p.name.lower()]
    if args.limit > 0:
        files = files[: args.limit]
    if not files:
        print("Нет PDF для обработки (с учётом фильтров)")
        return 0

    print(f"Найдено PDF: {len(files)}" + ("  [DRY-RUN]" if args.dry_run else ""))
    try:
        results = run_batch(files, dry_run=args.dry_run, archive=args.archive)
    except IngestLocked as exc:
        print(f"❌ {exc}")
        return 2

    counts = Counter(r["status"] for r in results)
    print("\n" + "=" * 60)
    for status, n in sorted(counts.items()):
        print(f"  {status}: {n}")
    failed = [r for r in results if r["status"] == "failed"]
    for r in failed:
        print(f"  УПАЛ: {r['file']} на стадии {r.get('stage')} ({r.get('error_code')})")
    print("=" * 60)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())