"""Задачи конвейера: папка на файл, manifest.json, журнал, блокировка.

Раскладка:
    <work_dir>/jobs/<job_id>/manifest.json   состояние задачи (пишется атомарно)
                              log.txt         журнал
                              source/source.pdf  исходный файл (ссылка или копия)
                              artifacts/<этап>.json  результаты этапов
                              job.lock        блокировка на время обработки

Исходный PDF конвейер никогда не изменяет.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

SCHEMA = 1

STATUS_QUEUED = "queued"
STATUS_RUNNING = "running"
STATUS_DONE = "done"
STATUS_FAILED = "failed"
STATUS_REJECTED = "rejected"
STATUS_NEEDS_DECISION = "needs_decision"

STAGE_PENDING = "pending"
STAGE_RUNNING = "running"
STAGE_DONE = "done"
STAGE_FAILED = "failed"


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def file_sha256(path: Path, progress: Callable[[int, int], None] | None = None) -> str:
    size = Path(path).stat().st_size
    digest = hashlib.sha256()
    done = 0
    with open(path, "rb") as handle:
        while True:
            chunk = handle.read(1 << 20)
            if not chunk:
                break
            digest.update(chunk)
            done += len(chunk)
            if progress:
                progress(done, size)
    return digest.hexdigest()


def atomic_write_json(path: Path, data: dict) -> None:
    path = Path(path)
    tmp = path.with_name(path.name + ".tmp")
    with open(tmp, "w", encoding="utf-8") as handle:
        json.dump(data, handle, ensure_ascii=False, indent=2)
        handle.flush()
        os.fsync(handle.fileno())
    for attempt in range(5):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:  # антивирус или индексатор Windows держат файл
            time.sleep(0.1 * (attempt + 1))
    os.replace(tmp, path)


class Job:
    def __init__(self, directory: Path, manifest: dict):
        self.dir = Path(directory)
        self.manifest = manifest
        self._last_progress_write = 0.0

    # --- пути ---
    @property
    def job_id(self) -> str:
        return self.manifest["job_id"]

    @property
    def manifest_path(self) -> Path:
        return self.dir / "manifest.json"

    @property
    def log_path(self) -> Path:
        return self.dir / "log.txt"

    @property
    def lock_path(self) -> Path:
        return self.dir / "job.lock"

    @property
    def artifacts_dir(self) -> Path:
        return self.dir / "artifacts"

    @property
    def source_path(self) -> Path:
        return self.dir / "source" / "source.pdf"

    @property
    def status(self) -> str:
        return self.manifest["status"]

    @property
    def origin_path(self) -> str:
        origins = self.manifest.get("origins") or []
        return origins[0].get("path", "") if origins else ""

    @property
    def origin_dir(self) -> str:
        """Имя папки, где лежал файл (в библиотеках часто совпадает с идентификатором книги)."""
        path = self.origin_path
        return Path(path).parent.name if path else ""

    @property
    def label(self) -> str:
        """Читаемая метка «папка/файл»: имена вроде source.pdf сами по себе ничего не говорят."""
        name = self.manifest.get("name", "")
        folder = self.origin_dir
        return f"{folder}/{name}" if folder else name

    # --- сохранение ---
    def save(self) -> None:
        self.manifest["updated_at"] = now_iso()
        atomic_write_json(self.manifest_path, self.manifest)

    def log(self, message: str) -> None:
        line = f"{now_iso()} {message}\n"
        with open(self.log_path, "a", encoding="utf-8") as handle:
            handle.write(line)

    # --- статус ---
    def set_status(self, status: str, reason: str = "") -> None:
        self.manifest["status"] = status
        self.manifest["reason"] = reason
        if status != STATUS_RUNNING:
            self.manifest["current_stage"] = None
            self.manifest["progress"] = None
        self.save()

    # --- этапы ---
    def stage(self, name: str) -> dict:
        stages = self.manifest.setdefault("stages", {})
        return stages.setdefault(name, {"status": STAGE_PENDING})

    def stage_done(self, name: str) -> bool:
        state = self.manifest.get("stages", {}).get(name)
        if not state or state.get("status") != STAGE_DONE:
            return False
        artifact = state.get("artifact")
        return artifact is None or (self.artifacts_dir / artifact).exists()

    def begin_stage(self, name: str) -> None:
        state = self.stage(name)
        state.clear()
        state.update({"status": STAGE_RUNNING, "started_at": now_iso()})
        self.manifest["current_stage"] = name
        self.manifest["progress"] = None
        self.save()

    def finish_stage(self, name: str, summary: dict, artifact: str | None) -> None:
        state = self.stage(name)
        state.update({"status": STAGE_DONE, "finished_at": now_iso(), "summary": summary})
        if artifact:
            state["artifact"] = artifact
        self.manifest["progress"] = None
        self.save()

    def fail_stage(self, name: str, error: str) -> None:
        state = self.stage(name)
        state.update({"status": STAGE_FAILED, "finished_at": now_iso(), "error": error})
        self.save()

    def reset_stage(self, name: str) -> None:
        self.manifest.setdefault("stages", {}).pop(name, None)

    def set_progress(self, stage: str, done: int, total: int, force: bool = False) -> None:
        """Прогресс для интерфейса; запись в manifest не чаще раза в секунду."""
        now = time.monotonic()
        if not force and now - self._last_progress_write < 1.0 and done < total:
            return
        self._last_progress_write = now
        self.manifest["progress"] = {
            "stage": stage,
            "done": int(done),
            "total": int(total),
            "updated_at": now_iso(),
        }
        self.save()

    # --- артефакты ---
    def artifact_path(self, stage: str) -> Path:
        return self.artifacts_dir / f"{stage}.json"

    def write_artifact(self, stage: str, data: dict) -> str:
        self.artifacts_dir.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self.artifact_path(stage), data)
        return f"{stage}.json"

    def read_artifact(self, stage: str) -> dict | None:
        path = self.artifact_path(stage)
        if not path.exists():
            return None
        with open(path, "r", encoding="utf-8") as handle:
            return json.load(handle)

    # --- блокировка ---
    def acquire_lock(self, ttl_minutes: int) -> bool:
        for _ in range(2):
            try:
                fd = os.open(self.lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            except FileExistsError:
                try:
                    age = time.time() - self.lock_path.stat().st_mtime
                except FileNotFoundError:
                    continue
                if age > ttl_minutes * 60:
                    try:
                        self.lock_path.unlink()
                    except FileNotFoundError:
                        pass
                    continue
                return False
            with os.fdopen(fd, "w") as handle:
                handle.write(f"{os.getpid()} {now_iso()}\n")
            return True
        return False

    def release_lock(self) -> None:
        try:
            self.lock_path.unlink()
        except FileNotFoundError:
            pass


class JobStore:
    def __init__(self, work_dir: Path):
        self.work_dir = Path(work_dir)
        self.root = self.work_dir / "jobs"

    def _load(self, directory: Path) -> Job | None:
        path = directory / "manifest.json"
        if not path.exists():
            return None
        try:
            with open(path, "r", encoding="utf-8") as handle:
                return Job(directory, json.load(handle))
        except (OSError, json.JSONDecodeError):
            return None

    def get(self, job_id: str) -> Job | None:
        return self._load(self.root / job_id)

    def list(self) -> list[Job]:
        if not self.root.exists():
            return []
        jobs = []
        for directory in sorted(self.root.iterdir()):
            if directory.is_dir():
                job = self._load(directory)
                if job:
                    jobs.append(job)
        jobs.sort(key=lambda j: j.manifest.get("created_at", ""))
        return jobs

    def add(
        self,
        path: Path,
        progress: Callable[[int, int], None] | None = None,
        copy_mode: str = "link",
    ) -> tuple[Job, bool]:
        """Ставит файл в очередь. Одинаковое содержимое = одна задача.

        Возвращает (задача, создана_ли_новая).
        """
        path = Path(path).resolve()
        sha = file_sha256(path, progress)
        job_id = "pdf_" + sha[:16]
        directory = self.root / job_id
        origin = {"path": str(path), "name": path.name, "seen_at": now_iso()}

        existing = self._load(directory)
        if existing:
            origins = existing.manifest.setdefault("origins", [])
            if not any(o.get("path") == origin["path"] for o in origins):
                origins.append(origin)
                existing.save()
            return existing, False

        (directory / "source").mkdir(parents=True, exist_ok=True)
        (directory / "artifacts").mkdir(parents=True, exist_ok=True)
        manifest = {
            "schema": SCHEMA,
            "job_id": job_id,
            "sha256": sha,
            "size": path.stat().st_size,
            "name": path.name,
            "origins": [origin],
            "status": STATUS_QUEUED,
            "reason": "",
            "current_stage": None,
            "progress": None,
            "created_at": now_iso(),
            "updated_at": now_iso(),
            "stages": {},
            "result": {},
        }
        job = Job(directory, manifest)
        self._materialize_source(job, path, copy_mode)
        job.save()
        job.log(f"задача создана: {path.name}")
        return job, True

    @staticmethod
    def _materialize_source(job: Job, original: Path, copy_mode: str) -> None:
        target = job.source_path
        target.parent.mkdir(parents=True, exist_ok=True)
        if target.exists():
            return
        if copy_mode == "link":
            try:
                os.link(original, target)
                return
            except OSError:  # другой диск или файловая система без ссылок
                pass
        shutil.copy2(original, target)
