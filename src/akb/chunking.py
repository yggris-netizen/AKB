import hashlib
import re
from .config import CHUNK_SIZE, CHUNK_OVERLAP
from .models import Chunk
from .textclean import build_vocab, join_hyphenated


def split_text(text: str) -> list[str]:
    """Разбивает текст на чанки по абзацам с учётом CHUNK_SIZE и CHUNK_OVERLAP."""
    text = re.sub(r"\n{3,}", "\n\n", text).strip()
    if len(text) <= CHUNK_SIZE:
        return [text]
    
    chunks = []
    start = 0
    while start < len(text):
        end = min(start + CHUNK_SIZE, len(text))
        boundary = text.rfind("\n\n", start, end)
        if boundary > start + CHUNK_SIZE // 2:
            end = boundary
        chunk = text[start:end].strip()
        if chunk:
            chunks.append(chunk)
        if end >= len(text):
            break
        start = max(end - CHUNK_OVERLAP, start + 1)
    return chunks


def _split_by_paragraphs(book_id: str, text: str, page_start: int, page_end: int) -> list[Chunk]:
    """Внутренняя функция: разбивает текст страницы на чанки по абзацам."""
    paragraphs = re.split(r'\n\s*\n', text)
    chunks = []
    current_chunk_text = []
    current_length = 0
    
    for para in paragraphs:
        para = para.strip()
        if not para:
            continue
            
        para_len = len(para)
        
        if para_len > CHUNK_SIZE:
            if current_chunk_text:
                chunks.append(_create_chunk(book_id, "\n\n".join(current_chunk_text), page_start, page_end))
                current_chunk_text = []
                current_length = 0
            
            for i in range(0, para_len, CHUNK_SIZE - CHUNK_OVERLAP):
                sub_text = para[i:i + CHUNK_SIZE]
                chunks.append(_create_chunk(book_id, sub_text, page_start, page_end))
        else:
            if current_length + para_len + 2 > CHUNK_SIZE and current_chunk_text:
                chunks.append(_create_chunk(book_id, "\n\n".join(current_chunk_text), page_start, page_end))
                current_chunk_text = [para]
                current_length = para_len
            else:
                current_chunk_text.append(para)
                current_length += para_len + 2
                
    if current_chunk_text:
        chunks.append(_create_chunk(book_id, "\n\n".join(current_chunk_text), page_start, page_end))
        
    return chunks


def _create_chunk(book_id: str, text: str, page_start: int, page_end: int) -> Chunk:
    """Создаёт объект Chunk с уникальным ID на основе хэша текста."""
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:12]
    return Chunk(
        chunk_id=f"{book_id}:{digest}",
        book_id=book_id,
        text=text,
        page_start=page_start,
        page_end=page_end,
        chapter=None,
        section=None,
    )


def make_chunks(book_id: str, markdown: str, clean: bool = True) -> list[Chunk]:
    """Разбивает Markdown на чанки, сохраняя реальные номера страниц из маркеров <!-- PAGE N -->."""
    chunks = []
    vocab = build_vocab(markdown) if clean else None

    def _prep(t: str) -> str:
        return join_hyphenated(t, vocab) if clean else t

    page_blocks = re.split(r'(<!-- PAGE \d+ -->)', markdown)
    
    current_page_text = []
    current_page_num = 1
    page_start = 1
    
    for block in page_blocks:
        if not block.strip():
            continue
            
        page_match = re.match(r'<!-- PAGE (\d+) -->', block.strip())
        if page_match:
            if current_page_text:
                text_to_chunk = _prep("\n".join(current_page_text)).strip()
                if text_to_chunk:
                    sub_chunks = _split_by_paragraphs(book_id, text_to_chunk, page_start, current_page_num)
                    chunks.extend(sub_chunks)
            
            current_page_num = int(page_match.group(1))
            page_start = current_page_num
            current_page_text = []
        else:
            current_page_text.append(block)
            
    if current_page_text:
        text_to_chunk = _prep("\n".join(current_page_text)).strip()
        if text_to_chunk:
            sub_chunks = _split_by_paragraphs(book_id, text_to_chunk, page_start, current_page_num)
            chunks.extend(sub_chunks)
            
    return chunks