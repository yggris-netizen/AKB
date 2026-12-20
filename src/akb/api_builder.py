"""API сборки черновика программы по книгам: /api/v1/program-builder. Основная база только читается."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field

from . import golden_gen, program_builder, programs
from .usage import DailyBudget


class PreviewIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    topic: str = Field(min_length=1, max_length=400)
    level: str = "beginner"
    lessons: int = 6
    book_ids: list[str] = Field(min_length=1, max_length=8)


class PreviewOut(BaseModel):
    program: dict[str, Any]
    warnings: list[str]
    provider: str
    cloud: bool
    cloud_left: int
    summary: dict[str, int]


class SaveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    program_id: str = Field(min_length=1, max_length=40)
    title: str = Field(min_length=1, max_length=120)
    program: dict[str, Any]


class SavedOut(BaseModel):
    id: str
    title: str
    status: str
    lessons: int


def _http(error: Exception) -> HTTPException:
    return HTTPException(getattr(error, "status", 422), str(error))


def build_router(get_reader, get_llm, get_budget, get_store) -> APIRouter:
    router = APIRouter(prefix="/program-builder", tags=["program-builder"])

    @router.post("/preview", response_model=PreviewOut)
    def preview(body: PreviewIn, reader=Depends(get_reader), llm=Depends(get_llm),
                budget: DailyBudget = Depends(get_budget)) -> dict:
        """Собирает черновик, ничего не сохраняя. Облако идёт, пока есть дневной лимит."""
        try:
            result = program_builder.build(body.topic, body.level, body.lessons, body.book_ids, reader, llm,
                                           budget.left() > 0)
        except (program_builder.BuildError, golden_gen.GenerationError) as error:
            raise _http(error) from None
        if result["cloud"]:
            budget.spend()
        return {**result, "cloud_left": budget.left()}

    @router.post("/save", response_model=SavedOut)
    def save(body: SaveIn, store: programs.ProgramStore = Depends(get_store)) -> dict:
        """Регистрирует собранную программу со статусом draft (существующую не перезаписывает)."""
        try:
            program_builder.validate(body.program)
            info = store.register(body.program_id, body.title.strip(), domain=str(body.program.get("topic") or "")[:80],
                                  level=str(body.program.get("level") or ""), status="draft", program=body.program)
        except program_builder.BuildError as error:
            raise _http(error) from None
        except programs.ProgramError as error:
            raise _http(error) from None
        return {"id": info.id, "title": info.title, "status": info.status, "lessons": len(body.program["lessons"])}

    return router
