"""Проверка репетитора: одна страница через каждую модель по отдельности.

  .\\.venv\\Scripts\\python.exe scripts\\tutor_check.py --providers local
  .\\.venv\\Scripts\\python.exe scripts\\tutor_check.py --providers cloud

Базы не меняет. Результат: audit/tutor_check_<providers>.txt.
Режим cloud отправляет текст выбранной страницы облачным сервисам.
"""
import argparse
import sys
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from akb.db import connect_readonly  # noqa: E402
from akb.reader_service import ReaderService  # noqa: E402
from akb.tutor.llm_cascade import CascadeLLMClient, OllamaProvider  # noqa: E402
from akb.tutor.service import SYSTEM, TASKS, clean_answer, page_context  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--providers", choices=["local", "cloud"], required=True)
    parser.add_argument("--book", default="e54b8bb0671e", help="часть book_id")
    parser.add_argument("--page", type=int, default=18)
    parser.add_argument("--mode", choices=list(TASKS), default="simple")
    parser.add_argument("--models", nargs="*", default=[], help="локальные модели для сравнения")
    args = parser.parse_args()
    sys.stdout.reconfigure(encoding="utf-8")

    with closing(connect_readonly()) as conn:
        rows = conn.execute("SELECT book_id FROM books WHERE book_id LIKE ?",
                            (f"%{args.book}%",)).fetchall()
    if len(rows) != 1:
        print(f"Книга по «{args.book}»: найдено {len(rows)}")
        return 1
    bundle = ReaderService().page(rows[0][0], args.page)
    user = f"{page_context(bundle)}\n\nЗАДАНИЕ: {TASKS[args.mode]}"
    client = CascadeLLMClient.from_env()
    if args.providers == "cloud":
        providers = [] if client.offline_only else client.cloud
    else:
        providers = [OllamaProvider(m) for m in args.models] or [client.local]

    out = [f"{bundle.book.title}, стр. {args.page}, режим {args.mode}, "
           f"символов страницы {len(bundle.text)}"]
    if not providers:
        out.append("Нет настроенных моделей этого вида.")
    for provider in providers:
        print(f"{provider.name}/{provider.model}: жду ответ...", flush=True)
        single = CascadeLLMClient([provider], None, retries=client.retries)
        try:
            result = single.generate(SYSTEM, user, clean=clean_answer)
            out.append(f"\n===== {provider.name}/{provider.model}: {result.latency_ms / 1000:.1f} с\n"
                       f"{result.content}")
        except Exception as error:  # noqa: BLE001
            out.append(f"\n===== {provider.name}/{provider.model}: ОТКАЗ\n{error}")
    report = ROOT / "audit" / f"tutor_check_{args.providers}.txt"
    report.parent.mkdir(exist_ok=True)
    report.write_text("\n".join(out) + "\n", encoding="utf-8-sig")
    print("\n".join(out))
    print(f"\nОтчёт: {report}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
