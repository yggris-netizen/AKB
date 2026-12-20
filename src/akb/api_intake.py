"""API экрана «Приём PDF»: /api/v1/intake. Черновик (draft), шаг 7 pdfflow.

Читает папку задач pdfflow (data/pdfflow_work/jobs), принимает новые PDF (data/pdfflow_work/incoming)
и пишет три файла решений владельца: metadata_override.json, structure_override.json, package_override.json.
Сверка с базой идёт только на чтение (reader.book_id_by_sha). В базу пишет один маршрут:
POST /jobs/{id}/load (шаг 8, после пробного прогона, через akb.load_book). Статус пакета считается на лету.
Подключается из api_v1: router.include_router(api_intake.build_router(...)). Годный файл со страницы
"Добавить книги" передаётся сюда копией (from-upload), исходник остаётся в data/acquisition.
"""
from __future__ import annotations

import json
import os
import re
import shutil
import threading
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from pdfflow import metadata_extract, package_build, structure_extract
from pdfflow.config import Config
from pdfflow.jobs import Job, JobStore, atomic_write_json
from pdfflow.pipeline import run_job

from . import load_book
from . import quarantine as quarantine_mod
from .acquisition.manual import ManualUpload, UploadError
from .quarantine import get_quarantine_dir  # noqa: F401  (для api_v1)

JOB_ID = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")
KINDS = {
    "metadata": metadata_extract.OVERRIDE_NAME,
    "structure": structure_extract.OVERRIDE_NAME,
    "package": package_build.OVERRIDE_NAME,
}
STRUCTURE_KEYS = {"toc", "page_offset", "kinds"}
PACKAGE_KEYS = {"selection", "accept_poor"}
SELECTION = {"accept", "replace", "keep_existing"}
RUN_STAGES = ("metadata", "structure", "selection", "package")
UPLOAD_LIMIT = 600 * 1024 * 1024  # байт

_running: set[str] = set()
_running_lock = threading.Lock()


class RunIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    stages: list[str] | None = None  # по умолчанию только package; force из API недоступен


class LoadIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sha256: str  # из пробного прогона
    confirm: bool = False


class JobOut(BaseModel):
    job_id: str
    sha256: str | None  # связывает задачу с загруженным файлом
    label: str
    status: str
    reason: str
    created_at: str
    updated_at: str
    package_status: str | None
    blockers: list[str]
    warnings: int
    title: str | None
    in_base: str | None  # book_id, если такой файл уже есть в базе
    removable: bool  # можно перенести в карантин (заблокирована, отвергнута или упала)
    load: dict | None = None  # загрузка в базу: status, stage, message, book_id


def _read_json(path: Path) -> dict | None:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _package_state(job: Job) -> tuple[dict | None, str | None]:
    """Состояние пакета считается на лету по результатам этапов и решениям владельца. Файлы не пишутся."""
    try:
        return package_build.build_manifest(job)[0], None
    except Exception as error:
        return None, f"{type(error).__name__}: {error}"


def _package(job: Job) -> dict | None:
    return _package_state(job)[0]


def _title(job: Job) -> str | None:
    try:
        value = (metadata_extract.effective_metadata(job).get("title") or {}).get("value")
    except Exception:  # неверный override не должен ронять список
        return None
    return value if isinstance(value, str) and value else None


def _removable(job: Job, package: dict | None) -> bool:
    """В карантин можно убрать заблокированные, отвергнутые и неудавшиеся задачи, но не готовые и не работающие."""
    if job.status in ("queued", "running") or job.job_id in _running or load_book.is_loading(job.job_id):
        return False
    if job.status in ("rejected", "failed"):
        return True
    return bool(package and package.get("status") == "blocked")


def _move_job(job: Job, work_dir: Path, root: Path, actor: str) -> list[str]:
    """Переносит папку задачи и принятый файл из incoming/ в карантин. Ничего не удаляется."""
    moved: list[str] = []
    incoming = (Path(work_dir) / "incoming").resolve()
    for origin in job.manifest.get("origins") or []:
        try:
            path = Path(str(origin.get("path", ""))).resolve()
        except (OSError, ValueError):
            continue
        if path.is_file() and incoming in path.parents:
            moved.append(str(quarantine_mod.move(path, "intake_files", root, actor=actor, note=job.job_id)))
    moved.append(str(quarantine_mod.move(job.dir, "intake_jobs", root, actor=actor, note=job.label)))
    return moved


def _in_base(job: Job, reader) -> str | None:
    sha = job.manifest.get("sha256")
    if not sha:
        return None
    try:
        return reader.book_id_by_sha(sha) or None
    except Exception:
        return None


def _out(job: Job, reader) -> JobOut:
    raw = _package(job)
    package = raw or {}
    return JobOut(
        job_id=job.job_id, sha256=job.manifest.get("sha256"), label=job.label, status=job.status,
        reason=str(job.manifest.get("reason") or ""),
        created_at=str(job.manifest.get("created_at") or ""),
        updated_at=str(job.manifest.get("updated_at") or ""),
        package_status=package.get("status"),
        blockers=[str(b.get("code")) for b in package.get("blockers") or [] if isinstance(b, dict)],
        warnings=len(package.get("warnings") or []),
        title=_title(job),
        in_base=_in_base(job, reader),
        removable=_removable(job, raw),
        load=load_book.state(job),
    )


def _bad(message: str) -> HTTPException:
    return HTTPException(422, message)


def validate_override(kind: str, body: dict[str, Any]) -> dict[str, Any]:
    """Проверка решения владельца; возвращает то, что будет записано в файл."""
    if kind == "metadata":
        unknown = sorted(set(body) - set(metadata_extract.FIELDS))
        if unknown:
            raise _bad(f"неизвестные поля: {', '.join(unknown)}")
        for name, value in body.items():
            ok = (isinstance(value, str) and value.strip()) or (isinstance(value, int) and not isinstance(value, bool)) \
                or (isinstance(value, list) and value and all(isinstance(v, str) and v.strip() for v in value))
            if not ok:
                raise _bad(f"{name}: нужна непустая строка, число или список строк")
        return {k: (v.strip() if isinstance(v, str) else v) for k, v in body.items()}
    if kind == "structure":
        unknown = sorted(set(body) - STRUCTURE_KEYS)
        if unknown:
            raise _bad(f"неизвестные ключи: {', '.join(unknown)}")
        if "page_offset" in body and (not isinstance(body["page_offset"], int) or isinstance(body["page_offset"], bool)):
            raise _bad("page_offset: нужно целое число")
        if "toc" in body and not isinstance(body["toc"], list):
            raise _bad("toc: нужен список")
        if "kinds" in body and not isinstance(body["kinds"], dict):
            raise _bad("kinds: нужен объект")
        return dict(body)
    unknown = sorted(set(body) - PACKAGE_KEYS)
    if unknown:
        raise _bad(f"неизвестные ключи: {', '.join(unknown)}")
    if "selection" in body and body["selection"] not in SELECTION:
        raise _bad("selection: accept | replace | keep_existing")
    if "accept_poor" in body and not isinstance(body["accept_poor"], bool):
        raise _bad("accept_poor: нужно true или false")
    return dict(body)


def _free_name(folder: Path, name: str) -> Path:
    target = folder / name
    n = 2
    while target.exists():
        target = folder / f"{Path(name).stem}_{n}{Path(name).suffix}"
        n += 1
    return target


def _start(job_id: str, work_dir: Path) -> bool:
    """Запускает обработку задачи в фоне. Без force и без OCR (он выключен в Config по умолчанию)."""
    with _running_lock:
        if job_id in _running:
            return False
        _running.add(job_id)

    def target() -> None:
        try:
            job = JobStore(work_dir).get(job_id)
            if job is not None:
                run_job(job, Config.from_env(work_dir=work_dir))
        except Exception:
            pass  # run_job сам пишет ошибку в журнал задачи
        finally:
            with _running_lock:
                _running.discard(job_id)

    threading.Thread(target=target, daemon=True, name=f"intake-{job_id}").start()
    return True


def build_router(get_work_dir, get_reader, get_quarantine, get_acquisition_root, get_inbox) -> APIRouter:
    """get_work_dir (data/pdfflow_work), get_reader, get_quarantine, get_acquisition_root, get_inbox: из api_v1."""
    router = APIRouter(prefix="/intake", tags=["intake"])

    def get_store(work_dir: Path = Depends(get_work_dir)) -> JobStore:
        return JobStore(work_dir)

    def find(store: JobStore, job_id: str) -> Job:
        if not JOB_ID.match(job_id):
            raise HTTPException(404, "задача не найдена")
        job = store.get(job_id)
        if job is None:
            raise HTTPException(404, "задача не найдена")
        return job

    def overrides(job: Job) -> dict[str, Any]:
        found: dict[str, Any] = {}
        for kind, name in KINDS.items():
            path = job.dir / name
            if path.exists():
                data = _read_json(path)
                found[kind] = data if data is not None else {"error": "файл не читается"}
        return found

    async def register(target: Path, work_dir: Path, store: JobStore, reader) -> dict:
        """Заводит задачу на принятый файл и запускает обработку новой."""
        config = Config.from_env(work_dir=work_dir)
        job, created = await run_in_threadpool(lambda: store.add(target, copy_mode=config.copy_source))
        started = _start(job.job_id, work_dir) if created else False
        return {"draft": True, "job_id": job.job_id, "created": bool(created), "started": started,
                "in_base": _in_base(job, reader)}

    @router.get("/jobs", response_model=list[JobOut])
    def list_jobs(store: JobStore = Depends(get_store), reader=Depends(get_reader)) -> list[JobOut]:
        return [_out(job, reader) for job in store.list()]

    @router.get("/jobs/{job_id}")
    def get_job(job_id: str, store: JobStore = Depends(get_store), reader=Depends(get_reader)) -> dict:
        job = find(store, job_id)
        try:
            fields: Any = metadata_extract.effective_metadata(job)
            fields_error = None
        except Exception as error:
            fields, fields_error = {}, str(error)
        package, package_error = _package_state(job)
        return {
            "draft": True,
            "job": _out(job, reader).model_dump(),
            "stages": job.manifest.get("stages") or {},
            "package": package,
            "package_error": package_error,
            "metadata": fields,
            "metadata_error": fields_error,
            "overrides": overrides(job),
        }

    @router.get("/jobs/{job_id}/load-plan")
    def load_plan(job_id: str, store: JobStore = Depends(get_store)) -> dict:
        """Пробный прогон загрузки в базу: только чтение."""
        try:
            return load_book.plan(find(store, job_id))
        except load_book.LoadError as error:
            raise HTTPException(error.status, str(error)) from None

    @router.post("/jobs/{job_id}/load")
    def load(job_id: str, body: LoadIn, store: JobStore = Depends(get_store)) -> dict:
        """Запись книги в базу (бэкап, затем приём) фоном. Нужны confirm и sha256 из пробного прогона."""
        if not body.confirm:
            raise _bad("нужно подтверждение загрузки")
        try:
            load_book.start(find(store, job_id), body.sha256)
        except load_book.LoadError as error:
            raise HTTPException(error.status, str(error)) from None
        return {"started": True}

    @router.put("/jobs/{job_id}/override/{kind}")
    async def put_override(job_id: str, kind: str, body: dict[str, Any] = Body(...),
                           store: JobStore = Depends(get_store)) -> dict:
        if kind not in KINDS:
            raise HTTPException(404, "неизвестный вид решения")
        job = find(store, job_id)
        data = validate_override(kind, body)

        def write() -> None:
            atomic_write_json(job.dir / KINDS[kind], data)
            job.log(f"решение владельца {KINDS[kind]} записано через API")

        await run_in_threadpool(write)
        return {"draft": True, "kind": kind, "saved": data}

    @router.post("/jobs/{job_id}/run")
    async def run(job_id: str, body: RunIn | None = None, work_dir: Path = Depends(get_work_dir),
                  store: JobStore = Depends(get_store), reader=Depends(get_reader)) -> dict:
        """Пересчёт лёгких этапов после решений владельца. Без force; распознавание отсюда не запускается."""
        job = find(store, job_id)
        stages = (body.stages if body and body.stages else ["package"])
        bad = [name for name in stages if name not in RUN_STAGES]
        if bad:
            raise _bad(f"этапы недоступны из API: {', '.join(bad)}")
        config = Config.from_env(work_dir=work_dir)
        outcome = await run_in_threadpool(run_job, job, config, None, stages, False)
        fresh = store.get(job_id) or job
        return {"draft": True, "status": outcome.status, "executed": outcome.executed,
                "refreshed": outcome.refreshed, "skipped": outcome.skipped,
                "busy": outcome.busy, "error": outcome.error, "job": _out(fresh, reader).model_dump()}

    @router.post("/upload")
    async def upload(request: Request, filename: str = Query(min_length=1, max_length=300),
                     work_dir: Path = Depends(get_work_dir), store: JobStore = Depends(get_store),
                     reader=Depends(get_reader)) -> dict:
        """Тело запроса: сам PDF. Файл ложится в data/pdfflow_work/incoming, обработка идёт в фоне."""
        name = Path(filename.replace("\\", "/")).name
        if not name.lower().endswith(".pdf"):
            raise _bad("принимаются только файлы PDF")
        incoming = work_dir / "incoming"
        incoming.mkdir(parents=True, exist_ok=True)
        target = _free_name(incoming, name)
        part = target.with_name(target.name + ".part")
        size, first = 0, True
        try:
            with open(part, "wb") as handle:
                async for chunk in request.stream():
                    if first and chunk:
                        if not chunk.startswith(b"%PDF"):
                            raise _bad("это не PDF-файл")
                        first = False
                    size += len(chunk)
                    if size > UPLOAD_LIMIT:
                        raise HTTPException(413, "файл слишком большой")
                    handle.write(chunk)
            if size == 0:
                raise _bad("пустой файл")
            os.replace(part, target)
        except BaseException:
            part.unlink(missing_ok=True)  # временный файл этой же загрузки
            raise
        return await register(target, work_dir, store, reader)

    @router.post("/from-upload/{sha}")
    async def from_upload(sha: str, work_dir: Path = Depends(get_work_dir), store: JobStore = Depends(get_store),
                          reader=Depends(get_reader), root: Path = Depends(get_acquisition_root),
                          inbox: Path = Depends(get_inbox)) -> dict:
        """Копия годного загруженного файла уходит на приём. Повторный вызов новую копию не создаёт."""
        try:
            source, name = await run_in_threadpool(ManualUpload(root, inbox).ready_file, sha, reader)
        except UploadError as error:
            raise HTTPException(error.status, str(error)) from None
        for job in store.list():
            if job.manifest.get("sha256") == sha:
                return {"draft": True, "job_id": job.job_id, "created": False, "started": False,
                        "in_base": _in_base(job, reader)}
        incoming = work_dir / "incoming"
        incoming.mkdir(parents=True, exist_ok=True)
        target = _free_name(incoming, name)
        part = target.with_name(target.name + ".part")
        try:
            await run_in_threadpool(shutil.copyfile, source, part)
            os.replace(part, target)
        except BaseException:
            part.unlink(missing_ok=True)  # временный файл этой же передачи
            raise
        return await register(target, work_dir, store, reader)

    @router.delete("/jobs/{job_id}")
    def remove_job(job_id: str, request: Request, work_dir: Path = Depends(get_work_dir),
                   store: JobStore = Depends(get_store), root: Path = Depends(get_quarantine)) -> dict:
        """Переносит заблокированную, отвергнутую или упавшую задачу в карантин (файлы не удаляются)."""
        job = find(store, job_id)
        if not _removable(job, _package(job)):
            raise HTTPException(409, "Убирать можно только заблокированные, отвергнутые и неудавшиеся задачи")
        actor = request.client.host if request.client else ""
        try:
            moved = _move_job(job, work_dir, root, actor)
        except quarantine_mod.QuarantineError as error:
            raise HTTPException(500, str(error)) from None
        return {"draft": True, "removed": job_id, "moved": moved}

    @router.post("/jobs/cleanup")
    def cleanup(request: Request, work_dir: Path = Depends(get_work_dir),
                store: JobStore = Depends(get_store), root: Path = Depends(get_quarantine)) -> dict:
        """Переносит в карантин все заблокированные, отвергнутые и неудавшиеся задачи."""
        actor = request.client.host if request.client else ""
        removed: list[str] = []
        for job in store.list():
            if not _removable(job, _package(job)):
                continue
            try:
                _move_job(job, work_dir, root, actor)
            except quarantine_mod.QuarantineError as error:
                raise HTTPException(500, f"{error}. Уже перенесено задач: {len(removed)}") from None
            removed.append(job.job_id)
        return {"draft": True, "removed": removed}

    return router
