"""Шаг 8 pdfflow: загрузка принятой книги в базу. Пробный прогон, бэкап, затем обычный приём.

Пробный прогон (`plan`) только читает. Загрузка (`start`) идёт фоном: бэкап SQLite и Chroma с
проверкой целостности, потом стадии `ingest.ingest_file` с названием и авторами, подтверждёнными
владельцем. Состояние пишется в `<задача>/load.json`. Ничего не удаляется и не прореживается.
"""
from __future__ import annotations

import argparse
import json
import re
import shutil
import threading
import time
from pathlib import Path

from pdfflow import package_build
from pdfflow.jobs import Job, atomic_write_json, file_sha256, now_iso

from . import db as dbm
from . import load_progress, routing
from .config import CHROMA_DIR, LIBRARY_DIR

STATE_NAME = "load.json"

_active: set[str] = set()  # одна загрузка за раз на весь сервер
_guard = threading.Lock()


class LoadError(Exception):
    def __init__(self, message: str, status: int = 409):
        super().__init__(message)
        self.status = status


def _number(value) -> int | None:
    found = re.search(r"\d+", str(value or ""))
    return int(found.group()) if found else None


def owner_meta(fields: dict) -> dict:
    """Поля пакета (с решениями владельца) в вид BookMeta. Пустые не передаются."""
    value = {name: (field or {}).get("value") for name, field in fields.items()}
    authors = value.get("authors") or []
    meta = {
        "title": str(value.get("title") or "").strip(),
        "authors": [str(a) for a in authors] if isinstance(authors, list) else [str(authors)],
        "language": str(value.get("language") or "unknown"),
        "year": _number(value.get("year")),
        "edition": _number(value.get("edition")),
        "publisher": str(value["publisher"]) if value.get("publisher") else None,
        "isbn": str(value["isbn"]) if value.get("isbn") else None,
    }
    return {key: item for key, item in meta.items() if item not in (None, "", [])}


def _known(sha: str) -> tuple[str, str, int] | None:
    """(book_id, status, число фрагментов) книги с таким файлом; база только читается."""
    if not Path(dbm.DB_PATH).exists():
        return None
    conn = dbm.connect_readonly(dbm.DB_PATH)
    try:
        row = dbm.find_book_by_sha(conn, sha)
        if row is None:
            return None
        return row["book_id"], row["status"], dbm.count_chunks(conn, row["book_id"])
    finally:
        conn.close()


def _size(path: Path) -> int:
    path = Path(path)
    if path.is_file():
        return path.stat().st_size
    return sum(p.stat().st_size for p in path.rglob("*") if p.is_file()) if path.is_dir() else 0


def _prepare(job: Job) -> tuple[dict, Path | None, dict]:
    """Пробный прогон: (отчёт, файл книги, пакет). Только чтение."""
    from . import ingest

    try:
        manifest, source = package_build.build_manifest(job)
    except Exception as error:
        raise LoadError(f"Пакет не собирается: {error}") from None
    meta = owner_meta(manifest.get("metadata") or {})
    problems: list[str] = []
    sha, book_id, resume = None, None, False
    if manifest["status"] != "ready":
        problems.append("Приём не завершён: пакет заблокирован")
    if (manifest.get("selection") or {}).get("owner_decision") == "replace":
        problems.append("Замена имеющейся книги пока не поддерживается")
    if source is None:
        problems.append("Нет файла книги")
    else:
        sha = file_sha256(source)
        book_id = f"pdf_{sha}"
        known = _known(sha)
        if known:
            book_id, status, chunks = known
            if status == "indexed" and chunks > 0:
                problems.append("Эта книга уже есть в базе")
            elif status in ingest._UNPROCESSED:
                problems.append("Книга уже записана в базу без текста: нужен OCR")
            else:
                resume = True
        decision = ingest._safe_route(source, with_facts=False)
        if decision is None:
            problems.append("Файл не читается")
        elif decision.route != routing.ROUTE_READY:
            problems.append("В файле нет полного текстового слоя: нужен OCR")
    if Path(ingest.LOCK_PATH).exists():
        problems.append(f"Импорт уже идёт или оборвался: файл блокировки {ingest.LOCK_PATH}")

    backup = _size(dbm.DB_PATH) + _size(CHROMA_DIR)
    target = Path(LIBRARY_DIR)
    while not target.exists():
        target = target.parent
    free = shutil.disk_usage(target).free
    if free < 2 * backup + 2 * _size(source or Path("-")):
        problems.append("Мало места на диске для бэкапа и копии книги")

    report = {
        "ok": not problems, "problems": problems, "book_id": book_id, "sha256": sha, "resume": resume,
        "title": meta.get("title", ""), "authors": meta.get("authors", []), "year": meta.get("year"),
        "language": meta.get("language", ""), "pages": manifest.get("pages"),
        "backup_mb": round(backup / 1048576), "free_mb": round(free / 1048576),
    }
    return report, source, manifest


def plan(job: Job) -> dict:
    return _prepare(job)[0]


def state(job: Job) -> dict | None:
    try:
        data = json.loads((job.dir / STATE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    if data.get("status") == "running" and job.job_id not in _active:  # сервер перезапускали
        data.update(status="failed", message="Загрузка прервана: запустите пробный прогон и повторите",
                    finished_at=data.get("updated_ts") or time.time())
    if isinstance(data.get("started_at"), (int, float)):
        data.update(load_progress.view(data, time.time()))
    else:  # запись из версии без прогресса: поля для страницы, чтобы она не падала
        data.update(percent=100 if data.get("status") == "done" else 0, elapsed=0, eta=None, stage_index=1,
                    stages_total=6, stages=[], log=[])  # load_progress.empty
    return data


def is_loading(job_id: str) -> bool:
    return job_id in _active


def _save(job: Job, **data) -> None:
    try:
        prev = json.loads((job.dir / STATE_NAME).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        prev = {}
    now = time.time()
    state = load_progress.advance(prev if isinstance(prev, dict) else {}, data, now)
    atomic_write_json(job.dir / STATE_NAME, {**state, "updated_at": now_iso(), "updated_ts": now})


def _backup() -> None:
    from .cli import cmd_backup

    if not Path(dbm.DB_PATH).exists():
        return  # базы ещё нет: копировать нечего
    if cmd_backup(argparse.Namespace(with_chroma=Path(CHROMA_DIR).exists(), prune=False, keep=0)) != 0:
        raise LoadError("Бэкап не прошёл проверку целостности, загрузка не начата")


def _run(job: Job, source: Path, manifest: dict, book_id: str) -> None:
    from . import ingest

    stage = "backup"

    def enter(name: str) -> None:
        nonlocal stage
        stage = name
        _save(job, status="running", stage=name, book_id=book_id, message="")

    try:
        with ingest.ingest_lock():
            enter("backup")
            _backup()
            result = ingest.ingest_file(source, owner_meta=owner_meta(manifest["metadata"]), on_stage=enter)
        if result["status"] != "indexed":
            raise LoadError(result.get("message") or f"приём вернул {result['status']}")
        book_id = result["book_id"]
        atomic_write_json(Path(ingest.LIBRARY_DIR) / book_id / "package.json", manifest)
        _save(job, status="done", stage="done", book_id=book_id, message="")
        job.log(f"книга загружена в базу: {book_id}")
    except Exception as error:  # фоновый поток: ошибка должна попасть в состояние
        _save(job, status="failed", stage=stage, book_id=book_id, message=str(error)[:500])
        job.log(f"загрузка в базу не удалась на стадии {stage}: {error}")
    finally:
        with _guard:
            _active.discard(job.job_id)


def start(job: Job, sha256: str, *, background: bool = True) -> None:
    """Запускает загрузку после пробного прогона: `sha256` из его отчёта."""
    with _guard:
        if _active:
            raise LoadError("Уже идёт другая загрузка, дождитесь её окончания")
        _active.add(job.job_id)
    try:
        report, source, manifest = _prepare(job)
        if not report["ok"]:
            raise LoadError("; ".join(report["problems"]))
        if sha256 != report["sha256"]:
            raise LoadError("Файл изменился после пробного прогона: повторите его")
        _save(job, status="running", stage="backup", book_id=report["book_id"], message="",
              pages=_number(manifest.get("pages")))
    except BaseException:
        with _guard:
            _active.discard(job.job_id)
        raise
    args = (job, source, manifest, report["book_id"])
    if background:
        threading.Thread(target=_run, args=args, daemon=True, name=f"load-{job.job_id}").start()
    else:
        _run(*args)
