"""API ручной загрузки: /api/v1/acquisition/manual. Основная база только читается.

Подключается из api_v1 (там же токен и общие зависимости): router.include_router(build_router(...)).
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Path as PathParam, Query, Request
from pydantic import BaseModel, ConfigDict
from starlette.concurrency import run_in_threadpool

from . import quarantine
from .acquisition.manual import UPLOAD_LIMIT, ManualUpload, UploadError

SHA_PARAM = PathParam(pattern=r"^[0-9a-f]{64}$")


class DuplicateOut(BaseModel):
    book_id: str
    title: str
    authors: str


class StagedOut(BaseModel):
    sha256: str
    original_name: str
    size: int
    uploaded_at: str
    status: str  # ready | duplicate | needs_ocr | unreadable | sent_to_inbox | rejected
    route: str
    reason: str
    pages: int
    text_ratio: float
    facts: dict[str, Any]
    duplicate_of: DuplicateOut | None
    inbox_name: str | None


class CommitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rights_confirmed: bool = False


def _http(error: UploadError) -> HTTPException:
    return HTTPException(error.status, str(error))


def build_router(get_reader, get_root, get_inbox,
                 get_quarantine=quarantine.get_quarantine_dir) -> APIRouter:
    """get_reader, get_root (data/acquisition), get_inbox — зависимости из api_v1."""
    router = APIRouter(prefix="/acquisition/manual", tags=["acquisition"])

    def get_manual(root: Path = Depends(get_root), inbox: Path = Depends(get_inbox)) -> ManualUpload:
        return ManualUpload(root, inbox)

    @router.get("", response_model=list[StagedOut])
    def list_uploads(manual: ManualUpload = Depends(get_manual),
                     reader=Depends(get_reader)) -> list[dict]:
        try:
            return manual.list(reader)
        except UploadError as error:
            raise _http(error) from None

    @router.post("/upload", response_model=StagedOut)
    async def upload(request: Request, filename: str = Query(min_length=1, max_length=300),
                     manual: ManualUpload = Depends(get_manual),
                     reader=Depends(get_reader)) -> dict:
        """Тело запроса: сам PDF. Файл ложится в data/acquisition, в базу и inbox не попадает."""
        sink = manual.sink(UPLOAD_LIMIT)
        try:
            async for part in request.stream():
                sink.write(part)
            return await run_in_threadpool(sink.finish, filename, reader)
        except UploadError as error:
            sink.abort()
            raise _http(error) from None
        except BaseException:
            sink.abort()
            raise

    @router.get("/{sha}", response_model=StagedOut)
    def one_upload(sha: str = SHA_PARAM, manual: ManualUpload = Depends(get_manual),
                   reader=Depends(get_reader)) -> dict:
        try:
            return manual.get(sha, reader)
        except UploadError as error:
            raise _http(error) from None

    @router.post("/{sha}/commit", response_model=StagedOut)
    def commit(body: CommitIn, sha: str = SHA_PARAM, manual: ManualUpload = Depends(get_manual),
               reader=Depends(get_reader)) -> dict:
        """Переносит файл в inbox. Приём в базу выполняется отдельно: akb ingest."""
        try:
            return manual.commit(sha, body.rights_confirmed, reader)
        except UploadError as error:
            raise _http(error) from None

    @router.post("/{sha}/reject", response_model=StagedOut)
    def reject(sha: str = SHA_PARAM, manual: ManualUpload = Depends(get_manual),
               reader=Depends(get_reader)) -> dict:
        try:
            return manual.reject(sha, reader)
        except UploadError as error:
            raise _http(error) from None

    @router.delete("/{sha}")
    def remove_upload(request: Request, sha: str = SHA_PARAM, manual: ManualUpload = Depends(get_manual),
                      reader=Depends(get_reader),
                      quarantine_dir: Path = Depends(get_quarantine)) -> dict:
        """Переносит отклонённый, дубль, скан или нечитаемый файл в карантин."""
        actor = request.client.host if request.client else ""
        try:
            return manual.remove(sha, reader, lambda path: quarantine.move(
                path, "uploads", quarantine_dir, actor=actor, note="загрузка"))
        except UploadError as error:
            raise _http(error) from None
        except quarantine.QuarantineError as error:
            raise HTTPException(500, str(error)) from None

    return router
