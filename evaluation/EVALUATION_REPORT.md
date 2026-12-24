# Evaluation Report — DocuSense AI

Generated: `2026-12-24T16:47:24.683316+00:00`

## Overall Measured Metrics

| Metric | Value |
| --- | --- |
| Total Labeled Documents | 15 (12 valid, 3 corrupted) |
| Document Success Rate (valid docs) | **100.0%** |
| Document Failure Rate (valid docs) | **0.0%** |
| Corrupted File Catch Rate | **100.0%** (3/3) |
| Overall Field Extraction Accuracy | **100.0%** (96/96) |
| Validation Rule Recall (injected defects) | **100.0%** (5/5) |
| Mean Processing Time | 901.3 ms |
| P50 Processing Time | 38.5 ms |
| P95 Processing Time | 3787 ms |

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
| `pdf` | 7 | 568 | 100.0% | 100.0% |
| `image` | 3 | 2255.7 | 100.0% | 100.0% |
| `xlsx` | 1 | 29 | 100.0% | 100.0% |
| `csv` | 1 | 44 | 100.0% | 100.0% |

## Cross-Verification Summary

- Total pairs evaluated: **11**
- PDF ↔ PDF pairs: **2**
- PDF ↔ Spreadsheet pairs: **9**
- Matched: **7** | Discrepancies: **2** | Missing in ledger: **2**

## High-Volume Scalability Benchmark (100-page Digital PDF)

- Pages processed: **100**
- Elapsed time: **156 ms**
- Throughput: **641.0 pages/sec**
- Projected 1,000-page digital batch time: **~1.6 s** (single thread)

## Per-Document Results

| Filename | Category | Status | Time (ms) | Field Acc | Issues / Error |
| --- | --- | --- | ---: | ---: | --- |
| `inv_001_cloud_digital.pdf` | digital_pdf | completed | 50 | 100.0% | clean |
| `inv_002_multipage.pdf` | multipage_pdf | completed | 33 | 100.0% | clean |
| `inv_003_receipt_missing_customer.pdf` | receipt_partial | needs_review | 24 | 100.0% | MISSING_RECOMMENDED_FIELD |
| `inv_001_duplicate_copy.pdf` | duplicate_pdf | needs_review | 21 | 100.0% | DUPLICATE_INVOICE |
| `inv_004_math_mismatch.pdf` | validation_error | needs_review | 28 | 100.0% | TOTAL_MISMATCH |
| `inv_005_missing_inv_number.pdf` | validation_error | needs_review | 33 | 100.0% | MISSING_REQUIRED_FIELD |
| `inv_006_scanned_ocr.pdf` | scanned_pdf | completed | 3787 | 100.0% | clean |
| `inv_007_clean.png` | image_png | completed | 2315 | 100.0% | clean |
| `inv_008_poor_quality.jpg` | image_jpg_noisy | completed | 1891 | 100.0% | clean |
| `inv_009_multiframe.tiff` | image_tiff_multiframe | needs_review | 2561 | 100.0% | DUPLICATE_INVOICE |
| `ledger_q1_multisheet.xlsx` | xlsx_multisheet | needs_review | 29 | 100.0% | LINE_ITEMS_SUBTOTAL_MISMATCH, TOTAL_MISMATCH |
| `expenses_march.csv` | csv_ledger | completed | 44 | 100.0% | clean |
| `corrupted_broken.pdf` | corrupted | failed | 34 | — | Corrupted or unreadable PDF file: affa1855305b4e978a3946c77e28fda0_corrupted_broken.pdf |
| `corrupted_image.png` | corrupted | failed | 12 | — | Corrupted or unreadable image file: Truncated File Read |
| `empty_file.csv` | corrupted | failed | 3 | — | CSV file is empty (0 bytes). |
