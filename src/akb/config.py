import os
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parents[2]
load_dotenv(BASE_DIR / ".env")


def resolve_path(value, base: Path = BASE_DIR) -> Path:
    """Относительные пути считаются от корня проекта, а не от текущей папки."""
    p = Path(value)
    return p if p.is_absolute() else (base / p)


DATA_DIR = resolve_path(os.getenv("AKB_DATA_DIR", "data"))
DB_PATH = resolve_path(os.getenv("AKB_DB_PATH", str(DATA_DIR / "knowledge_base.sqlite3")))
CHROMA_DIR = resolve_path(os.getenv("AKB_CHROMA_DIR", str(DATA_DIR / "chroma")))
INBOX_DIR = resolve_path(os.getenv("AKB_INBOX_DIR", str(DATA_DIR / "inbox")))
LIBRARY_DIR = resolve_path(os.getenv("AKB_LIBRARY_DIR", str(DATA_DIR / "library")))
# Программа обучения; для демо-режима указывает на программу с демо-книгами.
PROGRAM_PATH = resolve_path(os.getenv("AKB_PROGRAM_PATH", "learning/program.json"))

OLLAMA_URL = os.getenv("AKB_OLLAMA_URL", "http://localhost:11434")
CHAT_MODEL = os.getenv("AKB_CHAT_MODEL", "qwen2.5:3b")
EMBEDDING_MODEL = os.getenv("AKB_EMBEDDING_MODEL", "nomic-embed-text")

CHUNK_SIZE = int(os.getenv("AKB_CHUNK_SIZE", "1200"))
CHUNK_OVERLAP = int(os.getenv("AKB_CHUNK_OVERLAP", "180"))

for path in (DATA_DIR, INBOX_DIR, LIBRARY_DIR, CHROMA_DIR):
    path.mkdir(parents=True, exist_ok=True)