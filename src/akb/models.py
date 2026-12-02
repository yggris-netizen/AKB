from typing import Literal, Optional
from pydantic import BaseModel, Field

class BookMeta(BaseModel):
    title: str
    authors: list[str] = []
    year: Optional[int] = None
    edition: Optional[int] = None
    publisher: Optional[str] = None
    language: str = "unknown"
    isbn: Optional[str] = None
    topics: list[str] = []
    level: Literal["beginner", "intermediate", "advanced", "unknown"] = "unknown"
    book_type: Literal["textbook", "reference", "course", "paper", "unknown"] = "unknown"
    confidence: float = Field(ge=0, le=1)
    evidence_pages: list[int] = []
    needs_review: bool = False

class Chunk(BaseModel):
    chunk_id: str
    book_id: str
    text: str
    page_start: int
    page_end: int
    chapter: Optional[str] = None
    section: Optional[str] = None

# ==========================================
# Модели учебного контура (Этап 1)
# ==========================================

class Specialization(BaseModel):
    id: str
    name: str
    description: str | None = None
    status: str = "draft"

class Subject(BaseModel):
    id: str
    specialization_id: str
    name: str
    description: str | None = None
    order_index: int = 0
    status: str = "draft"

class Topic(BaseModel):
    id: str
    subject_id: str
    name: str
    description: str | None = None
    order_index: int = 0
    status: str = "draft"
    completion_rule: str | None = None

class LearningUnit(BaseModel):
    id: str
    topic_id: str
    title: str
    type: str  # например: "paragraph", "page_range", "graphic", "task"
    order_index: int = 0
    is_required: bool = True
    status: str = "draft"

class BookChapter(BaseModel):
    id: str
    book_id: str
    title: str
    number: int | None = None
    start_page: int | None = None
    end_page: int | None = None
    source_toc_entry: str | None = None
    verification_status: str = "not_verified"

class BookSection(BaseModel):
    id: str
    chapter_id: str
    title: str
    number: int | None = None
    start_page: int | None = None
    end_page: int | None = None
    source_toc_entry: str | None = None
    verification_status: str = "not_verified"

class Page(BaseModel):
    id: str
    book_id: str
    page_number: int
    text_extraction_status: str = "not_extracted"
    ocr_confidence: float | None = None
    has_text_layer: bool | None = None

class GraphicAsset(BaseModel):
    id: str
    book_id: str
    page_id: str | None = None
    section_id: str | None = None
    asset_type: str  # например: "image", "table", "formula"
    file_path: str | None = None
    caption: str | None = None
    extraction_status: str = "not_extracted"
    verification_status: str = "not_verified"

class LearningUnitLink(BaseModel):
    id: str
    learning_unit_id: str
    book_id: str
    chapter_id: str | None = None
    section_id: str | None = None
    page_start: int | None = None
    page_end: int | None = None
    link_type: str  # например: "primary", "additional"
    is_required: bool = True
