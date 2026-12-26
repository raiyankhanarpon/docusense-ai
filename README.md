# DocuSense AI — AI-Powered Document Intelligence System

An end-to-end financial document intelligence platform that ingests multi-format business documents (**PDF, JPG, PNG, TIFF, XLSX, XLS, CSV**), performs layout-aware digital extraction and image-preprocessed OCR, extracts structured invoice/receipt JSON without hallucinating missing values, validates financial math and duplicates, performs **PDF ↔ PDF** and **PDF ↔ Excel/CSV** cross-verification, and exposes everything through a **FastAPI REST API** with hybrid keyword + semantic search and a **React + TypeScript** web interface.

## Live Demo

- **Frontend (Vercel):** https://docusense-ai-pelf.vercel.app
- **Backend API Docs (Render):** https://docusense-ai-api-cyk6.onrender.com/docs
- **Architecture & Database Schema:** [docs/architecture.md](docs/architecture.md)
- **Evaluation Report:** [evaluation/EVALUATION_REPORT.md](evaluation/EVALUATION_REPORT.md)

> *Note: The backend runs on Render's free tier, so the first request after idle may take ~30–60 seconds to wake up.*

---

## Key Features

- **Multi-Format Ingestion (Task 1)**
  - **Digital PDFs**: streaming page-by-page extraction via `PyMuPDF` with word-box horizontal row reconstruction (handles 1000-page workloads without loading the full file into memory).
  - **Scanned PDFs & Images (`JPG`, `PNG`, multi-frame `TIFF`)**: automatic scanned-page detection routes low-text pages to OCR. Preprocessing pipeline applies EXIF rotation, upscaling, grayscale conversion, denoising, CLAHE contrast enhancement, deskew estimation, and unsharp masking via OpenCV/Pillow before running `rapidocr-onnxruntime` (pure pip — no system Tesseract binary required).
  - **Spreadsheets (`XLSX`, `XLS`, `CSV`)**: streaming `openpyxl` (`read_only=True`) and `pandas`/`xlrd`, auto header-row detection, encoding fallback, delimiter sniffing, and **multi-sheet** linking (e.g., `Invoices` + `Line Items` sheets).
  - **Resilience**: catches corrupted, truncated, encrypted, empty, and unsupported files cleanly with audit logs.

- **AI Information Extraction (Task 2)**
  - Extracts `invoice_number`, `invoice_date`, `supplier_name`, `customer_name`, `subtotal`, `tax`, `total`, `currency`, and `line_items` (`description`, `quantity`, `unit_price`, `amount`), plus per-field confidence scores and `uncertain_fields`.
  - **Zero hallucination design**: missing or ambiguous fields are explicitly returned as `null` and flagged as uncertain.
  - Supports **Gemini (`GEMINI_API_KEY`)**, **OpenAI (`OPENAI_API_KEY`)**, and **Anthropic (`ANTHROPIC_API_KEY`)** using strict JSON-schema prompts ([docs/ai_prompts.md](docs/ai_prompts.md)). When no API key is configured (or if an API call fails), seamlessly falls back to a deterministic layout-aware local extractor so the app runs offline immediately.

- **Data Validation & Cross-Verification (Task 3)**
  - Single-document rules: `MISSING_REQUIRED_FIELD`, `MISSING_RECOMMENDED_FIELD`, `INVALID_DATE`, `SUSPICIOUS_DATE`, `INVALID_NUMERIC_VALUE`, `TAX_ANOMALY`, `TOTAL_MISMATCH` (`subtotal + tax != total`), `LINE_ITEM_MATH_ERROR` (`qty × unit_price != amount`), `LINE_ITEMS_SUBTOTAL_MISMATCH`, `DUPLICATE_FILE_HASH`, `DUPLICATE_INVOICE`, `LOW_OCR_CONFIDENCE`, and `UNCERTAIN_EXTRACTION`.
  - **Cross-Verification Engine**: reconciles **PDF ↔ PDF** duplicates/revisions and **PDF ↔ Excel/CSV** ledger entries, reporting exact field-level deltas (`matched`, `discrepancy`, `missing_in_target`).

- **Backend API & Durable Background Queue (Task 4)**
  - Async FastAPI REST API (`POST /api/documents/upload` returns `202 Accepted` with job IDs).
  - Persistent SQLite-backed thread-pool worker queue with stale-job recovery on startup, processing stage/progress tracking, audit history, and single/bulk failed-job reprocessing.
  - Clean `BackgroundJobQueue` abstraction so upgrading to Redis/BullMQ or Celery requires only swapping the queue adapter.

- **Database & Hybrid Search (Task 5)**
  - Normalized relational schema storing metadata, per-page text & sheet tables, structured invoices, line items, validation issues, cross-verification pairs, processing history, jobs, and chunk embeddings.
  - **Keyword Search**: SQLite **FTS5** with BM25 ranking + structured filters (`file_type`, `status`, `supplier`, `currency`, date range, total range, `needs_review`).
  - **Semantic Search**: Cosine similarity over normalized vector embeddings (supports OpenAI/Gemini embeddings when configured, or zero-dependency local semantic TF-IDF + domain-concept + char n-gram hashing vectors).
  - **Hybrid Search**: Reciprocal Rank Fusion (RRF) combining FTS5 + semantic vector rank.

- **Modern React Web Interface (Task 6)**
  - Views: **Dashboard**, **Upload & Live Monitor**, **Documents**, **Split-Pane Document Inspector & Manual Correction**, **Keyword/Semantic/Hybrid Search**, **Cross-Verification Matrix**, and **Evaluation Report**.
  - Manual corrections automatically re-run validation, re-index FTS5 & semantic vectors, refresh cross-verification, and log an audit entry.

- **Automated Tests & Real Evaluation (Task 7)**
  - 9 pytest suites covering security, PDF, OCR, spreadsheets, non-hallucination, validation, API endpoints, manual correction, cross-verification, search, and failure scenarios.
  - Labeled synthetic dataset (`15` documents + `100`-page throughput PDF) with measured metrics in [evaluation/EVALUATION_REPORT.md](evaluation/EVALUATION_REPORT.md).

---

## Project Structure

```text
├── backend/
│   ├── app/
│   │   ├── config.py                  # Pydantic settings (.env driven)
│   │   ├── database.py                # SQLAlchemy + SQLite WAL + FTS5 setup
│   │   ├── models.py                  # Full relational ORM schema
│   │   ├── schemas.py                 # API request/response models
│   │   ├── serializers.py             # ORM → Pydantic mappers
│   │   ├── main.py                    # FastAPI app & REST endpoints
│   │   ├── worker.py                  # Durable background queue & pipeline
│   │   ├── seed.py                    # Loads evaluation dataset into app DB
│   │   ├── pipeline/
│   │   │   ├── security.py            # Validation, magic bytes, path safety
│   │   │   ├── pdf_processor.py       # Streaming PyMuPDF + auto-OCR routing
│   │   │   ├── ocr_processor.py       # OpenCV preprocessing + RapidOCR
│   │   │   └── spreadsheet_processor.py # Multi-sheet XLSX, XLS, CSV parser
│   │   ├── extraction/
│   │   │   ├── prompts.py             # Versioned LLM JSON prompts
│   │   │   └── extractor.py           # LLM API + deterministic fallback
│   │   ├── validation/
│   │   │   ├── validator.py           # Financial math & duplicate rules
│   │   │   └── cross_verify.py        # PDF↔PDF & PDF↔Excel reconciliation
│   │   └── search/
│   │       └── search_engine.py       # FTS5 keyword + vector cosine + RRF
│   ├── tests/
│   │   └── test_pipeline_and_api.py   # Automated pytest test suite
│   ├── Dockerfile
│   └── requirements.txt
├── frontend/
│   ├── src/
│   │   ├── api.ts                     # Typed REST client
│   │   ├── types.ts                   # Shared TypeScript interfaces
│   │   ├── App.tsx                    # App shell & navigation
│   │   └── components/                # Dashboard, Upload, Docs, Detail, Search, CrossVerify, Eval
│   ├── Dockerfile
│   ├── nginx.conf
│   └── package.json
├── evaluation/
│   ├── generate_dataset.py            # Synthetic labeled dataset generator
│   ├── run_evaluation.py              # Benchmark runner
│   ├── ground_truth.json              # Labeled expected outputs
│   ├── report.json                    # Machine-readable metrics (served in UI)
│   └── EVALUATION_REPORT.md           # Measured metrics report
├── docs/
│   ├── architecture.md                # Mermaid architecture & ER diagrams
│   ├── ai_prompts.md                  # Prompts & AI-assisted disclosure
│   └── walkthrough_script.md          # Recording checklist (Deliverable #8)
├── docker-compose.yml                 # Production reference (Postgres+pgvector+Redis)
└── .env.example
```

---

## Quick Start (Local — Zero External Services Required)

### Prerequisites
- **Python 3.9+**
- **Node.js 18+** (tested on Node 24)

### 1. Backend Setup

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --only-binary=:all: -r requirements.txt
```

*(Optional)* Copy `.env.example` to `.env` and add `GEMINI_API_KEY`, `OPENAI_API_KEY`, or `ANTHROPIC_API_KEY` to enable LLM-powered extraction and API embeddings.

Start the API server:

```powershell
uvicorn app.main:app --reload --port 8000
```

API docs available at `http://127.0.0.1:8000/docs`.

### 2. Optional: Seed Sample Dataset for Demo

```powershell
python ..\evaluation\generate_dataset.py
python -m app.seed
```

### 3. Frontend Setup

```powershell
cd ..\frontend
npm install
npm run dev
```

Open `http://localhost:5173`. Vite proxies `/api/*` directly to `http://127.0.0.1:8000`.

### 4. Production Docker Stack (PostgreSQL + pgvector + Redis)

```bash
docker compose up --build
```

---

## Running Tests & Evaluation

```powershell
# Automated tests (9/9 passing)
.\backend\.venv\Scripts\python.exe -m pytest backend\tests -v

# Regenerate labeled dataset & run benchmark evaluation
.\backend\.venv\Scripts\python.exe evaluation\generate_dataset.py
.\backend\.venv\Scripts\python.exe evaluation\run_evaluation.py
```

---

## Core API Endpoints

| Method | Endpoint | Purpose |
| --- | --- | --- |
| `GET` | `/api/health` | Liveness + active OCR / LLM / DB / queue diagnostics |
| `GET` | `/api/stats` | Dashboard KPIs & processing breakdown |
| `POST` | `/api/documents/upload` | Multi-file upload (`202 Accepted` + job IDs) |
| `GET` | `/api/documents` | List documents with filters |
| `GET` | `/api/documents/{id}` | Full detail (pages, extraction, issues, cross-verify, history) |
| `GET` | `/api/documents/{id}/status` | Lightweight job progress polling |
| `GET` | `/api/documents/{id}/file` | Safe inline preview / download |
| `PATCH` | `/api/documents/{id}/extraction` | Manual correction + auto re-validate & re-index |
| `POST` | `/api/documents/{id}/reprocess` | Re-queue failed or stale document |
| `POST` | `/api/documents/reprocess-failed` | Bulk re-queue all failed documents |
| `DELETE` | `/api/documents/{id}` | Delete document, file, and search index |
| `POST` | `/api/search` | Keyword (FTS5), Semantic (vector), or Hybrid (RRF) search |
| `POST` | `/api/cross-verify/run` | Reconcile all PDF↔PDF & PDF↔Excel/CSV pairs |
| `GET` | `/api/cross-verify` | List cross-verification results |
| `GET` | `/api/evaluation/latest` | Serve measured evaluation report JSON |

---

## Design Decisions & Trade-offs

| Decision | Choice Made | Why & Upgrade Path |
| --- | --- | --- |
| **Backend Language** | Python FastAPI (single cohesive service) | Keeps PDF parsing, OpenCV preprocessing, ONNX OCR, pandas/openpyxl, LLM calls, embeddings, and evaluation in one high-throughput async service instead of fragile IPC between Node and Python. |
| **OCR Engine** | `rapidocr-onnxruntime` | Pure-pip install with fast ONNX inference on CPU (no external Tesseract system binary). Tesseract fallback noted in architecture. |
| **Database** | SQLite (WAL + FTS5) locally; PostgreSQL + pgvector in Docker | Zero-infra evaluation right out of the box with full ACID transactions and BM25 keyword search; SQLAlchemy ORM keeps Postgres migration trivial. |
| **Queue** | Durable SQLite `background_jobs` + `ThreadPoolExecutor` | Zero external Redis setup required while supporting async processing, retries, progress polling, and restart recovery. Swappable with Redis/BullMQ or Celery for multi-node scaling. |
| **Extraction** | Multi-provider LLM + deterministic fallback | Uses strict JSON prompts with Gemini/OpenAI/Anthropic when keys exist, and automatically falls back to layout-aware extraction for deterministic offline tests and zero-key evaluation. |
| **Semantic Search** | Local signed-hashing TF-IDF + domain concepts + char n-grams (optional OpenAI/Gemini embeddings) | Zero PyTorch download overhead, sub-millisecond vector generation, OCR-typo resilient, and captures domain concepts (e.g., `"aws server infrastructure"` matches `"Cloud Hosting Cluster"`). |

## Security Highlights

- Extension allowlist (`.pdf`, `.jpg`, `.jpeg`, `.png`, `.tif`, `.tiff`, `.xlsx`, `.xls`, `.csv`)
- Executable binary rejection (`MZ`, `ELF`, `Mach-O` magic bytes)
- Strict file-size cap (`MAX_UPLOAD_SIZE_MB`, default 50 MB)
- Filename sanitization & resolved-path containment preventing path traversal (`../`)
- Collision-free UUID-prefixed storage filenames & SHA-256 deduplication
- Security response headers (`X-Content-Type-Options: nosniff`, `X-Frame-Options: SAMEORIGIN`, `Referrer-Policy`)
- Formula-injection neutralization utility for spreadsheet exports
- Parameterized SQLAlchemy queries & sanitized FTS5 input (no SQL injection)
- Environment-based secret management (no hardcoded API keys)
