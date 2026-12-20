# AKB: AI Knowledge Base

[![CI](https://github.com/yggris-netizen/AKB/actions/workflows/ci.yml/badge.svg)](https://github.com/yggris-netizen/AKB/actions/workflows/ci.yml)
[![Python](https://img.shields.io/badge/Python-3.11%20%7C%203.12-3776AB?logo=python&logoColor=white)](pyproject.toml)
[![React](https://img.shields.io/badge/React-19-61DAFB?logo=react&logoColor=111111)](web/package.json)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)

A local-first study library. Drop in your PDFs, then read, search, ask
questions and follow a learning programme with progress tracking. Everything
runs on your machine; cloud LLMs are optional and used only by the tutor.

**Use cases:** PDF OCR, local knowledge base, hybrid full-text and vector
search, RAG answers, page-aware reading, learning progress and AI tutoring.
Built with FastAPI, SQLite FTS5, ChromaDB, Ollama, PyMuPDF, React and TypeScript.

*Русская версия: [README.ru.md](README.ru.md)*

| Library | Search |
|---|---|
| ![Library](docs/screenshots/library.png) | ![Search](docs/screenshots/search.png) |
| **Reader** | **Study program** |
| ![Reader](docs/screenshots/reader.png) | ![Study program](docs/screenshots/program.png) |
| **Add books** | **Bookmarks** |
| ![Add books](docs/screenshots/add-books.png) | ![Bookmarks](docs/screenshots/bookmarks.png) |

*Screenshots show the author's personal library. The repository itself contains
no books; use demo mode to try the app.*

![Architecture](docs/architecture.svg)

## Try it in one command

The repository ships no books. Demo mode builds four short sample books and a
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
full-text only, which is enough for the demo. The interface switches between
English and Russian in the settings.

## What it does

- **Prepare PDFs** with `pdfflow`, a separate package of nine resumable stages:
  intake, deduplication by content hash, quality scoring, text-or-OCR decision,
  OCR, metadata, table of contents, selection, packaging. The source file is
  never modified and every stage can be re-run.
- **OCR for scans**, including Russian: an Eastern Slavic PP-OCRv5 model is fetched
  with one command (`python scripts/fetch_ocr_models.py`) and picked up
  automatically; the quality gate keeps misread text out of the index.
- **Add books** from one screen: upload or pick a PDF, review the result, load
  it into the library. Loading shows real progress (stages, percent, elapsed
  and remaining time, a log) and takes a verified backup first.
- **Hybrid search**: SQLite FTS5 and vector search (ChromaDB + Ollama
  embeddings) merged with reciprocal rank fusion. If vectors are unavailable it
  degrades to full-text instead of failing.
- **Reader** with page navigation and KaTeX formulas.
- **Tutor**: answers grounded in the retrieved pages, with a provider cascade:
  Gemini, then an OpenAI-compatible service (Groq), then local Ollama.
- **Learning loop**: programmes of lessons linked to book pages, reading
  progress, self-check questions with grades, practice and time tracking.
- **Voice answers** recognized locally (faster-whisper, `voice` extra).
- **Safe maintenance**: removal tools move data to a quarantine folder with a
  rollback journal instead of deleting it.

## Engineering decisions

- **The API opens the main database read-only.** Only ingestion writes to it,
  so the web layer cannot corrupt the library.
- **Every destructive step is dry-run first.** Scripts print a plan and change
  nothing until `--apply`; removal goes to quarantine with a journal that can be
  restored with `--restore`.
- **Back up, then write.** Loading a book copies the SQLite file and the vector
  store, runs an integrity check, and only then ingests.
- **Idempotent by content.** Books are identified by SHA-256, so the same file
  is never ingested twice; pipeline stages are resumable.
- **A quality gate that knows its limits.** Text is scored for garbage
  characters and for words that mix Latin and Cyrillic letters, the signature of
  OCR that guessed the wrong alphabet; such output is marked `low_quality`
  instead of being indexed as clean.
- **Progress lives in a plain JSON file**, written atomically (temp file,
  `.bak`, `os.replace`) under a lock. A broken file is never overwritten.
- **Graceful degradation**: no Ollama means full-text search; no Gemini key
  means the next tutor provider is tried.
- **Configuration is environment-only** (`AKB_*`), see `.env.example`.

More detail: [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Use it with your own books

```bash
cp .env.example .env            # Windows: copy .env.example .env
python -m akb status
python -m akb ingest            # processes PDFs placed in data/inbox
python -m akb ask "What is overfitting?"
python -m akb review
python -m akb backup
```

Or use the **Add books** page in the web UI. Optional: install Ollama and pull
the models named in `.env` (`nomic-embed-text` for embeddings, a chat model for
local answers). Put tutor API keys in `.env`, never in the repository. A learning
programme is a JSON file, `AKB_PROGRAM_PATH` (default `learning/program.json`);
`demo/program.json` shows the format.

## Development

```bash
pip install -e ".[dev,tools,ocr]"
python -m pytest -q
cd web && npm run build         # type check and bundle
```

CI runs both on every push (Python 3.11 and 3.12, Node 22).

Stack: Python 3.11+, FastAPI, SQLite/FTS5, ChromaDB, Ollama, PyMuPDF; React 19,
Vite 7, TypeScript, Tailwind 4, Radix, KaTeX.

## Status and known limits

Working: pdfflow, ingestion, search, reader, tutor, lessons and progress, voice
answers, OCR for scans, English and Russian interface, demo mode.

Known limits:

- OCR of scanned books is slower than text extraction (about 12 s per page with
  the Cyrillic model). The model is downloaded once; check its licence on the
  source page.
- The knowledge graph is a draft.

## Copyright note

Do not commit books or scans. `data/`, `.env` and `demo_data/` are git-ignored.
The demo books were written for this project. Book covers and pages visible in
the screenshots belong to their respective publishers and are shown only to
illustrate the interface.

## License

[MIT](LICENSE)
