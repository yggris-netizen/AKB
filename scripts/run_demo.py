"""Запуск AKB на демо-данных: ваши книги и база не затрагиваются.

  .\\.venv\\Scripts\\python.exe scripts\\run_demo.py            сборка (один раз) и запуск
  .\\.venv\\Scripts\\python.exe scripts\\run_demo.py --rebuild  собрать демо-данные заново

Данные лежат в demo_data\\ рядом с проектом. Нужен собранный интерфейс: cd web; npm install; npm run build.
Ollama в демо не требуется (поиск по словам); репетитору нужна Ollama или ключ облачного сервиса в .env.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DEMO = ROOT / "demo_data"

# Переменные задаются до импорта akb.config: значения из .env их не перезапишут.
os.environ["AKB_DATA_DIR"] = str(DEMO)
os.environ["AKB_DB_PATH"] = str(DEMO / "knowledge_base.sqlite3")
os.environ["AKB_CHROMA_DIR"] = str(DEMO / "chroma")
os.environ["AKB_INBOX_DIR"] = str(DEMO / "inbox")
os.environ["AKB_LIBRARY_DIR"] = str(DEMO / "library")
os.environ["AKB_PROGRAM_PATH"] = str(DEMO / "program.json")
os.environ.setdefault("AKB_WEB_PORT", "8001")

sys.path.insert(0, str(ROOT / "src"))
sys.path.insert(0, str(ROOT / "scripts"))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Демо-режим AKB")
    parser.add_argument("--rebuild", action="store_true", help="собрать демо-данные заново")
    parser.add_argument("--no-open", action="store_true", help="не открывать браузер")
    args = parser.parse_args(argv)

    import make_demo_data

    if args.rebuild or not (DEMO / "knowledge_base.sqlite3").exists():
        result = make_demo_data.build(DEMO, force=True)
        print(f"Демо-данные собраны: книг {len(result['books'])}", end="")
        print(f", пропущено {result['skipped']}" if result["skipped"] else "")

    import serve_web

    print("Демо-режим: данные в", DEMO)
    return serve_web.main(["--no-open"] if args.no_open else [])


if __name__ == "__main__":
    sys.exit(main())
