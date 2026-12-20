"""API «золотого списка»: /api/v1/golden. Основная база только читается, ничего не скачивается.

Составление списка по теме: модель предлагает книги, каждая сверяется с каталогами и с базой.
Сохраняется только то, что вы подтвердили, как новый список-черновик.
"""
from __future__ import annotations

from datetime import date
from pathlib import Path

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from . import golden, golden_gen, quarantine
from .usage import DailyBudget


class SummaryOut(BaseModel):
    in_base: int
    open_check: int
    need_get: int
    total: int


class EntryOut(BaseModel):
    id: str
    title: str
    authors: str
    language: str
    role: str  # core | deepening | reference
    topic: str
    why: str
    status: str  # in_base | open_check | need_get
    license_note: str
    book_id: str | None
    base_title: str | None
    base_authors: str | None
    original_title: str = ""
    year: int | None = None
    check: str = ""  # confirmed | weak | not_found | unchecked | пусто для ручного списка
    source: str = ""
    source_url: str = ""


class GoldenOut(BaseModel):
    id: str
    title: str
    audience: str
    note: str
    status: str  # draft | reviewed
    summary: SummaryOut
    entries: list[EntryOut]


class GoldenItem(BaseModel):
    id: str
    title: str
    status: str
    total: int
    in_base: int


class GenerateIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(min_length=1, max_length=400)
    level: str = "beginner"
    count: int = 10


class CandidateOut(BaseModel):
    id: str
    title: str
    original_title: str
    authors: str
    year: int | None
    language: str
    role: str
    topic: str
    why: str
    check: str
    source: str
    source_url: str
    check_note: str
    found_title: str
    found_year: int | None
    in_base: bool
    book_id: str | None
    base_title: str | None


class CheckSummary(BaseModel):
    confirmed: int
    weak: int
    not_found: int
    unchecked: int
    in_base: int


class GenerateOut(BaseModel):
    topic: str
    level: str
    provider: str
    cloud: bool
    dropped: int
    cloud_left: int
    summary: CheckSummary
    entries: list[CandidateOut]


class SaveEntry(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    title: str
    original_title: str = ""
    authors: str = ""
    year: int | None = None
    language: str = ""
    role: str
    topic: str = ""
    why: str = ""
    check: str = ""
    source: str = ""
    source_url: str = ""


class SaveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(min_length=1, max_length=400)
    level: str = "beginner"
    provider: str = ""
    entries: list[SaveEntry] = Field(min_length=1, max_length=40)


class UsageOut(BaseModel):
    limit: int
    used: int
    left: int


def _http(error: Exception) -> HTTPException:
    return HTTPException(getattr(error, "status", 422), str(error))


def build_router(get_reader, get_folder, get_llm, get_budget,
                 get_quarantine=quarantine.get_quarantine_dir) -> APIRouter:
    """get_reader — каталог базы; get_folder — learning/golden; get_llm — функция модели; get_budget — дневной лимит."""
    router = APIRouter(prefix="/golden", tags=["golden"])

    @router.get("", response_model=list[GoldenItem])
    def list_lists(folder: Path = Depends(get_folder), reader=Depends(get_reader)) -> list[dict]:
        items = []
        books = reader.books()
        for list_id in golden.available(folder):
            try:
                data = golden.resolve(golden.load(golden.list_path(folder, list_id), list_id), books)
            except golden.GoldenError as error:
                raise _http(error) from None
            items.append({"id": list_id, "title": data["title"], "status": data["status"],
                          "total": data["summary"]["total"], "in_base": data["summary"]["in_base"]})
        return items

    @router.get("/usage", response_model=UsageOut)
    def usage(budget: DailyBudget = Depends(get_budget)) -> dict:
        return {"limit": budget.limit, "used": budget.used(), "left": budget.left()}

    @router.post("/generate", response_model=GenerateOut)
    def generate(body: GenerateIn, reader=Depends(get_reader), llm=Depends(get_llm),
                 budget: DailyBudget = Depends(get_budget)) -> dict:
        """Составляет и проверяет список. Облако идёт, пока есть дневной лимит, иначе локальная модель."""
        try:
            result = golden_gen.generate(body.topic, body.level, body.count, reader.books(), llm, budget.left() > 0)
        except (golden_gen.GenerationError, golden.GoldenError) as error:
            raise _http(error) from None
        if result["cloud"]:
            budget.spend()
        return {**result, "cloud_left": budget.left()}

    @router.post("/drafts", response_model=GoldenOut)
    def save_draft(body: SaveIn, folder: Path = Depends(get_folder), reader=Depends(get_reader)) -> dict:
        """Сохраняет подтверждённые вами книги как новый список-черновик (существующие не меняются)."""
        if body.level not in golden_gen.LEVELS:
            raise HTTPException(422, "Уровень: beginner, intermediate или advanced")
        today = date.today()
        try:
            data = golden_gen.draft_data(" ".join(body.topic.split()), body.level, body.provider or "модель",
                                         [e.model_dump() for e in body.entries], today)
            list_id = golden.new_draft_id(folder, today.strftime("%Y%m%d"))
            golden.save(folder, list_id, data)
            return golden.resolve(golden.load(golden.list_path(folder, list_id), list_id), reader.books())
        except golden.GoldenError as error:
            raise _http(error) from None

    @router.get("/{list_id}", response_model=GoldenOut)
    def one_list(list_id: str, folder: Path = Depends(get_folder), reader=Depends(get_reader)) -> dict:
        try:
            data = golden.load(golden.list_path(folder, list_id), list_id)
            return golden.resolve(data, reader.books())
        except golden.GoldenError as error:
            raise _http(error) from None

    @router.delete("/{list_id}")
    def delete_list(list_id: str, request: Request, folder: Path = Depends(get_folder),
                    quarantine_dir: Path = Depends(get_quarantine)) -> dict:
        """Переносит файл списка в карантин. Список основной программы не трогается."""
        if list_id == "ai_ml":
            raise HTTPException(422, "Список основной программы удалить нельзя")
        actor = request.client.host if request.client else ""
        try:
            path = golden.list_path(folder, list_id)
            if not path.is_file():
                raise golden.GoldenError("Список не найден", 404)
            quarantine.move(path, "golden", quarantine_dir, actor=actor, note="список книг")
        except golden.GoldenError as error:
            raise _http(error) from None
        except quarantine.QuarantineError as error:
            raise HTTPException(500, str(error)) from None
        return {"removed": list_id}

    return router
