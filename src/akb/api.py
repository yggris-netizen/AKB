from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

from .api_v1 import LOCAL_ORIGINS
from .api_v1 import router as api_v1_router
from .config import BASE_DIR
from .search import answer_question, search

app = FastAPI(title="AI Knowledge Base")
app.add_middleware(CORSMiddleware, allow_origins=LOCAL_ORIGINS,
                   allow_methods=["GET", "POST", "PUT"],
                   allow_headers=["X-AKB-Token", "Content-Type"])
app.include_router(api_v1_router)


class AskRequest(BaseModel):
    question: str
    top_k: int = 6


class SearchRequest(BaseModel):
    query: str
    top_k: int = 10


@app.post("/ask")
def ask(request: AskRequest):
    return {"answer": answer_question(request.question, request.top_k)}


@app.post("/search")
def search_endpoint(request: SearchRequest):
    return {"results": search(request.query, request.top_k)}


def mount_web(application: FastAPI, dist: Path | None = None) -> bool:
    """Отдаёт собранный интерфейс (web/dist) с корня сайта, если сборка есть.

    Монтируется последним, поэтому /api/v1, /ask, /search и /docs не перекрываются.
    Маршруты интерфейса живут в хэше (#/reader/...), так что запасной индекс не нужен.
    """
    from fastapi.staticfiles import StaticFiles

    dist = dist or BASE_DIR / "web" / "dist"
    if not (dist / "index.html").is_file():
        return False
    application.mount("/", StaticFiles(directory=dist, html=True), name="web")
    return True


mount_web(app)
