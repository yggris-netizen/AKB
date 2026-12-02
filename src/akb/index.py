import chromadb
from ollama import embed
from .config import CHROMA_DIR, EMBEDDING_MODEL
from .models import Chunk

EMBEDDING_BATCH_SIZE = 50  # Размер батча для Ollama embed API

def _generate_embeddings(texts: list[str]) -> list[list[float]]:
    """Генерирует эмбеддинги батчами через Ollama."""
    all_embeddings = []
    for i in range(0, len(texts), EMBEDDING_BATCH_SIZE):
        batch = texts[i:i + EMBEDDING_BATCH_SIZE]
        response = embed(model=EMBEDDING_MODEL, input=batch)
        all_embeddings.extend(response["embeddings"])
    return all_embeddings

def index_book(book_id: str, chunks: list[Chunk]) -> None:
    """Индексирует чанки книги в ChromaDB с защитой от дубликатов ID."""
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    collection = client.get_or_create_collection("textbooks")
    
    # Дедупликация чанков по chunk_id (защита от DuplicateIDError)
    unique_chunks = {}
    for c in chunks:
        if c.chunk_id not in unique_chunks:
            unique_chunks[c.chunk_id] = c
            
    chunks_to_index = list(unique_chunks.values())
    
    if not chunks_to_index:
        return
        
    # Генерируем эмбеддинги через Ollama (модель nomic-embed-text, размерность 768)
    texts = [c.text for c in chunks_to_index]
    embeddings = _generate_embeddings(texts)
        
    collection.upsert(
        ids=[c.chunk_id for c in chunks_to_index],
        documents=texts,
        embeddings=embeddings,
        metadatas=[
            {
                "book_id": c.book_id,
                "page_start": c.page_start,
                "page_end": c.page_end,
                "chapter": c.chapter or "",
                "section": c.section or "",
            }
            for c in chunks_to_index
        ],
    )