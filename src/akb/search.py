import logging
import os
import re
from contextlib import closing

import chromadb
from ollama import chat, embed

from .config import CHAT_MODEL, CHROMA_DIR, EMBEDDING_MODEL
from .db import connect_readonly

log = logging.getLogger(__name__)

RRF_K = 60
NO_ANSWER = "В предоставленных фрагментах нет ответа"
INCLUDE_UNREVIEWED = os.getenv("AKB_SEARCH_INCLUDE_UNREVIEWED", "false").strip().lower() in ("1", "true", "yes")
CHAT_NUM_CTX = int(os.getenv("AKB_CHAT_NUM_CTX", "8192"))

_client = None


def _collection():
    """Клиент Chroma создаётся один раз на процесс."""
    global _client
    if _client is None:
        _client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    return _client.get_or_create_collection("textbooks")


def _sanitize_fts_query(query: str) -> str:
    """
    Безопасный FTS5-запрос: каждый токен в двойных кавычках, токены через OR.
    Пустая строка, если значимых токенов нет.
    """
    if not query:
        return ""
    tokens: list[str] = []
    for raw in query.split():
        cleaned = re.sub(r"[^\w\-]", " ", raw, flags=re.UNICODE)
        for piece in cleaned.split():
            if len(piece) >= 2:
                tokens.append('"' + piece.replace('"', '""') + '"')
    return " OR ".join(tokens)


def page_label(page_start, page_end) -> str:
    ps_ok = page_start not in (None, "?")
    pe_ok = page_end not in (None, "?")
    if not ps_ok and not pe_ok:
        return "стр. ?"
    if ps_ok and not pe_ok:
        return f"стр. {page_start}"
    try:
        if int(page_start) == int(page_end):
            return f"стр. {page_start}"
    except (TypeError, ValueError):
        pass
    return f"стр. {page_start}-{page_end}"


_HIDDEN_QUALITY = ("ocr_unreliable", "excluded")


def _quality_clause(conn) -> str:
    """Скрывает книги с признаком качества (если колонка есть в БД)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(books)").fetchall()}
    if "quality_status" not in cols:
        return ""
    hidden = ",".join(f"'{q}'" for q in _HIDDEN_QUALITY)
    return f" AND COALESCE(quality_status, '') NOT IN ({hidden})"


def allowed_book_ids(conn=None) -> list[str]:
    """Книги, допустимые для обычного поиска."""
    own = conn is None
    if own:
        conn = connect_readonly()
    try:
        if INCLUDE_UNREVIEWED:
            sql = "SELECT book_id FROM books WHERE status = 'indexed'"
        else:
            sql = (
                "SELECT book_id FROM books WHERE status = 'indexed' AND ("
                "metadata_status = 'manual_confirmed' OR "
                "(metadata_status = 'auto_confirmed' AND COALESCE(needs_review, 0) = 0))"
            )
        return [r[0] for r in conn.execute(sql + _quality_clause(conn)).fetchall()]
    finally:
        if own:
            conn.close()


def search_hybrid(query: str, top_k: int = 6, book_ids: list[str] | None = None,
                  status: dict | None = None) -> list[dict]:
    """status, если передан, получает ключ "vector": отработал ли векторный поиск."""
    with closing(connect_readonly()) as conn:
        allowed = allowed_book_ids(conn)
    if book_ids is not None:
        wanted = set(book_ids)
        allowed = [b for b in allowed if b in wanted]
    if not allowed:
        return []

    merged: dict[str, dict] = {}

    # --- FTS5 ---
    fts_query = _sanitize_fts_query(query)
    if fts_query:
        marks = ",".join("?" * len(allowed))
        with closing(connect_readonly()) as conn:
            rows = conn.execute(
                f"""
                SELECT c.chunk_id, c.book_id, c.text, c.page_start, c.page_end,
                       bm25(chunks_fts) AS score
                FROM chunks_fts
                JOIN chunks c ON chunks_fts.chunk_id = c.chunk_id
                WHERE chunks_fts MATCH ? AND c.book_id IN ({marks})
                ORDER BY score ASC
                LIMIT ?
                """,
                (fts_query, *allowed, top_k * 3),
            ).fetchall()
        for rank, row in enumerate(rows, start=1):
            merged[row["chunk_id"]] = {
                "chunk_id": row["chunk_id"],
                "book_id": row["book_id"],
                "text": row["text"],
                "page_start": row["page_start"],
                "page_end": row["page_end"],
                "rrf_score": 1.0 / (RRF_K + rank),
                "sources": ["fts"],
                "distance": None,
            }

    # --- Векторный поиск (при сбое Ollama/Chroma остаётся только FTS) ---
    result = None
    try:
        vector = embed(model=EMBEDDING_MODEL, input=query)["embeddings"][0]
        result = _collection().query(
            query_embeddings=[vector],
            n_results=top_k * 3,
            where={"book_id": {"$in": allowed}},
            include=["documents", "metadatas", "distances"],
        )
        if status is not None:
            status["vector"] = True
    except Exception as exc:  # noqa: BLE001
        if status is not None:
            status["vector"] = False
        log.warning("Векторный поиск недоступен, использую только FTS: %s", exc)

    ids = (result or {}).get("ids") or []
    if ids and ids[0]:
        for rank in range(1, len(ids[0]) + 1):
            i = rank - 1
            chunk_id = ids[0][i]
            meta = result["metadatas"][0][i] or {}
            distance = result["distances"][0][i]
            if chunk_id in merged:
                hit = merged[chunk_id]
                hit["rrf_score"] += 1.0 / (RRF_K + rank)
                hit["sources"].append("vector")
                hit["distance"] = distance
                if hit["page_start"] in (None, "?"):
                    hit["page_start"] = meta.get("page_start")
                    hit["page_end"] = meta.get("page_end")
            else:
                merged[chunk_id] = {
                    "chunk_id": chunk_id,
                    "book_id": meta.get("book_id"),
                    "text": result["documents"][0][i],
                    "page_start": meta.get("page_start"),
                    "page_end": meta.get("page_end"),
                    "rrf_score": 1.0 / (RRF_K + rank),
                    "sources": ["vector"],
                    "distance": distance,
                }

    top = sorted(merged.values(), key=lambda x: x["rrf_score"], reverse=True)[:top_k]
    if not top:
        return []

    titles: dict[str, str] = {}
    book_ids_found = list({h["book_id"] for h in top if h["book_id"]})
    if book_ids_found:
        marks = ",".join("?" * len(book_ids_found))
        with closing(connect_readonly()) as conn:
            for row in conn.execute(
                f"SELECT book_id, title FROM books WHERE book_id IN ({marks})", book_ids_found
            ).fetchall():
                titles[row["book_id"]] = row["title"]

    return [
        {
            "chunk_id": h["chunk_id"],
            "book_id": h["book_id"],
            "book_title": titles.get(h["book_id"], h["book_id"]),
            "text": h["text"],
            "page_start": h["page_start"],
            "page_end": h["page_end"],
            "distance": h["distance"],  # None, если фрагмент найден только через FTS
            "rrf_score": h["rrf_score"],
            "sources": ", ".join(h["sources"]),
        }
        for h in top
    ]


def search(query: str, top_k: int = 6) -> list[dict]:
    return search_hybrid(query, top_k)


# ---------------------------------------------------------------- ответ

_OPEN = "<" + "think" + ">"
_CLOSE = "<" + "/think" + ">"
_THINK_RE = re.compile(re.escape(_OPEN) + ".*?" + re.escape(_CLOSE), re.DOTALL | re.IGNORECASE)
_MD_LINK_URL_RE = re.compile(r"(\[[^\]]*\])\((?:https?://|www\.)[^)]*\)")
_FAKE_PAGE_RE = re.compile(r"\[[^\]]*стр\.[^\]]*\]", re.IGNORECASE)
_URL_RE = re.compile(r"(?:https?://|www\.)\S+")
_CITE_RE = re.compile(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]")
_SOURCES_HEADING_RE = re.compile(r"^\W*источники?\W*$", re.IGNORECASE | re.MULTILINE)


def _strip_think(text: str) -> str:
    text = _THINK_RE.sub("", text)
    pos = text.lower().find(_OPEN)
    if pos != -1:  # незакрытый блок: берём только то, что до него
        text = text[:pos]
    return text.replace(_CLOSE, "").strip()


def postprocess_answer(raw: str, hits: list[dict]) -> str:
    """Очищает ответ модели и строит список источников из реальных фрагментов."""
    text = _strip_think(raw or "")
    text = _MD_LINK_URL_RE.sub(r"\1", text)
    text = _FAKE_PAGE_RE.sub("", text)   # ссылки с «стр.» от модели не принимаем
    text = _URL_RE.sub("", text)
    text = _SOURCES_HEADING_RE.sub("", text)

    if NO_ANSWER.lower() in text.lower():
        return NO_ANSWER + "."

    cited: list[int] = []

    def _fix(match: re.Match) -> str:
        nums = [int(n) for n in re.findall(r"\d+", match.group(1))]
        valid = [n for n in nums if 1 <= n <= len(hits)]
        for n in valid:
            if n not in cited:
                cited.append(n)
        return "".join(f"[{n}]" for n in valid)

    text = _CITE_RE.sub(_fix, text)
    text = re.sub(r"\n{3,}", "\n\n", text).strip()

    if not text:
        return "Модель не вернула ответ."
    if not cited:
        return text + "\n\n[⚠️ Ответ не подтверждён ссылками на найденные фрагменты, считайте его непроверенным.]"

    lines = [
        f"[{n}] {hits[n - 1]['book_title']}, {page_label(hits[n - 1]['page_start'], hits[n - 1]['page_end'])}"
        for n in cited
    ]
    return text + "\n\nИсточники:\n" + "\n".join(lines)


def answer_from_hits(question: str, hits: list[dict]) -> str:
    if not hits:
        return "В базе не найдено релевантных фрагментов."

    context = "\n\n".join(
        f"[{i}] (книга: {h['book_title']}, {page_label(h['page_start'], h['page_end'])})\n{h['text']}"
        for i, h in enumerate(hits, start=1)
    )
    try:
        response = chat(
            model=CHAT_MODEL,
            messages=[
                {
                    "role": "system",
                    "content": (
                        "Ты строгий ассистент. Отвечай ТОЛЬКО по фрагментам КОНТЕКСТА.\n"
                        "1. Каждое утверждение сопровождай номером фрагмента в квадратных скобках: [1] или [2][3].\n"
                        "2. Не пиши названия книг, номера страниц и интернет-ссылки: источники добавит система.\n"
                        "3. Не используй знания вне КОНТЕКСТА.\n"
                        f"4. Если в КОНТЕКСТЕ нет ответа, напиши ровно: {NO_ANSWER}."
                    ),
                },
                {"role": "user", "content": f"КОНТЕКСТ:\n{context}\n\nВОПРОС: {question}"},
            ],
            options={"temperature": 0.0, "num_ctx": CHAT_NUM_CTX},
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("Модель ответа недоступна: %s", exc)
        return (
            "Модель ответа недоступна. "
            "Найденные фрагменты можно посмотреть в результатах поиска."
        )
    return postprocess_answer(response.message.content or "", hits)


def answer_question(question: str, top_k: int = 6) -> str:
    return answer_from_hits(question, search(question, top_k=top_k))