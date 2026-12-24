"""Data validation engine: missing fields, numeric sanity, math reconciliation, duplicates, OCR confidence."""
from __future__ import annotations

import json
import re
from datetime import datetime
from typing import List, Optional

from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import Document, ExtractedInvoice, ValidationIssue


def normalize_key(value: Optional[str]) -> str:
    if not value:
        return ""
    return re.sub(r"[^a-z0-9]", "", value.lower())


def _add_issue(
    db: Session,
    doc: Document,
    inv: Optional[ExtractedInvoice],
    rule_code: str,
    severity: str,
    field_name: Optional[str],
    message: str,
    details: Optional[dict] = None,
) -> ValidationIssue:
    issue = ValidationIssue(
        document_id=doc.id,
        invoice_id=inv.id if inv else None,
        rule_code=rule_code,
        severity=severity,
        field_name=field_name,
        message=message,
        details_json=json.dumps(details or {}),
        resolved=False,
    )
    db.add(issue)
    return issue


def validate_document(db: Session, doc: Document) -> List[ValidationIssue]:
    """
    Clear previous validation issues for `doc` and run all validation rules.
    Sets `needs_review` on each invoice and on the document.
    """
    settings = get_settings()
    tol = settings.AMOUNT_TOLERANCE

    # Delete existing issues for this document before re-running
    db.query(ValidationIssue).filter(ValidationIssue.document_id == doc.id).delete()
    db.flush()

    issues: List[ValidationIssue] = []

    # 1. Exact duplicate file hash check (across other documents)
    dup_file = (
        db.query(Document)
        .filter(Document.sha256_hash == doc.sha256_hash, Document.id != doc.id, Document.status != "failed")
        .first()
    )
    if dup_file:
        issues.append(
            _add_issue(
                db,
                doc,
                None,
                "DUPLICATE_FILE_HASH",
                "warning",
                "file",
                f"Identical file content was previously uploaded as '{dup_file.filename}'.",
                {"duplicate_document_id": dup_file.id, "duplicate_filename": dup_file.filename},
            )
        )

    # 2. Low OCR confidence check
    if doc.ocr_used and doc.ocr_confidence is not None and doc.ocr_confidence < settings.OCR_LOW_CONFIDENCE_THRESHOLD:
        issues.append(
            _add_issue(
                db,
                doc,
                None,
                "LOW_OCR_CONFIDENCE",
                "warning",
                "ocr",
                f"OCR confidence ({doc.ocr_confidence:.0%}) is below recommended threshold ({settings.OCR_LOW_CONFIDENCE_THRESHOLD:.0%}). Manual inspection advised.",
                {"ocr_confidence": doc.ocr_confidence, "threshold": settings.OCR_LOW_CONFIDENCE_THRESHOLD},
            )
        )

    if not doc.invoices:
        issues.append(
            _add_issue(
                db,
                doc,
                None,
                "NO_INVOICE_EXTRACTED",
                "error",
                "document",
                "No structured invoice or financial record could be extracted from this document.",
            )
        )
        doc.needs_review = True
        db.flush()
        return issues

    doc_needs_review = any(i.severity in ("error", "warning") for i in issues)

    for inv in doc.invoices:
        inv_issues: List[ValidationIssue] = []

        # 3. Missing required fields (errors)
        required_fields = [
            ("invoice_number", "Invoice number"),
            ("invoice_date", "Invoice date"),
            ("supplier_name", "Supplier name"),
            ("total", "Total amount"),
        ]
        for fname, label in required_fields:
            val = getattr(inv, fname)
            if val is None or (isinstance(val, str) and not val.strip()):
                inv_issues.append(
                    _add_issue(
                        db,
                        doc,
                        inv,
                        "MISSING_REQUIRED_FIELD",
                        "error",
                        fname,
                        f"Required field '{label}' is missing or could not be extracted confidently.",
                    )
                )

        # Missing recommended fields (warnings)
        recommended_fields = [
            ("customer_name", "Customer name"),
            ("subtotal", "Subtotal"),
            ("currency", "Currency"),
        ]
        for fname, label in recommended_fields:
            val = getattr(inv, fname)
            if val is None or (isinstance(val, str) and not val.strip()):
                inv_issues.append(
                    _add_issue(
                        db,
                        doc,
                        inv,
                        "MISSING_RECOMMENDED_FIELD",
                        "warning",
                        fname,
                        f"Recommended field '{label}' is missing.",
                    )
                )

        # 4. Date sanity check
        if inv.invoice_date:
            try:
                parsed_dt = datetime.strptime(inv.invoice_date[:10], "%Y-%m-%d")
                if parsed_dt.year < 2000 or parsed_dt.year > datetime.now().year + 2:
                    inv_issues.append(
                        _add_issue(
                            db,
                            doc,
                            inv,
                            "SUSPICIOUS_DATE",
                            "warning",
                            "invoice_date",
                            f"Invoice date '{inv.invoice_date}' is outside expected range (2000–{datetime.now().year + 2}).",
                            {"value": inv.invoice_date},
                        )
                    )
            except ValueError:
                inv_issues.append(
                    _add_issue(
                        db,
                        doc,
                        inv,
                        "INVALID_DATE",
                        "error",
                        "invoice_date",
                        f"Invoice date '{inv.invoice_date}' is not a valid YYYY-MM-DD date.",
                        {"value": inv.invoice_date},
                    )
                )

        # 5. Numeric sanity checks
        for fname, label in [("subtotal", "Subtotal"), ("tax", "Tax"), ("total", "Total")]:
            val = getattr(inv, fname)
            if val is not None and val < 0:
                inv_issues.append(
                    _add_issue(
                        db,
                        doc,
                        inv,
                        "INVALID_NUMERIC_VALUE",
                        "error",
                        fname,
                        f"{label} cannot be negative (found {val:.2f}).",
                        {"value": val},
                    )
                )

        # 6. Tax anomaly check
        if inv.subtotal is not None and inv.subtotal > 0 and inv.tax is not None:
            if inv.tax > inv.subtotal:
                inv_issues.append(
                    _add_issue(
                        db,
                        doc,
                        inv,
                        "TAX_ANOMALY",
                        "error",
                        "tax",
                        f"Tax ({inv.tax:.2f}) exceeds subtotal ({inv.subtotal:.2f}).",
                        {"tax": inv.tax, "subtotal": inv.subtotal},
                    )
                )
            elif inv.tax / inv.subtotal > settings.MAX_TAX_RATE:
                rate = inv.tax / inv.subtotal
                inv_issues.append(
                    _add_issue(
                        db,
                        doc,
                        inv,
                        "TAX_ANOMALY",
                        "warning",
                        "tax",
                        f"Tax rate ({rate:.1%}) exceeds typical ceiling ({settings.MAX_TAX_RATE:.0%}).",
                        {"tax_rate": round(rate, 4), "tax": inv.tax, "subtotal": inv.subtotal},
                    )
                )

        # 7. Subtotal + Tax == Total reconciliation
        if inv.subtotal is not None and inv.total is not None:
            tax_val = inv.tax if inv.tax is not None else 0.0
            expected_total = round(inv.subtotal + tax_val, 2)
            diff = round(inv.total - expected_total, 2)
            if abs(diff) > tol:
                inv_issues.append(
                    _add_issue(
                        db,
                        doc,
                        inv,
                        "TOTAL_MISMATCH",
                        "error",
                        "total",
                        f"Subtotal ({inv.subtotal:.2f}) + Tax ({tax_val:.2f}) = {expected_total:.2f}, but Total is {inv.total:.2f} (diff: {diff:+.2f}).",
                        {
                            "subtotal": inv.subtotal,
                            "tax": tax_val,
                            "expected_total": expected_total,
                            "actual_total": inv.total,
                            "difference": diff,
                        },
                    )
                )

        # 8. Line-item math checks & Sum(line_items) == Subtotal
        line_sum = 0.0
        has_line_amounts = False
        for li in inv.line_items:
            if li.quantity is not None and li.unit_price is not None and li.amount is not None:
                expected_amt = round(li.quantity * li.unit_price, 2)
                if abs(li.amount - expected_amt) > tol:
                    inv_issues.append(
                        _add_issue(
                            db,
                            doc,
                            inv,
                            "LINE_ITEM_MATH_ERROR",
                            "error",
                            "line_items",
                            f"Line {li.line_number} ('{li.description or 'item'}'): {li.quantity} × {li.unit_price:.2f} = {expected_amt:.2f}, but amount is {li.amount:.2f}.",
                            {
                                "line_number": li.line_number,
                                "quantity": li.quantity,
                                "unit_price": li.unit_price,
                                "expected_amount": expected_amt,
                                "actual_amount": li.amount,
                            },
                        )
                    )
            if li.amount is not None:
                if li.amount < 0:
                    inv_issues.append(
                        _add_issue(
                            db,
                            doc,
                            inv,
                            "INVALID_NUMERIC_VALUE",
                            "error",
                            "line_items",
                            f"Line {li.line_number} has negative amount ({li.amount:.2f}).",
                            {"line_number": li.line_number, "value": li.amount},
                        )
                    )
                line_sum += li.amount
                has_line_amounts = True

        if has_line_amounts:
            line_sum = round(line_sum, 2)
            if inv.subtotal is not None and abs(line_sum - inv.subtotal) > tol:
                diff = round(inv.subtotal - line_sum, 2)
                inv_issues.append(
                    _add_issue(
                        db,
                        doc,
                        inv,
                        "LINE_ITEMS_SUBTOTAL_MISMATCH",
                        "error",
                        "subtotal",
                        f"Sum of line items ({line_sum:.2f}) does not match subtotal ({inv.subtotal:.2f}) (diff: {diff:+.2f}).",
                        {
                            "line_items_sum": line_sum,
                            "subtotal": inv.subtotal,
                            "difference": diff,
                        },
                    )
                )
            if inv.total is not None and inv.total == 0 and line_sum > 0:
                inv_issues.append(
                    _add_issue(
                        db,
                        doc,
                        inv,
                        "INVALID_NUMERIC_VALUE",
                        "error",
                        "total",
                        f"Total is 0.00 but line items sum to {line_sum:.2f}.",
                        {"line_items_sum": line_sum, "total": inv.total},
                    )
                )

        # 9. Duplicate invoice check (same normalized invoice_number across different documents)
        if inv.invoice_number:
            norm_inv = normalize_key(inv.invoice_number)
            norm_sup = normalize_key(inv.supplier_name)
            candidates = (
                db.query(ExtractedInvoice)
                .join(Document, Document.id == ExtractedInvoice.document_id)
                .filter(
                    ExtractedInvoice.document_id != doc.id,
                    ExtractedInvoice.invoice_number.isnot(None),
                    Document.status != "failed",
                )
                .all()
            )
            for other in candidates:
                if normalize_key(other.invoice_number) != norm_inv:
                    continue
                other_doc = other.document
                # Skip PDF-vs-Spreadsheet pairs for duplicate flagging (those are cross-verification pairs!)
                doc_is_sheet = doc.file_type in ("xlsx", "xls", "csv")
                other_is_sheet = other_doc.file_type in ("xlsx", "xls", "csv")
                if doc_is_sheet != other_is_sheet:
                    continue
                other_sup = normalize_key(other.supplier_name)
                if not norm_sup or not other_sup or norm_sup == other_sup or norm_sup in other_sup or other_sup in norm_sup:
                    inv_issues.append(
                        _add_issue(
                            db,
                            doc,
                            inv,
                            "DUPLICATE_INVOICE",
                            "warning",
                            "invoice_number",
                            f"Possible duplicate invoice '{inv.invoice_number}' (also found in '{other_doc.filename}').",
                            {
                                "duplicate_document_id": other_doc.id,
                                "duplicate_filename": other_doc.filename,
                                "invoice_number": inv.invoice_number,
                            },
                        )
                    )
                    break

        # 10. Uncertain extraction check (skip if manually corrected)
        if not inv.is_manually_corrected:
            try:
                uncertain = json.loads(inv.uncertain_fields_json or "[]")
            except json.JSONDecodeError:
                uncertain = []
            # Only add info/warning for low-confidence non-missing fields (missing already flagged above)
            low_conf_present = [f for f in uncertain if getattr(inv, f, None) is not None]
            if low_conf_present:
                inv_issues.append(
                    _add_issue(
                        db,
                        doc,
                        inv,
                        "UNCERTAIN_EXTRACTION",
                        "warning",
                        ",".join(low_conf_present),
                        f"Low extraction confidence on field(s): {', '.join(low_conf_present)}. Please verify.",
                        {"fields": low_conf_present},
                    )
                )

        inv_has_errors = any(i.severity == "error" for i in inv_issues)
        inv_has_warnings = any(i.severity == "warning" for i in inv_issues)
        inv.needs_review = inv_has_errors or inv_has_warnings
        if inv.needs_review:
            doc_needs_review = True
        issues.extend(inv_issues)

    doc.needs_review = doc_needs_review
    if doc.status != "failed":
        doc.status = "needs_review" if doc_needs_review else "completed"
    db.flush()
    return issues
