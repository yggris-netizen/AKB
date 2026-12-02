from pydantic import BaseModel, Field
from typing import List, Optional, Any
from datetime import datetime, timezone

class Evidence(BaseModel):
    field_name: str
    value: Any
    source_type: str  # e.g., "pdf_text", "llm", "openlibrary"
    source_ref: str   # e.g., "page 3" or "isbn: 978-..."
    pdf_page: Optional[int] = None
    observed_at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat().replace('+00:00', 'Z'))

class MetadataCandidate(BaseModel):
    title: Optional[str] = None
    subtitle: Optional[str] = None
    original_title: Optional[str] = None
    authors: List[str] = Field(default_factory=list)
    translators: List[str] = Field(default_factory=list)
    publication_year: Optional[int] = None
    edition_statement: Optional[str] = None
    volume: Optional[str] = None
    publisher: Optional[str] = None
    language: Optional[str] = None
    original_language: Optional[str] = None
    isbn_candidates: List[str] = Field(default_factory=list)
    doi: Optional[str] = None
    subjects: List[str] = Field(default_factory=list)
    evidence: List[Evidence] = Field(default_factory=list)