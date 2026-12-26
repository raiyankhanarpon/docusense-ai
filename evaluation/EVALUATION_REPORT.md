# Evaluation Report — DocuSense AI

Generated: `2026-12-26T08:10:49.155116+00:00`

## Overall Measured Metrics

| Metric | Value |
| --- | --- |
| Total Labeled Documents | 15 (12 valid, 3 corrupted) |
| Document Success Rate (valid docs) | **100.0%** |
| Document Failure Rate (valid docs) | **0.0%** |
| Corrupted File Catch Rate | **100.0%** (3/3) |
| Overall Field Extraction Accuracy | **100.0%** (96/96) |
| Validation Rule Recall (injected defects) | **100.0%** (5/5) |
| Mean Processing Time | 1327.5 ms |
| P50 Processing Time | 31.5 ms |
| P95 Processing Time | 5429 ms |

## Per-Field Extraction Accuracy

| Field | Correct | Total | Accuracy |
| --- | ---: | ---: | ---: |
| `invoice_number` | 12 | 12 | 100.0% |
| `invoice_date` | 12 | 12 | 100.0% |
| `supplier_name` | 12 | 12 | 100.0% |
| `customer_name` | 12 | 12 | 100.0% |
| `subtotal` | 12 | 12 | 100.0% |
| `tax` | 12 | 12 | 100.0% |
| `total` | 12 | 12 | 100.0% |
| `currency` | 12 | 12 | 100.0% |

## By File Type

| File Type | Count | Avg Time (ms) | Success Rate | Field Accuracy |
| --- | ---: | ---: | ---: | ---: |
| `pdf` | 7 | 802.1 | 100.0% | 100.0% |
| `image` | 3 | 3417.3 | 100.0% | 100.0% |
| `xlsx` | 1 | 36 | 100.0% | 100.0% |
| `csv` | 1 | 27 | 100.0% | 100.0% |

## Cross-Verification Summary

- Total pairs evaluated: **11**
- PDF ↔ PDF pairs: **2**
- PDF ↔ Spreadsheet pairs: **9**
- Matched: **7** | Discrepancies: **2** | Missing in ledger: **2**

## High-Volume Scalability Benchmark (100-page Digital PDF)

- Pages processed: **100**
- Elapsed time: **146 ms**
- Throughput: **684.9 pages/sec**
- Projected 1,000-page digital batch time: **~1.5 s** (single thread)

## Per-Document Results

| Filename | Category | Status | Time (ms) | Field Acc | Issues / Error |
| --- | --- | --- | ---: | ---: | --- |
| `inv_001_cloud_digital.pdf` | digital_pdf | completed | 64 | 100.0% | clean |
| `inv_002_multipage.pdf` | multipage_pdf | completed | 27 | 100.0% | clean |
| `inv_003_receipt_missing_customer.pdf` | receipt_partial | needs_review | 24 | 100.0% | MISSING_RECOMMENDED_FIELD |
| `inv_001_duplicate_copy.pdf` | duplicate_pdf | needs_review | 27 | 100.0% | DUPLICATE_INVOICE |
| `inv_004_math_mismatch.pdf` | validation_error | needs_review | 22 | 100.0% | TOTAL_MISMATCH |
| `inv_005_missing_inv_number.pdf` | validation_error | needs_review | 22 | 100.0% | MISSING_REQUIRED_FIELD |
| `inv_006_scanned_ocr.pdf` | scanned_pdf | completed | 5429 | 100.0% | clean |
| `inv_007_clean.png` | image_png | completed | 3698 | 100.0% | clean |
| `inv_008_poor_quality.jpg` | image_jpg_noisy | completed | 2907 | 100.0% | clean |
| `inv_009_multiframe.tiff` | image_tiff_multiframe | needs_review | 3647 | 100.0% | DUPLICATE_INVOICE |
| `ledger_q1_multisheet.xlsx` | xlsx_multisheet | needs_review | 36 | 100.0% | LINE_ITEMS_SUBTOTAL_MISMATCH, TOTAL_MISMATCH |
| `expenses_march.csv` | csv_ledger | completed | 27 | 100.0% | clean |
| `corrupted_broken.pdf` | corrupted | failed | 19 | — | Corrupted or unreadable PDF file: 01ea67be9140493bbf51df11a9b7fe0a_corrupted_broken.pdf |
| `corrupted_image.png` | corrupted | failed | 10 | — | Corrupted or unreadable image file: Truncated File Read |
| `empty_file.csv` | corrupted | failed | 6 | — | CSV file is empty (0 bytes). |
