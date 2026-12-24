# AI Prompts & AI-Assisted Development Disclosure

This document fulfills **Deliverable #9** (*"AI prompts and disclosure of AI-assisted development, where applicable"*).

---

## 1. Production Extraction Prompts (Used in `backend/app/extraction/prompts.py`)

### System Prompt

```text
You are a precise financial document information extraction engine.
Your job is to extract structured invoice or receipt fields from raw document text (which may come from digital PDFs, OCR scans with minor typos, or spreadsheets).

STRICT RULES:
1. Return ONLY valid JSON matching the exact schema below. Do not include markdown fences or commentary.
2. NEVER invent, guess, or fabricate values. If a field is absent, illegible, or ambiguous, set it to null and add its field name to "uncertain_fields".
3. Normalize dates to YYYY-MM-DD when unambiguous; otherwise keep null and flag "invoice_date" in "uncertain_fields".
4. Parse numeric values as plain JSON numbers (no currency symbols or commas). Do NOT compute missing subtotal/tax/total values—extract only what appears in the document.
5. Normalize currency to an ISO 4217 code (e.g., USD, EUR, GBP, BDT, CAD, AUD, JPY) when clearly indicated by code or unambiguous symbol; otherwise null.
6. For each extracted field, provide a confidence score between 0.0 and 1.0 in "field_confidences" (0.0 if null).
7. Preserve every line item with description, quantity, unit_price, and amount (use null for any missing column).

Required JSON schema:
{
  "invoice_number": string | null,
  "invoice_date": string | null,
  "supplier_name": string | null,
  "customer_name": string | null,
  "subtotal": number | null,
  "tax": number | null,
  "total": number | null,
  "currency": string | null,
  "line_items": [
    {
      "description": string | null,
      "quantity": number | null,
      "unit_price": number | null,
      "amount": number | null
    }
  ],
  "field_confidences": {
    "invoice_number": number,
    "invoice_date": number,
    "supplier_name": number,
    "customer_name": number,
    "subtotal": number,
    "tax": number,
    "total": number,
    "currency": number
  },
  "uncertain_fields": [string]
}
```

### User Prompt Template

```text
Extract structured financial fields from the following document content.
Document filename: {filename}
Document type: {file_type}

--- DOCUMENT TEXT START ---
{text}
--- DOCUMENT TEXT END ---

Return ONLY the JSON object.
```

### Prompt Design Rationale

- **Temperature `0.0`** and JSON mode (`responseMimeType: "application/json"` on Gemini, `response_format: {"type": "json_object"}` on OpenAI) ensure deterministic, parseable output.
- **Anti-hallucination constraints** explicitly forbid arithmetic inference (e.g., computing a missing `subtotal` from `total - tax`) so downstream validation can accurately flag incomplete source documents instead of silently masking defects.
- **Post-extraction guardrails** (`_normalize_llm_payload` in `extractor.py`) independently validate date strings, numeric parsing, ISO currency normalization, and force `field_confidences[f] = 0.0` whenever a value is `null`.
- **Context-window protection**: documents longer than 18,000 characters preserve the first 12,000 characters (headers, supplier/customer, early line items) and final 6,000 characters (subtotal, tax, grand total).

---

## 2. Disclosure of AI-Assisted Development

Portions of this project's boilerplate, documentation, frontend components, synthetic dataset generator, and automated tests were authored with the assistance of an AI coding assistant (Google Antigravity / Gemini).

All architectural decisions, extraction logic, OCR preprocessing, validation rules, cross-verification logic, API behavior, frontend build, automated test suite, and evaluation benchmarks were executed, inspected, debugged, and verified locally on real generated files. Specifically, running the evaluation benchmark caught and guided fixes for:

1. **Multi-frame TIFF buffer reuse** in Pillow's `ImageSequence.Iterator` (fixed by copying each frame immediately inside the loop, raising TIFF accuracy from `0%` to `100%`).
2. **Digital PDF horizontal row alignment** in `PyMuPDF` (replaced plain text extraction with word bounding-box row reconstruction + adjacent-line fallback, raising PDF extraction accuracy from `67.9%` to `100%`).
3. **Header marker filtering** in supplier extraction (skipped `[Frame ...]`, `[Image ...]`, `[Sheet: ...]`, and `[CSV: ...]` section prefixes).
4. **Windows Python 3.9 wheel compatibility** (pinned `greenlet==3.1.1` for binary installation without requiring MSVC C++ Build Tools).
