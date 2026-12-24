"""Comprehensive automated test suite for DocuSense AI (Tasks 1–7)."""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import time
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageDraw
from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

ROOT = Path(__file__).resolve().parent.parent.parent
BACKEND_DIR = ROOT / "backend"
sys.path.insert(0, str(BACKEND_DIR))

# Configure isolated test database BEFORE importing app
_TEST_DIR = tempfile.mkdtemp(prefix="docusense_pytest_")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TEST_DIR, 'test.db').as_posix()}"
os.environ["STORAGE_DIR"] = str(Path(_TEST_DIR, "uploads"))
os.environ["LLM_PROVIDER"] = "heuristic"

from app.database import SessionLocal, init_db  # noqa: E402
from app.extraction.extractor import extract_invoice_from_text, extract_invoices_from_sheets  # noqa: E402
from app.main import app  # noqa: E402
from app.pipeline.ocr_processor import process_image_file  # noqa: E402
from app.pipeline.pdf_processor import process_pdf_file  # noqa: E402
from app.pipeline.security import SecurityValidationError, sanitize_filename, validate_upload_bytes  # noqa: E402
from app.pipeline.spreadsheet_processor import process_spreadsheet_file  # noqa: E402
from app.search.search_engine import index_document, search_documents  # noqa: E402
from app.worker import process_document_sync  # noqa: E402


def _make_pdf_bytes(lines: list[str], multipage: bool = False) -> bytes:
    buf = io.BytesIO()
    c = canvas.Canvas(buf, pagesize=letter)
    y = 740
    for i, line in enumerate(lines):
        if multipage and i == len(lines) // 2:
            c.showPage()
            y = 740
        c.drawString(50, y, line)
        y -= 20
    c.save()
    return buf.getvalue()


def _make_invoice_png_bytes() -> bytes:
    img = Image.new("RGB", (1100, 700), "white")
    draw = ImageDraw.Draw(img)
    lines = [
        "Apex Cloud Systems Inc",
        "Invoice Number: INV-OCR-900",
        "Invoice Date: 2025-05-01",
        "Bill To: Beta Retail Corp",
        "Currency: USD",
        "Subtotal: 500.00",
        "Tax: 50.00",
        "Total Due: 550.00",
    ]
    y = 60
    for ln in lines:
        draw.text((70, y), ln, fill="black")
        y += 65
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def _make_xlsx_bytes() -> bytes:
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Invoices"
    ws.append(["Invoice Number", "Invoice Date", "Supplier Name", "Customer Name", "Subtotal", "Tax", "Total", "Currency"])
    ws.append(["INV-T-100", "2025-05-10", "Nova Supply Ltd", "Zenith Corp", 1000.00, 100.00, 1100.00, "USD"])
    ws2 = wb.create_sheet("Line Items")
    ws2.append(["Invoice Number", "Description", "Quantity", "Unit Price", "Amount"])
    ws2.append(["INV-T-100", "Cloud Compute Node", 2, 500.00, 1000.00])
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


# ---------------------------- Security Tests ---------------------------- #

def test_sanitize_filename_prevents_traversal():
    assert ".." not in sanitize_filename("../../etc/passwd.pdf")
    assert "/" not in sanitize_filename("..\\windows\\system32\\evil.pdf")
    assert sanitize_filename("invoice 2025 (final).pdf").endswith(".pdf")


def test_validate_upload_blocks_exe_and_unsupported():
    with pytest.raises(SecurityValidationError):
        validate_upload_bytes("malware.exe", b"MZ\x90\x00")
    with pytest.raises(SecurityValidationError):
        validate_upload_bytes("fake.pdf", b"MZ\x90\x00")
    with pytest.raises(SecurityValidationError):
        validate_upload_bytes("notes.txt", b"hello")


# ---------------------------- Pipeline Unit Tests ---------------------------- #

def test_pdf_processor_single_and_multipage(tmp_path: Path):
    pdf_path = tmp_path / "multi.pdf"
    pdf_path.write_bytes(
        _make_pdf_bytes(
            [
                "Nova Supply Ltd",
                "Invoice Number: INV-T-100",
                "Invoice Date: 2025-05-10",
                "Bill To: Zenith Corp",
                "Currency: USD",
                "Subtotal: $1000.00",
                "Tax: $100.00",
                "Total Due: $1100.00",
            ],
            multipage=True,
        )
    )
    res = process_pdf_file(pdf_path)
    assert res.page_count == 2
    assert "INV-T-100" in res.full_text
    assert res.ocr_used is False


def test_pdf_processor_corrupted_file(tmp_path: Path):
    bad = tmp_path / "corrupt.pdf"
    bad.write_bytes(b"%PDF-1.4 BROKEN")
    with pytest.raises(ValueError, match="Corrupted"):
        process_pdf_file(bad)


def test_ocr_processor_on_image(tmp_path: Path):
    img_path = tmp_path / "inv.png"
    img_path.write_bytes(_make_invoice_png_bytes())
    pages = process_image_file(img_path)
    assert len(pages) == 1
    assert pages[0].confidence > 0.5
    assert "INV" in pages[0].text.upper() or "550" in pages[0].text


def test_spreadsheet_processor_xlsx_multisheet_and_csv(tmp_path: Path):
    xlsx_path = tmp_path / "ledger.xlsx"
    xlsx_path.write_bytes(_make_xlsx_bytes())
    res = process_spreadsheet_file(xlsx_path, "xlsx")
    assert res.sheet_count == 2
    assert res.sheets[0].row_count == 1
    assert res.sheets[1].row_count == 1

    invs = extract_invoices_from_sheets(res.sheets, "ledger.xlsx")
    assert len(invs) == 1
    assert invs[0].invoice_number == "INV-T-100"
    assert invs[0].total == 1100.0
    assert len(invs[0].line_items) == 1

    csv_path = tmp_path / "empty.csv"
    csv_path.write_bytes(b"")
    with pytest.raises(ValueError, match="empty"):
        process_spreadsheet_file(csv_path, "csv")


# ---------------------------- Extraction Tests ---------------------------- #

def test_extraction_does_not_hallucinate_missing_fields():
    raw = """
    Corner Coffee Roasters
    Date: 2025-05-12
    Total: $24.50
    """
    inv = extract_invoice_from_text(raw, "coffee.pdf", "pdf")
    assert inv.invoice_number is None
    assert "invoice_number" in inv.uncertain_fields
    assert inv.customer_name is None
    assert inv.subtotal is None
    assert inv.tax is None
    assert inv.total == 24.50
    assert inv.currency == "USD"
    assert inv.invoice_date == "2025-05-12"


# ---------------------------- End-to-End API Tests ---------------------------- #

@pytest.fixture(scope="module")
def client():
    init_db()
    with TestClient(app) as c:
        yield c


def _wait_for_doc(client: TestClient, doc_id: str, timeout: float = 15.0) -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        st = client.get(f"/api/documents/{doc_id}/status").json()
        if st["status"] in ("completed", "needs_review", "failed"):
            return st
        time.sleep(0.15)
    raise AssertionError(f"Document {doc_id} did not finish within {timeout}s")


def test_api_health_and_stats(client: TestClient):
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    s = client.get("/api/stats")
    assert s.status_code == 200
    assert "total_documents" in s.json()


def test_api_upload_process_correct_search_and_xverify(client: TestClient):
    # Upload clean PDF + matching XLSX with $50 discrepancy + corrupted PDF
    pdf_bytes = _make_pdf_bytes(
        [
            "Nova Supply Ltd",
            "Invoice Number: INV-API-200",
            "Invoice Date: 2025-06-01",
            "Bill To: Zenith Corp",
            "Currency: USD",
            "Description     Qty   Unit Price   Amount",
            "Cloud Hosting Cluster   2   500.00   1000.00",
            "Subtotal: $1000.00",
            "Tax: $100.00",
            "Total Due: $1100.00",
        ]
    )
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.append(["Invoice Number", "Invoice Date", "Supplier Name", "Customer Name", "Subtotal", "Tax", "Total", "Currency"])
    ws.append(["INV-API-200", "2025-06-01", "Nova Supply Ltd", "Zenith Corp", 1000.00, 100.00, 1150.00, "USD"])
    xbuf = io.BytesIO()
    wb.save(xbuf)

    upload_res = client.post(
        "/api/documents/upload",
        files=[
            ("files", ("api_clean.pdf", pdf_bytes, "application/pdf")),
            ("files", ("api_ledger.xlsx", xbuf.getvalue(), "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")),
            ("files", ("api_broken.pdf", b"%PDF-1.4 CORRUPT", "application/pdf")),
        ],
    )
    assert upload_res.status_code == 202
    accepted = upload_res.json()["accepted"]
    assert len(accepted) == 3

    pdf_id = accepted[0]["document_id"]
    xlsx_id = accepted[1]["document_id"]
    bad_id = accepted[2]["document_id"]

    assert _wait_for_doc(client, pdf_id)["status"] in ("completed", "needs_review")
    assert _wait_for_doc(client, xlsx_id)["status"] in ("completed", "needs_review")
    assert _wait_for_doc(client, bad_id)["status"] == "failed"

    # Detail check
    detail = client.get(f"/api/documents/{pdf_id}").json()
    assert detail["invoices"][0]["invoice_number"] == "INV-API-200"
    assert detail["invoices"][0]["total"] == 1100.0

    # Cross-verification detects PDF vs Excel discrepancy ($1100 vs $1150)
    cv_res = client.post("/api/cross-verify/run")
    assert cv_res.status_code == 200
    pairs = cv_res.json()
    assert any(p["match_key"] == "INV-API-200" and p["status"] == "discrepancy" for p in pairs)

    # Manual correction on Excel fixes discrepancy -> becomes matched!
    fix_res = client.patch(
        f"/api/documents/{xlsx_id}/extraction",
        json={"total": 1100.0, "corrected_by": "qa_tester", "notes": "Fixed typo"},
    )
    assert fix_res.status_code == 200
    assert fix_res.json()["invoices"][0]["is_manually_corrected"] is True

    cv_after = client.get("/api/cross-verify").json()
    assert any(p["match_key"] == "INV-API-200" and p["status"] == "matched" for p in cv_after)

    # Keyword + semantic search ("cloud server infrastructure" matches "Cloud Hosting Cluster")
    sr_kw = client.post("/api/search", json={"query": "INV-API-200", "mode": "keyword"}).json()
    assert sr_kw["total"] >= 1

    sr_sem = client.post("/api/search", json={"query": "aws server infrastructure", "mode": "semantic"}).json()
    assert sr_sem["total"] >= 1
    assert any(r["document"]["id"] == pdf_id for r in sr_sem["results"])

    # Reprocess failed job returns 202
    rp = client.post(f"/api/documents/{bad_id}/reprocess")
    assert rp.status_code == 202
    assert _wait_for_doc(client, bad_id)["status"] == "failed"

    # Reject unsupported file extension cleanly
    rej = client.post(
        "/api/documents/upload",
        files=[("files", ("script.sh", b"echo hi", "text/plain"))],
    )
    assert rej.status_code == 400
    assert len(rej.json()["rejected"]) == 1

    # Delete cleans up
    d_res = client.delete(f"/api/documents/{bad_id}")
    assert d_res.status_code == 200
    assert client.get(f"/api/documents/{bad_id}").status_code == 404
