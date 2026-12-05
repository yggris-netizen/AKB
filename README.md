# AKB: AI Knowledge Base

[![CI](https://github.com/yggris-netizen/AKB/actions/workflows/ci.yml/badge.svg)](https://github.com/yggris-netizen/AKB/actions/workflows/ci.yml)

A local-first study library. Put your PDFs in, then read, search, ask questions
and follow a learning programme with progress tracking. Everything runs on your
machine; cloud LLMs are optional and used only by the tutor.

*Русская версия: [README.ru.md](README.ru.md)*

| Library | Reader |
|---|---|
| ![Library](docs/screenshots/library.png) | ![Reader](docs/screenshots/reader.png) |
| **Search** | **Lesson** |
| ![Search](docs/screenshots/search.png) | ![Lesson](docs/screenshots/lesson.png) |

The interface is currently in Russian only. The code, API and docs of the
code are in English.

## Try it in one command

The repository ships no books. A demo mode builds four short sample books and a
three-lesson programme, then starts the web app on them. Nothing touches your
real data.

```bash
git clone https://github.com/yggris-netizen/AKB.git && cd AKB
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -e ".[dev,tools,ocr]"
cd web && npm ci && npm run build && cd ..
python scripts/run_demo.py          # Windows: demo.cmd
```

It opens `http://127.0.0.1:8001`. Without Ollama running, search falls back to
full-text only, which is enough for the demo.

## What it does

- **Ingest** PDFs: text extraction with PyMuPDF, OCR fallback for scans
  (RapidOCR), quality checks, chunking, deduplication by content hash.
- **Hybrid search**: SQLite FTS5 and vector search (ChromaDB + Ollama
  embeddings) merged with reciprocal rank fusion. If vectors are unavailable it
  degrades to FTS-only instead of failing.
- **Reader** with page navigation and KaTeX formulas.
- **Tutor**: answers grounded in retrieved pages, with a provider cascade
  Gemini, then an OpenAI-compatible service (Groq), then local Ollama.
- **Learning loop**: a programme of lessons linked to book pages, reading
  progress, self-check questions with grades, practice and time tracking, a
  progress report. Progress is a single JSON file.
- **Web UI in Russian or English**, with voice answers recognized locally
  (faster-whisper, install the `voice` extra).
- **Spaced review** from the command line.

## Architecture

```mermaid
flowchart LR
    PDF[PDF files] --> I[ingest: extract, OCR, chunk]
    I --> DB[(SQLite + FTS5)]
    I --> V[(ChromaDB)]
    DB --> S[hybrid search, RRF]
    V --> S
    S --> T[tutor cascade: Gemini, Groq, Ollama]
    S --> API[FastAPI /api/v1]
    T --> API
    L[(progress.json)] <--> API
    API --> W[React + Vite web UI]
```

Design decisions worth knowing:

- **The main database is opened read-only** by the API (`db.connect_readonly`).
  Only ingestion writes to it, so the web layer cannot corrupt the library.
- **Progress lives in a plain JSON file**, written atomically (temp file, `.bak`,
  `os.replace`) under a lock. A broken file is never overwritten.
- **Graceful degradation everywhere**: no Ollama means FTS-only search; no
  Gemini key means the next tutor provider is tried.
- **Configuration is environment-only** (`AKB_*`), see `.env.example`.

## Use it with your own books

```bash
cp .env.example .env            # Windows: copy .env.example .env
python -m akb status
python -m akb ingest            # processes PDFs placed in data/inbox
python -m akb ask "What is overfitting?"
python -m akb review
python -m akb backup
```

Optional: install Ollama and pull the models named in `.env`
(`nomic-embed-text` for embeddings, a chat model for local answers). Put tutor
API keys in `.env`, never in the repository. Your learning programme is a JSON
file, `AKB_PROGRAM_PATH` (default `learning/program.json`); `demo/program.json`
shows the format.

Start the API and the web UI built in `web/dist` the same way `run_demo.py`
does, or run `npm run dev` in `web/` for development.

## Development

```bash
pip install -e ".[dev,tools,ocr]"
python -m pytest -q             # 190 tests
cd web && npm run build         # type check and bundle
```

CI runs both on every push (Python 3.11 and 3.12, Node 22).

Stack: Python 3.11+, FastAPI, SQLite/FTS5, ChromaDB, Ollama, PyMuPDF; React 19,
Vite 7, TypeScript, Tailwind 4, Radix, KaTeX.

## Status

Working: ingestion, search, reader, tutor, lessons and progress, voice answers,
Russian and English interface, demo mode.
Draft: the knowledge graph.

## Copyright note

Do not commit books or scans. `data/`, `.env` and `demo_data/` are git-ignored.
The demo books were written for this project.

## License

[MIT](LICENSE)
