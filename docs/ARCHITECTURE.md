# Architecture

AKB turns a folder of PDFs into a searchable library and a study environment.
It is a modular monolith: a Python core, a REST API, a React UI, and one
separate package (`pdfflow`) that prepares PDFs before they enter the library.

![Architecture](architecture.svg)

## Components

| Part | Where | Role |
|---|---|---|
| `pdfflow` | `src/pdfflow/` | Prepares a PDF in resumable stages. Has no imports from `akb`. |
| Ingestion | `src/akb/ingest.py`, `extract.py` | Text extraction, OCR fallback, quality check, chunking, writing to SQLite and the vector store. |
| Book loading | `src/akb/load_book.py`, `load_progress.py` | Loads a prepared book into the library with a backup first and live progress. |
| Storage | SQLite (+FTS5), ChromaDB | Books, chunks and full-text index; vectors. |
| Search | `src/akb/` | Full-text and vector retrieval merged with reciprocal rank fusion. |
| API | `src/akb/api_v1.py` and friends | FastAPI under `/api/v1`; opens the main database read-only. |
| Tutor | `src/akb/tutor/` | Answers grounded in retrieved pages; Gemini, then Groq, then local Ollama. |
| Learning | `src/akb/learning.py`, `programs.py` | Lessons linked to book pages, progress, self-checks. State in one JSON file. |
| Quarantine | `src/akb/quarantine.py`, `scripts/remove_books.py` | Moves data out of the way with a log and a rollback journal. |
| Web UI | `web/` | React 19, Vite, Tailwind 4; English and Russian. |

## pdfflow

A job is a folder (`manifest.json`, `log.txt`, `source/`, `artifacts/<stage>.json`).
The source PDF is never changed and every stage is idempotent, so a job can be
stopped and resumed.

`intake` → `dedup` → `quality` → `method` → `ocr` → `metadata` → `structure` →
`selection` → `package`

- **dedup**: an identical SHA-256 is rejected; similar titles and page counts
  become candidates.
- **quality**: classifies the file (text, mixed, scan, unreadable), scores it
  0-100 and gives a verdict.
- **method**: text goes in as is; scans go to OCR; mixed files need a decision.
- **metadata** and **structure**: rule-based extraction of title, authors, year,
  language, ISBN and the table of contents, each with a source and a confidence;
  human decisions are stored in override files and win over automatic values.
- **package**: writes `ready/package.json` with the result, blockers and
  warnings. A job is only `ready` when nothing blocks it.

## Loading a book

`load_book` runs one load at a time: a dry-run plan, a backup of SQLite and the
vector store with an integrity check, then the normal ingest. Progress is
written to a job file and shown in the UI as stages, percent, elapsed and
remaining time, and a log.

## Search

Full-text (SQLite FTS5) and vector search (ChromaDB with Ollama embeddings) are
merged with reciprocal rank fusion. If the vector side is unavailable the
search falls back to full-text. Answers are built from the retrieved pages and
the program, not the model, attaches the page references.

## Quality gate

Extraction reports the share of garbage characters and the share of words that
mix Latin and Cyrillic letters. The second signal catches OCR that recognised
Cyrillic text as Latin look-alikes: such text is marked `low_quality` rather
than indexed as clean. RapidOCR's default models do not read Cyrillic reliably;
`scripts/fetch_ocr_models.py` downloads an Eastern Slavic recognition model and
detector into `data/models/ocr`, which the extractor then uses (override with
`AKB_OCR_MODELS_DIR` or the `AKB_OCR_*` file variables). On three scanned
Russian pages the share of mixed-alphabet words dropped from about 7% to under 1%.

## Safety rules the code follows

1. The API never writes to the main database.
2. Scripts that change data are dry-run by default and need `--apply`.
3. Removal moves files to quarantine with an action log and a rollback journal;
   `remove_books.py --restore` reverses it.
4. A backup is taken and verified before any load.
5. Progress and settings files are written atomically and a damaged file is
   never overwritten.

## Configuration

Environment variables only (`AKB_*`); see `.env.example`. Secrets stay in
`.env`, which is git-ignored.

## Tests

`python -m pytest -q` runs 555 tests (a few skipped); `npm run build` type-checks
and bundles the UI. CI runs both.
