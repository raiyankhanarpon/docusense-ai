# Architecture & Database Schema — DocuSense AI

## 1. High-Level System Architecture

```mermaid
flowchart LR
    U["User / Reviewer (Browser)"] --> FE["React + TypeScript SPA (Vite)"]
    FE -- "REST /api/*" --> API["FastAPI Backend"]

    subgraph Ingestion ["Ingestion & Security"]
        SEC["Extension, Size, Magic-Byte & Path Check"]
        FS["Safe File Storage (UUID + SHA-256)"]
    end

    API --> SEC --> FS
    API --> DB[("SQLite (WAL) / PostgreSQL + pgvector")]
    API --> Q["Background Job Queue (SQLite Jobs / Redis upgrade)"]

    subgraph Workers ["Async Processing Pipeline"]
        PDF["PDF Processor (PyMuPDF streaming)"]
        OCR["Image Preprocessing + RapidOCR (ONNX)"]
        XLS["Spreadsheet Parser (openpyxl / xlrd / pandas)"]
        EXT["AI Extractor (Gemini/OpenAI/Anthropic + Local Fallback)"]
        VAL["Validation Engine (Math, Dates, Duplicates)"]
        XV["Cross-Verification (PDF↔PDF & PDF↔Excel)"]
        IDX["Hybrid Indexer (FTS5 + Vector Embeddings)"]
    end

    Q --> PDF
    Q --> OCR
    Q --> XLS
    PDF -- "scanned / low-text pages" --> OCR
    PDF --> EXT
    OCR --> EXT
    XLS --> EXT
    EXT --> VAL --> IDX --> XV --> DB
```

---

## 2. Asynchronous Document Processing Flow

```mermaid
sequenceDiagram
    participant C as Client / React UI
    participant A as FastAPI API
    participant Q as BackgroundJobQueue
    participant W as Worker Thread
    participant P as Pipeline (PDF/OCR/XLSX)
    participant D as Database & Indexes

    C->>A: POST /api/documents/upload (multiple files)
    A->>A: Validate type, size, magic bytes, SHA-256
    A->>D: Insert Document (queued) + BackgroundJob
    A->>Q: Enqueue job_id
    A-->>C: 202 Accepted [{document_id, job_id, status}]

    W->>D: Mark job=running, doc=processing (10%)
    W->>P: Parse digital PDF / OCR image / parse sheets
    P-->>W: Pages, raw text, OCR confidence
    W->>D: Persist DocumentPages (55%)

    W->>P: AI Extraction (LLM API or local fallback)
    P-->>W: Structured JSON + confidences + uncertain_fields
    W->>D: Persist ExtractedInvoices & LineItems (65%)

    W->>D: Run Validation Rules & Flag needs_review (80%)
    W->>D: Update FTS5 Keyword Index & Chunk Vectors (92%)
    W->>D: Run Cross-Verification (PDF↔PDF, PDF↔Excel)
    W->>D: Mark completed / needs_review (100%) + History

    loop Poll every 1s until terminal
        C->>A: GET /api/documents/{id}/status
        A-->>C: {status, stage, progress}
    end
```

---

## 3. Database Schema (Entity-Relationship Diagram)

```mermaid
erDiagram
    DOCUMENTS ||--o{ DOCUMENT_PAGES : contains
    DOCUMENTS ||--o{ EXTRACTED_INVOICES : yields
    DOCUMENTS ||--o{ VALIDATION_ISSUES : has
    DOCUMENTS ||--o{ PROCESSING_HISTORY : logs
    DOCUMENTS ||--o{ DOCUMENT_EMBEDDINGS : indexed_by
    DOCUMENTS ||--o{ BACKGROUND_JOBS : queued_via
    EXTRACTED_INVOICES ||--o{ LINE_ITEMS : includes
    EXTRACTED_INVOICES ||--o{ VALIDATION_ISSUES : triggers
    DOCUMENTS ||--o{ CROSS_VERIFICATION_RESULTS : source_of
    DOCUMENTS ||--o{ CROSS_VERIFICATION_RESULTS : target_of

    DOCUMENTS {
        string id PK
        string filename
        string stored_path
        string sha256_hash
        string file_type
        string mime_type
        int file_size
        int page_count
        int sheet_count
        string status
        string stage
        int progress
        text error_message
        bool ocr_used
        float ocr_confidence
        string extraction_method
        bool needs_review
        int processing_time_ms
        datetime created_at
    }

    DOCUMENT_PAGES {
        string id PK
        string document_id FK
        int page_number
        string label
        text raw_text
        text structured_json
        string extraction_source
        float confidence
        int char_count
    }

    EXTRACTED_INVOICES {
        string id PK
        string document_id FK
        int page_number
        string invoice_number
        string invoice_date
        string supplier_name
        string customer_name
        float subtotal
        float tax
        float total
        string currency
        text field_confidences_json
        text uncertain_fields_json
        bool is_manually_corrected
        string corrected_by
        bool needs_review
    }

    LINE_ITEMS {
        string id PK
        string invoice_id FK
        int line_number
        text description
        float quantity
        float unit_price
        float amount
    }

    VALIDATION_ISSUES {
        string id PK
        string document_id FK
        string invoice_id FK
        string rule_code
        string severity
        string field_name
        text message
        text details_json
        bool resolved
    }

    CROSS_VERIFICATION_RESULTS {
        string id PK
        string source_document_id FK
        string target_document_id FK
        string source_invoice_id FK
        string target_invoice_id FK
        string match_type
        string match_key
        string status
        text discrepancies_json
        float score
    }

    PROCESSING_HISTORY {
        string id PK
        string document_id FK
        string job_id
        int attempt
        string stage
        string status
        text message
        int duration_ms
    }

    DOCUMENT_EMBEDDINGS {
        string id PK
        string document_id FK
        int chunk_index
        text chunk_text
        text embedding_json
        string model_name
    }

    BACKGROUND_JOBS {
        string id PK
        string document_id FK
        string job_type
        string status
        int attempts
        int max_attempts
        text error_message
    }
```

In addition, SQLite creates the virtual FTS5 table `documents_fts` (with Porter stemming & Unicode tokenization) indexing `filename`, `invoice_numbers`, `suppliers`, `customers`, and full extracted `content` for fast BM25 keyword search.

---

## 4. Scaling Strategy (1,000+ PDF Pages / Day & Multi-Node Production)

1. **Memory-Bounded Streaming**: Both `PyMuPDF` (`load_page` loop) and `openpyxl` (`read_only=True` generator) process pages/rows incrementally rather than loading full files into RAM.
2. **Selective OCR**: Only pages with `< 30` digital characters trigger rasterization and ONNX OCR, avoiding 50–100× unnecessary compute on digital PDFs.
3. **Horizontal Worker Scaling**: Replace `BackgroundJobQueue` with Redis + Celery/BullMQ and run autoscaled worker pods separated into CPU-light (`parse-digital`, `spreadsheet`) and OCR/GPU queues.
4. **Vector Database Upgrade**: Switch `DATABASE_URL` to PostgreSQL with `pgvector` (HNSW index) as configured in `docker-compose.yml` for sub-10ms ANN search over millions of document chunks.
5. **Object Storage**: Store uploaded originals in S3 / GCS / MinIO using content-addressed SHA-256 keys with server-side encryption (SSE-KMS) and signed short-lived preview URLs.
6. **Observability**: Add OpenTelemetry tracing, Prometheus metrics (`doc_processing_seconds`, `ocr_confidence_hist`, `validation_error_total`), and dead-letter queue alerts for repeated job failures.
