# Recorded Walkthrough Script (Deliverable #8)

Target length: **4–6 minutes**. Record using OBS Studio, Loom, or Windows Game Bar (`Win + G`).

---

### 1. Intro & Architecture (30s)
- Open the running app at `http://localhost:5173`.
- Briefly mention the problem (thousands of daily invoices/receipts/scanned PDFs/Excel/CSV, manual extraction, PDF↔PDF and PDF↔Excel reconciliation).
- Point to the sidebar showing API Connected, active OCR engine (`rapidocr-onnxruntime`), and extraction mode (`heuristic_local` or configured LLM API).

### 2. Multi-Format Batch Upload & Live Progress (60s)
- Go to **Upload**.
- Drag and drop a mixed batch from `evaluation/dataset/`:
  - `inv_001_cloud_digital.pdf` (digital PDF)
  - `inv_002_multipage.pdf` (multi-page PDF)
  - `inv_006_scanned_ocr.pdf` (scanned image-only PDF → OCR)
  - `inv_008_poor_quality.jpg` (noisy/skewed scan → OpenCV preprocessing + OCR)
  - `inv_009_multiframe.tiff` (multi-frame TIFF)
  - `ledger_q1_multisheet.xlsx` (multi-sheet Excel workbook)
  - `expenses_march.csv` (CSV)
  - `corrupted_broken.pdf` (corrupted file failure test)
- Click **Start Processing** and show the live per-file progress bar advancing through `parsing → ocr → ai_extraction → validating → indexing → completed / needs_review / failed`.

### 3. Dashboard KPIs & Status Breakdown (30s)
- Switch to **Dashboard**.
- Highlight Total Documents, Success/Failure Rate, Needs Review count, Avg Processing Time, OCR document count, and Status Breakdown bars.

### 4. Inspect Extracted Data, Validation Errors & Manual Correction (90s)
- Open **Documents** and click `inv_004_math_mismatch.pdf`:
  - Show split-pane preview (left: original PDF, right: structured fields + confidence pills + line items).
  - Open **Validation** tab showing `TOTAL_MISMATCH` (`1000 + 100 = 1100` vs `1250`).
  - Correct `Total Amount` from `1250` → `1100` and click **Save Corrections & Re-validate**.
  - Show that the status flips to **Completed**, validation error clears, and **History** logs the manual correction with reviewer notes!
- Also open `inv_003_receipt_missing_customer.pdf` to show non-hallucination (`customer_name` left `null` and flagged `uncertain`).
- Open `ledger_q1_multisheet.xlsx` → **Extracted Pages / Sheets** tab to show multi-sheet structured tables (`Invoices` + `Line Items`).

### 5. Cross-Verification (PDF ↔ PDF & PDF ↔ Excel) (60s)
- Open **Cross-Verify**.
- Show:
  - `PDF ↔ PDF` pair matching `inv_001_cloud_digital.pdf` and `inv_001_duplicate_copy.pdf`.
  - `PDF ↔ Excel/CSV` discrepancy on `INV-2025-002` (`$2,160` in PDF vs `$2,110` in Excel, delta `+$50.00`).
  - Matched pairs and missing-in-ledger flags.

### 6. Keyword, Semantic & Hybrid Search (45s)
- Open **Search**.
- Demo 1 (Keyword): search `INV-2025-006` in **keyword** mode.
- Demo 2 (Semantic): search `aws server infrastructure` in **semantic** mode — show it retrieves the cloud hosting invoice via vector cosine similarity even without exact words!
- Demo 3 (Hybrid + Filters): apply currency/status/needs-review filters.

### 7. Failed Job Reprocessing & Evaluation Report (45s)
- Show `corrupted_broken.pdf` cleanly isolated as `failed` with clear error message; click **Reprocess**.
- Open **Evaluation** tab and walk through real measured accuracy, per-field breakdown, corrupted catch rate (`100%`), validation rule recall (`100%`), and the 100-page PDF throughput benchmark.
- Briefly show `http://127.0.0.1:8000/docs` (Swagger API docs) and `pytest` output in terminal.
