"""Cross-verification engine: PDF-to-PDF and PDF-to-Excel/CSV reconciliation."""
from __future__ import annotations

import json
import re
from difflib import SequenceMatcher
from typing import Any, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import CrossVerificationResult, Document, ExtractedInvoice


def _norm_id(val: Optional[str]) -> str:
    if not val:
        return ""
    return re.sub(r"[^a-z0-9]", "", val.lower())


def _norm_text(val: Optional[str]) -> str:
    if not val:
        return ""
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9\s]", " ", val.lower())).strip()


def _str_sim(a: Optional[str], b: Optional[str]) -> float:
    na, nb = _norm_text(a), _norm_text(b)
    if not na or not nb:
        return 0.0
    if na == nb:
        return 1.0
    return SequenceMatcher(None, na, nb).ratio()


def _pair_type(type_a: str, type_b: str) -> str:
    sheet_types = {"xlsx", "xls", "csv"}
    a_sheet = type_a in sheet_types
    b_sheet = type_b in sheet_types
    if not a_sheet and not b_sheet:
        return "pdf_pdf"
    if a_sheet and b_sheet:
        return "spreadsheet_spreadsheet"
    return "pdf_spreadsheet"


def _compare_invoices(
    src: ExtractedInvoice,
    tgt: ExtractedInvoice,
    tolerance: float,
) -> Tuple[List[Dict[str, Any]], float]:
    discrepancies: List[Dict[str, Any]] = []
    checks = 0
    matched = 0

    # Numeric fields
    for field_name in ("subtotal", "tax", "total"):
        a = getattr(src, field_name)
        b = getattr(tgt, field_name)
        if a is None and b is None:
            continue
        checks += 1
        if a is None or b is None:
            discrepancies.append(
                {
                    "field": field_name,
                    "source_value": a,
                    "target_value": b,
                    "delta": None,
                    "severity": "warning",
                    "message": f"{field_name} missing in {'source' if a is None else 'target'}.",
                }
            )
            continue
        delta = round(a - b, 2)
        if abs(delta) > tolerance:
            discrepancies.append(
                {
                    "field": field_name,
                    "source_value": a,
                    "target_value": b,
                    "delta": delta,
                    "severity": "error",
                    "message": f"{field_name} mismatch: {a:.2f} vs {b:.2f} (delta {delta:+.2f}).",
                }
            )
        else:
            matched += 1

    # String identity fields
    for field_name, threshold in [("supplier_name", 0.78), ("customer_name", 0.78)]:
        a = getattr(src, field_name)
        b = getattr(tgt, field_name)
        if a is None and b is None:
            continue
        checks += 1
        if a is None or b is None:
            discrepancies.append(
                {
                    "field": field_name,
                    "source_value": a,
                    "target_value": b,
                    "delta": None,
                    "severity": "warning",
                    "message": f"{field_name} missing in {'source' if a is None else 'target'}.",
                }
            )
            continue
        sim = _str_sim(a, b)
        if sim < threshold:
            discrepancies.append(
                {
                    "field": field_name,
                    "source_value": a,
                    "target_value": b,
                    "delta": round(sim, 3),
                    "severity": "warning",
                    "message": f"{field_name} differs: '{a}' vs '{b}' (similarity {sim:.0%}).",
                }
            )
        else:
            matched += 1

    # Exact fields: date, currency
    for field_name in ("invoice_date", "currency"):
        a = getattr(src, field_name)
        b = getattr(tgt, field_name)
        if a is None and b is None:
            continue
        checks += 1
        if a is None or b is None:
            discrepancies.append(
                {
                    "field": field_name,
                    "source_value": a,
                    "target_value": b,
                    "delta": None,
                    "severity": "warning",
                    "message": f"{field_name} missing in {'source' if a is None else 'target'}.",
                }
            )
        elif str(a).strip().upper() != str(b).strip().upper():
            discrepancies.append(
                {
                    "field": field_name,
                    "source_value": a,
                    "target_value": b,
                    "delta": None,
                    "severity": "error" if field_name == "currency" else "warning",
                    "message": f"{field_name} mismatch: '{a}' vs '{b}'.",
                }
            )
        else:
            matched += 1

    score = round(matched / checks, 4) if checks > 0 else 1.0
    return discrepancies, score


def run_cross_verification(db: Session, document_ids: Optional[List[str]] = None) -> List[CrossVerificationResult]:
    """
    Cross-verify invoices across all processed documents:
    - PDF/image ↔ PDF/image reconciliation
    - PDF/image ↔ Excel/CSV ledger reconciliation
    - Spreadsheet ↔ Spreadsheet reconciliation
    Also flags PDF invoices missing from uploaded spreadsheets (when spreadsheets exist).
    """
    settings = get_settings()
    tol = settings.AMOUNT_TOLERANCE

    # Clear old cross-verification results so dashboard stays current
    db.query(CrossVerificationResult).delete()
    db.flush()

    q = (
        db.query(ExtractedInvoice)
        .join(Document, Document.id == ExtractedInvoice.document_id)
        .filter(Document.status != "failed", ExtractedInvoice.invoice_number.isnot(None))
    )
    if document_ids:
        q = q.filter(Document.id.in_(document_ids))

    invoices = q.all()
    if not invoices:
        return []

    # Group invoices by normalized invoice_number
    groups: Dict[str, List[ExtractedInvoice]] = {}
    has_spreadsheets = False
    for inv in invoices:
        key = _norm_id(inv.invoice_number)
        if not key:
            continue
        if inv.document.file_type in ("xlsx", "xls", "csv"):
            has_spreadsheets = True
        groups.setdefault(key, []).append(inv)

    results: List[CrossVerificationResult] = []
    seen_pairs = set()

    for key, group in groups.items():
        if len(group) == 1:
            only_inv = group[0]
            # Flag PDF/image invoice absent from ledger if spreadsheets are loaded
            if has_spreadsheets and only_inv.document.file_type in ("pdf", "image"):
                res = CrossVerificationResult(
                    source_document_id=only_inv.document_id,
                    target_document_id=None,
                    source_invoice_id=only_inv.id,
                    target_invoice_id=None,
                    match_type="pdf_spreadsheet",
                    match_key=only_inv.invoice_number or key,
                    status="missing_in_target",
                    discrepancies_json=json.dumps(
                        [
                            {
                                "field": "invoice_number",
                                "source_value": only_inv.invoice_number,
                                "target_value": None,
                                "delta": None,
                                "severity": "warning",
                                "message": f"Invoice '{only_inv.invoice_number}' not found in any uploaded Excel/CSV ledger.",
                            }
                        ]
                    ),
                    score=0.0,
                )
                db.add(res)
                results.append(res)
            continue

        # Pairwise compare invoices sharing the same normalized invoice number across distinct documents
        for i in range(len(group)):
            for j in range(i + 1, len(group)):
                src, tgt = group[i], group[j]
                if src.document_id == tgt.document_id:
                    continue
                pair_id = tuple(sorted([src.id, tgt.id]))
                if pair_id in seen_pairs:
                    continue
                seen_pairs.add(pair_id)

                # Order so PDF/image is source when pairing with spreadsheet
                if src.document.file_type in ("xlsx", "xls", "csv") and tgt.document.file_type in ("pdf", "image"):
                    src, tgt = tgt, src

                ptype = _pair_type(src.document.file_type, tgt.document.file_type)
                discrepancies, score = _compare_invoices(src, tgt, tol)
                status = "discrepancy" if discrepancies else "matched"

                res = CrossVerificationResult(
                    source_document_id=src.document_id,
                    target_document_id=tgt.document_id,
                    source_invoice_id=src.id,
                    target_invoice_id=tgt.id,
                    match_type=ptype,
                    match_key=src.invoice_number or key,
                    status=status,
                    discrepancies_json=json.dumps(discrepancies),
                    score=score,
                )
                db.add(res)
                results.append(res)

    db.flush()
    return results
