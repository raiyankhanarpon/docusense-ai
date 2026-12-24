"""Generate a realistic labeled dataset of invoices, receipts, scans, spreadsheets, and edge cases."""
from __future__ import annotations

import csv
import json
import random
from pathlib import Path
from typing import Dict, List

import numpy as np
import openpyxl
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

DATASET_DIR = Path(__file__).resolve().parent / "dataset"


def _get_font(size: int):
    candidates = [
        r"C:\Windows\Fonts\arial.ttf",
        r"C:\Windows\Fonts\consola.ttf",
        r"C:\Windows\Fonts\segoeui.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size)
            except Exception:
                pass
    return ImageFont.load_default()


def _render_invoice_pdf(
    out_path: Path,
    inv: Dict,
    multi_page: bool = False,
    footer_note: str = "Thank you for your business.",
) -> None:
    c = canvas.Canvas(str(out_path), pagesize=letter)
    w, h = letter

    def draw_header(page_num: int):
        c.setFont("Helvetica-Bold", 18)
        c.drawString(50, h - 55, inv.get("supplier_name") or "UNKNOWN SUPPLIER")
        c.setFont("Helvetica-Bold", 15)
        c.drawRightString(w - 50, h - 55, "INVOICE" if inv.get("doc_kind", "invoice") == "invoice" else "RECEIPT")
        c.setFont("Helvetica", 10)
        y = h - 85
        if inv.get("invoice_number") is not None:
            c.drawRightString(w - 50, y, f"Invoice Number: {inv['invoice_number']}")
            y -= 15
        if inv.get("invoice_date") is not None:
            c.drawRightString(w - 50, y, f"Invoice Date: {inv['invoice_date']}")
            y -= 15
        if inv.get("currency") is not None:
            c.drawRightString(w - 50, y, f"Currency: {inv['currency']}")
        if inv.get("customer_name"):
            c.setFont("Helvetica-Bold", 10)
            c.drawString(50, h - 85, "Bill To:")
            c.setFont("Helvetica", 10)
            c.drawString(50, h - 100, inv["customer_name"])
        c.setFont("Helvetica", 9)
        c.drawRightString(w - 50, 30, f"Page {page_num}")

    draw_header(1)
    y = h - 145

    # Table header
    c.setFont("Helvetica-Bold", 10)
    c.drawString(50, y, "Description")
    c.drawString(305, y, "Qty")
    c.drawString(365, y, "Unit Price")
    c.drawString(470, y, "Amount")
    y -= 6
    c.line(50, y, w - 50, y)
    y -= 16

    items = inv.get("line_items", [])
    split_at = max(1, len(items) // 2) if multi_page and len(items) > 1 else len(items)

    c.setFont("Helvetica", 10)
    for idx, item in enumerate(items):
        if multi_page and idx == split_at:
            c.showPage()
            draw_header(2)
            y = h - 145
            c.setFont("Helvetica-Bold", 10)
            c.drawString(50, y, "Description")
            c.drawString(305, y, "Qty")
            c.drawString(365, y, "Unit Price")
            c.drawString(470, y, "Amount")
            y -= 6
            c.line(50, y, w - 50, y)
            y -= 16
            c.setFont("Helvetica", 10)

        # Wide spaces/columns so text extraction keeps alignment cleanly
        c.drawString(50, y, str(item["description"]))
        c.drawRightString(330, y, str(item["quantity"]))
        c.drawRightString(425, y, f"{item['unit_price']:.2f}")
        c.drawRightString(540, y, f"{item['amount']:.2f}")
        y -= 18

    y -= 16
    c.line(340, y + 10, w - 50, y + 10)
    curr_sym = {"$": "$", "USD": "$", "EUR": "EUR ", "GBP": "GBP ", "CAD": "CAD "}.get(inv.get("currency") or "", "")

    if inv.get("subtotal") is not None:
        c.setFont("Helvetica", 10)
        c.drawString(355, y, "Subtotal:")
        c.drawRightString(540, y, f"{curr_sym}{inv['subtotal']:.2f}")
        y -= 18
    if inv.get("tax") is not None:
        c.drawString(355, y, "Tax:")
        c.drawRightString(540, y, f"{curr_sym}{inv['tax']:.2f}")
        y -= 18
    if inv.get("total") is not None:
        c.setFont("Helvetica-Bold", 12)
        c.drawString(355, y, "Total Due:")
        c.drawRightString(540, y, f"{curr_sym}{inv['total']:.2f}")
        y -= 24

    c.setFont("Helvetica", 9)
    c.drawString(50, y - 10, footer_note)
    c.save()


def _render_invoice_image(inv: Dict, size=(1240, 1754), poor_quality: bool = False) -> Image.Image:
    img = Image.new("RGB", size, color=(255, 255, 255))
    draw = ImageDraw.Draw(img)
    f_title = _get_font(40)
    f_sub = _get_font(28)
    f_body = _get_font(24)
    f_bold = _get_font(26)

    draw.text((80, 70), inv.get("supplier_name") or "UNKNOWN SUPPLIER", fill=(15, 23, 42), font=f_title)
    draw.text((880, 75), "INVOICE", fill=(30, 64, 175), font=f_title)

    y = 165
    if inv.get("customer_name"):
        draw.text((80, y), f"Bill To: {inv['customer_name']}", fill=(30, 41, 59), font=f_body)
    if inv.get("invoice_number"):
        draw.text((700, y), f"Invoice Number: {inv['invoice_number']}", fill=(15, 23, 42), font=f_body)
        y += 42
    if inv.get("invoice_date"):
        draw.text((700, y), f"Invoice Date: {inv['invoice_date']}", fill=(15, 23, 42), font=f_body)
        y += 42
    if inv.get("currency"):
        draw.text((700, y), f"Currency: {inv['currency']}", fill=(15, 23, 42), font=f_body)
        y += 42

    y = max(y + 40, 340)
    draw.line([(80, y), (1160, y)], fill=(51, 65, 85), width=3)
    y += 18
    draw.text((80, y), "Description", fill=(15, 23, 42), font=f_bold)
    draw.text((640, y), "Qty", fill=(15, 23, 42), font=f_bold)
    draw.text((770, y), "Unit Price", fill=(15, 23, 42), font=f_bold)
    draw.text((990, y), "Amount", fill=(15, 23, 42), font=f_bold)
    y += 42
    draw.line([(80, y), (1160, y)], fill=(148, 163, 184), width=2)
    y += 22

    for item in inv.get("line_items", []):
        draw.text((80, y), str(item["description"]), fill=(30, 41, 59), font=f_body)
        draw.text((645, y), str(item["quantity"]), fill=(30, 41, 59), font=f_body)
        draw.text((775, y), f"{item['unit_price']:.2f}", fill=(30, 41, 59), font=f_body)
        draw.text((990, y), f"{item['amount']:.2f}", fill=(30, 41, 59), font=f_body)
        y += 48

    y += 25
    draw.line([(650, y), (1160, y)], fill=(51, 65, 85), width=2)
    y += 25

    if inv.get("subtotal") is not None:
        draw.text((700, y), f"Subtotal:  {inv['subtotal']:.2f}", fill=(15, 23, 42), font=f_sub)
        y += 46
    if inv.get("tax") is not None:
        draw.text((700, y), f"Tax:  {inv['tax']:.2f}", fill=(15, 23, 42), font=f_sub)
        y += 46
    if inv.get("total") is not None:
        draw.text((700, y), f"Total Due:  {inv['total']:.2f}", fill=(15, 23, 42), font=f_title)

    if poor_quality:
        # Simulate skew, low contrast, blur, and sensor noise
        img = img.rotate(2.3, resample=Image.Resampling.BICUBIC, fillcolor=(235, 235, 230))
        img = img.filter(ImageFilter.GaussianBlur(radius=0.8))
        arr = np.array(img, dtype=np.float32)
        arr = arr * 0.72 + 48.0  # lower contrast & dimmer paper
        rng = np.random.default_rng(42)
        noise = rng.normal(0, 11.0, arr.shape)
        arr = np.clip(arr + noise, 0, 255).astype(np.uint8)
        img = Image.fromarray(arr)

    return img


def _render_scanned_pdf(out_path: Path, inv: Dict, poor_quality: bool = False) -> None:
    img = _render_invoice_image(inv, poor_quality=poor_quality)
    img.save(str(out_path), "PDF", resolution=150.0)


def _render_large_pdf(out_path: Path, num_pages: int = 100) -> None:
    """Create a 100-page digital PDF for throughput benchmarking toward 1000-page workloads."""
    c = canvas.Canvas(str(out_path), pagesize=letter)
    w, h = letter
    for p in range(1, num_pages + 1):
        c.setFont("Helvetica-Bold", 14)
        if p == 1:
            c.drawString(50, h - 55, "Enterprise Cloud Systems Inc.")
            c.drawRightString(w - 50, h - 55, "INVOICE")
            c.setFont("Helvetica", 10)
            c.drawString(50, h - 85, "Bill To: Global Retail Holdings")
            c.drawRightString(w - 50, h - 85, "Invoice Number: INV-BULK-1000")
            c.drawRightString(w - 50, h - 100, "Invoice Date: 2025-11-30")
            c.drawRightString(w - 50, h - 115, "Currency: USD")
        else:
            c.drawString(50, h - 55, f"Usage Detail Appendix — Page {p} of {num_pages}")
        c.setFont("Helvetica", 9)
        y = h - 140
        for row in range(12):
            c.drawString(50, y, f"Compute Cluster Node #{p:03d}-{row+1:02d}  Usage Log  10.00 hrs  @ $1.00")
            y -= 28
        if p == num_pages:
            c.setFont("Helvetica-Bold", 11)
            c.drawString(350, 140, "Subtotal: $12000.00")
            c.drawString(350, 120, "Tax: $1200.00")
            c.drawString(350, 95, "Total Due: $13200.00")
        c.showPage()
    c.save()


def generate_all() -> List[Dict]:
    DATASET_DIR.mkdir(parents=True, exist_ok=True)
    ground_truth: List[Dict] = []

    # 1. Clean Digital PDFs
    inv1 = {
        "invoice_number": "INV-2025-001",
        "invoice_date": "2025-02-14",
        "supplier_name": "Acme Cloud Technologies Inc.",
        "customer_name": "Northstar Logistics LLC",
        "currency": "USD",
        "line_items": [
            {"description": "Cloud Hosting Cluster Pro", "quantity": 2, "unit_price": 450.00, "amount": 900.00},
            {"description": "Managed PostgreSQL Storage", "quantity": 1, "unit_price": 300.00, "amount": 300.00},
        ],
        "subtotal": 1200.00,
        "tax": 120.00,
        "total": 1320.00,
    }
    _render_invoice_pdf(DATASET_DIR / "inv_001_cloud_digital.pdf", inv1)
    ground_truth.append({"filename": "inv_001_cloud_digital.pdf", "category": "digital_pdf", "expect_corrupted": False, "expected_issues": [], "ground_truth": inv1})

    inv2 = {
        "invoice_number": "INV-2025-002",
        "invoice_date": "2025-03-01",
        "supplier_name": "Beacon Software Solutions Ltd",
        "customer_name": "Northstar Logistics LLC",
        "currency": "USD",
        "line_items": [
            {"description": "Enterprise SaaS License Seat", "quantity": 10, "unit_price": 80.00, "amount": 800.00},
            {"description": "API Gateway Throughput Pack", "quantity": 2, "unit_price": 150.00, "amount": 300.00},
            {"description": "Onboarding Workshop Hours", "quantity": 4, "unit_price": 125.00, "amount": 500.00},
            {"description": "Priority Support Retainer", "quantity": 1, "unit_price": 400.00, "amount": 400.00},
        ],
        "subtotal": 2000.00,
        "tax": 160.00,
        "total": 2160.00,
    }
    _render_invoice_pdf(DATASET_DIR / "inv_002_multipage.pdf", inv2, multi_page=True)
    ground_truth.append({"filename": "inv_002_multipage.pdf", "category": "multipage_pdf", "expect_corrupted": False, "expected_issues": [], "ground_truth": inv2})

    # 2. Receipt with missing customer name (tests non-hallucination!)
    inv3 = {
        "doc_kind": "receipt",
        "invoice_number": "INV-2025-003",
        "invoice_date": "2025-03-10",
        "supplier_name": "Harbor Freight & Express Co.",
        "customer_name": None,
        "currency": "EUR",
        "line_items": [
            {"description": "Air Cargo Express Delivery", "quantity": 1, "unit_price": 650.00, "amount": 650.00},
        ],
        "subtotal": 650.00,
        "tax": 130.00,
        "total": 780.00,
    }
    _render_invoice_pdf(DATASET_DIR / "inv_003_receipt_missing_customer.pdf", inv3)
    ground_truth.append({"filename": "inv_003_receipt_missing_customer.pdf", "category": "receipt_partial", "expect_corrupted": False, "expected_issues": ["MISSING_RECOMMENDED_FIELD"], "ground_truth": inv3})

    # 3. Duplicate invoice PDF (for PDF↔PDF cross-verification & duplicate detection!)
    _render_invoice_pdf(DATASET_DIR / "inv_001_duplicate_copy.pdf", inv1, footer_note="REMITTANCE COPY — DO NOT PAY TWICE.")
    ground_truth.append({"filename": "inv_001_duplicate_copy.pdf", "category": "duplicate_pdf", "expect_corrupted": False, "expected_issues": ["DUPLICATE_INVOICE"], "ground_truth": inv1})

    # 4. Intentional math error PDF (subtotal + tax != total)
    inv4 = {
        "invoice_number": "INV-2025-004",
        "invoice_date": "2025-03-18",
        "supplier_name": "Delta Engineering Partners",
        "customer_name": "Helios Health Group",
        "currency": "USD",
        "line_items": [
            {"description": "Security Audit Advisory", "quantity": 5, "unit_price": 200.00, "amount": 1000.00},
        ],
        "subtotal": 1000.00,
        "tax": 100.00,
        "total": 1250.00,  # INTENTIONAL MISMATCH (expected 1100.00)
    }
    _render_invoice_pdf(DATASET_DIR / "inv_004_math_mismatch.pdf", inv4)
    ground_truth.append({"filename": "inv_004_math_mismatch.pdf", "category": "validation_error", "expect_corrupted": False, "expected_issues": ["TOTAL_MISMATCH"], "ground_truth": inv4})

    # 5. Missing required field PDF (no invoice number)
    inv5 = {
        "invoice_number": None,
        "invoice_date": "2025-03-22",
        "supplier_name": "Vertex Marketing Agency",
        "customer_name": "Helios Health Group",
        "currency": "GBP",
        "line_items": [
            {"description": "Digital Campaign Design", "quantity": 1, "unit_price": 800.00, "amount": 800.00},
        ],
        "subtotal": 800.00,
        "tax": 160.00,
        "total": 960.00,
    }
    _render_invoice_pdf(DATASET_DIR / "inv_005_missing_inv_number.pdf", inv5)
    ground_truth.append({"filename": "inv_005_missing_inv_number.pdf", "category": "validation_error", "expect_corrupted": False, "expected_issues": ["MISSING_REQUIRED_FIELD"], "ground_truth": inv5})

    # 6. Scanned PDF (image-only, requires OCR)
    inv6 = {
        "invoice_number": "INV-2025-006",
        "invoice_date": "2025-04-02",
        "supplier_name": "Summit Hardware Supply Inc",
        "customer_name": "Northstar Logistics LLC",
        "currency": "USD",
        "line_items": [
            {"description": "Workstation Laptop Pro", "quantity": 2, "unit_price": 1500.00, "amount": 3000.00},
            {"description": "External 4K Monitor", "quantity": 2, "unit_price": 500.00, "amount": 1000.00},
        ],
        "subtotal": 4000.00,
        "tax": 320.00,
        "total": 4320.00,
    }
    _render_scanned_pdf(DATASET_DIR / "inv_006_scanned_ocr.pdf", inv6, poor_quality=False)
    ground_truth.append({"filename": "inv_006_scanned_ocr.pdf", "category": "scanned_pdf", "expect_corrupted": False, "expected_issues": [], "ground_truth": inv6})

    # 7. Clean PNG image invoice
    inv7 = {
        "invoice_number": "INV-2025-007",
        "invoice_date": "2025-04-09",
        "supplier_name": "Orion Consulting Group",
        "customer_name": "Meridian Retail Corp",
        "currency": "USD",
        "line_items": [
            {"description": "Architecture Review Sprint", "quantity": 3, "unit_price": 600.00, "amount": 1800.00},
        ],
        "subtotal": 1800.00,
        "tax": 180.00,
        "total": 1980.00,
    }
    _render_invoice_image(inv7, poor_quality=False).save(DATASET_DIR / "inv_007_clean.png")
    ground_truth.append({"filename": "inv_007_clean.png", "category": "image_png", "expect_corrupted": False, "expected_issues": [], "ground_truth": inv7})

    # 8. Poor-quality noisy/skewed JPG invoice
    inv8 = {
        "invoice_number": "INV-2025-008",
        "invoice_date": "2025-04-15",
        "supplier_name": "Pacific Office Supply",
        "customer_name": "Meridian Retail Corp",
        "currency": "USD",
        "line_items": [
            {"description": "Ergonomic Chair Set", "quantity": 4, "unit_price": 250.00, "amount": 1000.00},
        ],
        "subtotal": 1000.00,
        "tax": 80.00,
        "total": 1080.00,
    }
    _render_invoice_image(inv8, poor_quality=True).save(DATASET_DIR / "inv_008_poor_quality.jpg", quality=62)
    ground_truth.append({"filename": "inv_008_poor_quality.jpg", "category": "image_jpg_noisy", "expect_corrupted": False, "expected_issues": [], "ground_truth": inv8})

    # 9. Multi-frame TIFF
    img_t1 = _render_invoice_image(inv7, poor_quality=False)
    img_t2 = Image.new("RGB", (1240, 600), color=(255, 255, 255))
    d2 = ImageDraw.Draw(img_t2)
    d2.text((80, 120), "Terms: Net 30 Days. Wire transfer instructions included.", fill=(15, 23, 42), font=_get_font(28))
    img_t1.save(DATASET_DIR / "inv_009_multiframe.tiff", save_all=True, append_images=[img_t2])
    ground_truth.append({"filename": "inv_009_multiframe.tiff", "category": "image_tiff_multiframe", "expect_corrupted": False, "expected_issues": [], "ground_truth": inv7})

    # 10. Multi-sheet XLSX Ledger (matches INV-2025-001, discrepancy on INV-2025-002!)
    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "Invoices"
    ws1.append(["Invoice Number", "Invoice Date", "Supplier Name", "Customer Name", "Subtotal", "Tax", "Total", "Currency"])
    ws1.append(["INV-2025-001", "2025-02-14", "Acme Cloud Technologies Inc.", "Northstar Logistics LLC", 1200.00, 120.00, 1320.00, "USD"])
    ws1.append(["INV-2025-002", "2025-03-01", "Beacon Software Solutions Ltd", "Northstar Logistics LLC", 2000.00, 160.00, 2110.00, "USD"])  # $50 discrepancy vs PDF!
    ws1.append(["INV-2025-006", "2025-04-02", "Summit Hardware Supply Inc", "Northstar Logistics LLC", 4000.00, 320.00, 4320.00, "USD"])

    ws2 = wb.create_sheet("Line Items")
    ws2.append(["Invoice Number", "Description", "Quantity", "Unit Price", "Amount"])
    ws2.append(["INV-2025-001", "Cloud Hosting Cluster Pro", 2, 450.00, 900.00])
    ws2.append(["INV-2025-001", "Managed PostgreSQL Storage", 1, 300.00, 300.00])
    ws2.append(["INV-2025-002", "Enterprise SaaS License Seat", 10, 80.00, 800.00])
    ws2.append(["INV-2025-006", "Workstation Laptop Pro", 2, 1500.00, 3000.00])
    wb.save(DATASET_DIR / "ledger_q1_multisheet.xlsx")

    ground_truth.append({
        "filename": "ledger_q1_multisheet.xlsx",
        "category": "xlsx_multisheet",
        "expect_corrupted": False,
        "expected_issues": ["TOTAL_MISMATCH"],
        "ground_truth": {
            "invoice_number": "INV-2025-001",
            "invoice_date": "2025-02-14",
            "supplier_name": "Acme Cloud Technologies Inc.",
            "customer_name": "Northstar Logistics LLC",
            "subtotal": 1200.00,
            "tax": 120.00,
            "total": 1320.00,
            "currency": "USD",
        },
    })

    # 11. CSV Ledger
    csv_path = DATASET_DIR / "expenses_march.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.writer(f)
        writer.writerow(["invoice_number", "invoice_date", "supplier", "customer", "subtotal", "tax", "total", "currency"])
        writer.writerow(["INV-2025-007", "2025-04-09", "Orion Consulting Group", "Meridian Retail Corp", 1800.00, 180.00, 1980.00, "USD"])
        writer.writerow(["INV-2025-008", "2025-04-15", "Pacific Office Supply", "Meridian Retail Corp", 1000.00, 80.00, 1080.00, "USD"])
    ground_truth.append({
        "filename": "expenses_march.csv",
        "category": "csv_ledger",
        "expect_corrupted": False,
        "expected_issues": [],
        "ground_truth": inv7,
    })

    # 12. Corrupted files (failure scenario tests!)
    (DATASET_DIR / "corrupted_broken.pdf").write_bytes(b"%PDF-1.4\nGARBAGE_TRUNCATED_CONTENT_NOT_VALID")
    ground_truth.append({"filename": "corrupted_broken.pdf", "category": "corrupted", "expect_corrupted": True, "expected_issues": [], "ground_truth": None})

    (DATASET_DIR / "corrupted_image.png").write_bytes(b"\x89PNG\r\n\x1a\nCORRUPT_BYTES_HERE")
    ground_truth.append({"filename": "corrupted_image.png", "category": "corrupted", "expect_corrupted": True, "expected_issues": [], "ground_truth": None})

    (DATASET_DIR / "empty_file.csv").write_bytes(b"")
    ground_truth.append({"filename": "empty_file.csv", "category": "corrupted", "expect_corrupted": True, "expected_issues": [], "ground_truth": None})

    # 13. 100-page benchmark PDF (saved separately for throughput test)
    _render_large_pdf(DATASET_DIR / "benchmark_100pages.pdf", num_pages=100)

    # Save ground truth manifest
    gt_path = Path(__file__).resolve().parent / "ground_truth.json"
    gt_path.write_text(json.dumps(ground_truth, indent=2), encoding="utf-8")
    print(f"Generated {len(ground_truth)} labeled files + 100-page benchmark PDF in {DATASET_DIR}")
    return ground_truth


if __name__ == "__main__":
    generate_all()
