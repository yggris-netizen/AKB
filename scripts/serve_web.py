"""Запуск AKB одним процессом: API и готовый интерфейс на http://127.0.0.1:8000.

  .\\.venv\\Scripts\\python.exe scripts\\serve_web.py            запуск и открытие браузера
  .\\.venv\\Scripts\\python.exe scripts\\serve_web.py --no-open  без браузера

Адрес и порт: AKB_WEB_HOST и AKB_WEB_PORT в .env (по умолчанию 127.0.0.1:8000).
Интерфейс собирается один раз: cd web; npm run build.
"""
from __future__ import annotations

import argparse
import os
import sys
import threading
import webbrowser
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Локальный запуск интерфейса AKB")
    parser.add_argument("--no-open", action="store_true", help="не открывать браузер")
    args = parser.parse_args(argv)

    from akb.config import BASE_DIR  # подхватывает .env

    host = os.getenv("AKB_WEB_HOST", "127.0.0.1")
    port = int(os.getenv("AKB_WEB_PORT", "8000"))
    if not (BASE_DIR / "web" / "dist" / "index.html").is_file():
        print("Интерфейс не собран. Выполните: cd web; npm install; npm run build")
        return 1

    import uvicorn

    url = f"http://{'127.0.0.1' if host in ('0.0.0.0', '::') else host}:{port}/"
    if not args.no_open:
        threading.Timer(1.5, webbrowser.open, args=(url,)).start()
    print(f"AKB: {url}  (остановка: Ctrl+C)")
    uvicorn.run("akb.api:app", host=host, port=port, log_level="warning")
    return 0


if __name__ == "__main__":
    sys.exit(main())
