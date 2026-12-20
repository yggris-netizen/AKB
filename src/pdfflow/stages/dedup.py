"""Этап dedup: сверка файла с известными книгами проекта. Только чтение.

Точное совпадение sha256 с известной книгой останавливает задачу (`rejected`).
Похожие по названию и числу страниц книги только записываются в артефакт:
решение о них принимает этап selection.
Без снимка известных книг (`Config.known_books_file`) сверка пропускается.
"""

from __future__ import annotations

from pathlib import Path

try:
    import pymupdf
except ImportError:  # PyMuPDF до 1.24.3 импортируется как fitz
    import fitz as pymupdf  # type: ignore[no-redef]

from ..known_books import load_known_books, normalize_tokens, title_similarity
from ..stage import StageContext, StageResult

SCHEMA = 1
CANDIDATE_LIMIT = 5


def _pdf_title_and_pages(path: Path) -> tuple[str, int]:
    try:
        doc = pymupdf.open(path)
    except Exception:
        return "", 0
    with doc:
        if doc.needs_pass:
            return "", 0
        meta = doc.metadata or {}
        return (meta.get("title") or "").strip(), doc.page_count


def run(ctx: StageContext) -> StageResult:
    job, config = ctx.job, ctx.config
    if not config.known_books_file:
        ctx.log("снимок известных книг не задан: сверка пропущена")
        artifact = {"schema": SCHEMA, "checked": False, "exact": [], "candidates": []}
        return StageResult(summary={"checked": False}, artifact=artifact)

    known = load_known_books(config.known_books_file)
    sha = job.manifest["sha256"].lower()
    exact = [k.brief() for k in known if k.sha256 and k.sha256 == sha]

    title, pages = _pdf_title_and_pages(job.source_path)
    tokens = normalize_tokens(title)
    title_source = "pdf_meta"
    if len(tokens) < 2:
        tokens = normalize_tokens(Path(job.manifest["name"]).stem)
        title_source = "file_name"

    candidates = []
    for book in known:
        if book.sha256 and book.sha256 == sha:
            continue
        similarity = title_similarity(tokens, book.title_tokens)
        if similarity < config.title_match_ratio:
            continue
        if pages and book.pages and abs(pages - book.pages) / max(pages, book.pages) > config.pages_tolerance:
            continue
        candidates.append({**book.brief(), "title_similarity": round(similarity, 3)})
    candidates.sort(key=lambda c: -c["title_similarity"])

    artifact = {
        "schema": SCHEMA,
        "checked": True,
        "known_total": len(known),
        "new": {"sha256": sha, "title": title, "title_source": title_source, "pages": pages},
        "exact": exact,
        "candidates": candidates[:CANDIDATE_LIMIT],
    }
    summary = {"checked": True, "exact": len(exact), "candidates": len(candidates)}
    ctx.log(f"известных книг: {len(known)}, точных совпадений: {len(exact)}, похожих: {len(candidates)}")
    if exact:
        book_id = exact[0]["book_id"]
        return StageResult(
            summary=summary,
            artifact=artifact,
            stop_status="rejected",
            stop_reason=f"уже в базе: {book_id}",
        )
    return StageResult(summary=summary, artifact=artifact)
