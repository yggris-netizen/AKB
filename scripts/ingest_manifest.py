"""Приём книг по списку manifest (CSV, разделитель ';', колонки n и file).
  python scripts/ingest_manifest.py --source ПАПКА                  # dry-run всего списка
  python scripts/ingest_manifest.py --source ПАПКА --apply --limit 10
--apply: бэкап БД и Chroma, приём по одной, остановка на первой ошибке, reconcile."""
import argparse
import csv
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))
from akb import cli  # noqa: E402
from akb.ingest import run_batch  # noqa: E402


def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--manifest", type=Path, default=ROOT / "manifest_first41.csv")
    ap.add_argument("--source", type=Path, default=ROOT / "data" / "inbox")
    ap.add_argument("--skip", default="2", help="номера n через запятую, которые не брать")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--apply", action="store_true")
    a = ap.parse_args(argv)
    for stream in (sys.stdout, sys.stderr):
        stream.reconfigure(encoding="utf-8", errors="replace")
    if not a.source.is_dir():
        print(f"Нет папки: {a.source}")
        return 2
    if a.limit < 1:
        print("--limit должен быть не меньше 1")
        return 2
    skip = {s.strip() for s in a.skip.split(",") if s.strip()}
    with open(a.manifest, encoding="utf-8-sig", newline="") as f:
        rows = list(csv.DictReader(f, delimiter=";"))

    new, seen, counts = [], set(), {}
    for r in rows:
        n, name = r["n"].strip(), r["file"].strip()
        if n in skip:
            status = "skipped_by_option"
        elif not (a.source / name).is_file():
            status = "file_not_found"
        else:
            res = run_batch([a.source / name], dry_run=True, log=lambda *_: None)[0]
            status = res["status"]
            if status == "would_ingest_new":
                if res["sha256"] in seen:
                    status = "duplicate_in_list"
                else:
                    seen.add(res["sha256"])
                    new.append((n, a.source / name))
        counts[status] = counts.get(status, 0) + 1
        print(f"{n:>3}  {status:<20} {name}")
    print("\nИтого: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    batch = new[: a.limit]
    print(f"Готовы к приёму: {len(new)}; в этой партии: {', '.join(n for n, _ in batch) or 'нет'}")
    if not a.apply or not batch:
        if not a.apply:
            print("dry-run: ничего не записано. Для приёма добавьте --apply")
        return 0

    ok, missing, err = cli.ollama_status()
    if not ok or missing:
        print(f"Ollama не готов: {err or missing}. Ничего не записано")
        return 2
    if cli.main(["backup", "--with-chroma"]) != 0:
        print("Бэкап не удался, приём не запущен")
        return 1
    done, code = 0, 0
    for n, path in batch:
        print(f"\n=== {n}")
        res = run_batch([path])[0]
        if res["status"] == "failed":
            print(f"ОСТАНОВ на № {n}")
            code = 1
            break
        done += 1
    print(f"\nОбработано без ошибок: {done} из {len(batch)}")
    return cli.main(["reconcile"]) or code


if __name__ == "__main__":
    sys.exit(main())
