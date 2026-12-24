"""ORM-to-Pydantic serialization helpers."""
from __future__ import annotations

import json
from typing import Dict

from sqlalchemy.orm import Session

from .models import CrossVerificationResult, Document, ExtractedInvoice
from .schemas import (
    CrossVerificationSchema,
    DocumentDetailSchema,
    DocumentPageSchema,
    DocumentSummarySchema,
    ExtractedInvoiceSchema,
    LineItemSchema,
    ProcessingHistorySchema,
    ValidationIssueSchema,
)


def _safe_json(raw: str | None, fallback):
    if not raw:
        return fallback
    try:
        return json.loads(raw)
    except Exception:
        return fallback


def serialize_invoice(inv: ExtractedInvoice) -> ExtractedInvoiceSchema:
    return ExtractedInvoiceSchema(
        id=inv.id,
        document_id=inv.document_id,
        page_number=inv.page_number,
        invoice_number=inv.invoice_number,
        invoice_date=inv.invoice_date,
        supplier_name=inv.supplier_name,
        customer_name=inv.customer_name,
        subtotal=inv.subtotal,
        tax=inv.tax,
        total=inv.total,
        currency=inv.currency,
        field_confidences=_safe_json(inv.field_confidences_json, {}),
        uncertain_fields=_safe_json(inv.uncertain_fields_json, []),
        line_items=[
            LineItemSchema(
                id=li.id,
                line_number=li.line_number,
                description=li.description,
                quantity=li.quantity,
                unit_price=li.unit_price,
                amount=li.amount,
            )
            for li in inv.line_items
        ],
        is_manually_corrected=inv.is_manually_corrected,
        corrected_by=inv.corrected_by,
        corrected_at=inv.corrected_at,
        needs_review=inv.needs_review,
        raw_json=_safe_json(inv.raw_json, {}),
    )


def serialize_document_summary(doc: Document) -> DocumentSummarySchema:
    primary = doc.invoices[0] if doc.invoices else None
    err_cnt = sum(1 for v in doc.validation_issues if v.severity == "error")
    warn_cnt = sum(1 for v in doc.validation_issues if v.severity == "warning")
    return DocumentSummarySchema(
        id=doc.id,
        filename=doc.filename,
        file_type=doc.file_type,
        mime_type=doc.mime_type,
        file_size=doc.file_size,
        page_count=doc.page_count,
        sheet_count=doc.sheet_count,
        status=doc.status,
        stage=doc.stage,
        progress=doc.progress,
        error_message=doc.error_message,
        ocr_used=doc.ocr_used,
        ocr_confidence=doc.ocr_confidence,
        extraction_method=doc.extraction_method,
        needs_review=doc.needs_review,
        processing_time_ms=doc.processing_time_ms,
        invoice_count=len(doc.invoices),
        primary_invoice_number=primary.invoice_number if primary else None,
        primary_supplier=primary.supplier_name if primary else None,
        primary_date=primary.invoice_date if primary else None,
        primary_total=primary.total if primary else None,
        primary_currency=primary.currency if primary else None,
        error_count=err_cnt,
        warning_count=warn_cnt,
        created_at=doc.created_at,
        updated_at=doc.updated_at,
    )


def serialize_cross_verification(
    cv: CrossVerificationResult, doc_map: Dict[str, Document]
) -> CrossVerificationSchema:
    src = doc_map.get(cv.source_document_id)
    tgt = doc_map.get(cv.target_document_id) if cv.target_document_id else None
    return CrossVerificationSchema(
        id=cv.id,
        source_document_id=cv.source_document_id,
        source_filename=src.filename if src else None,
        source_file_type=src.file_type if src else None,
        target_document_id=cv.target_document_id,
        target_filename=tgt.filename if tgt else None,
        target_file_type=tgt.file_type if tgt else None,
        match_type=cv.match_type,
        match_key=cv.match_key,
        status=cv.status,
        discrepancies=_safe_json(cv.discrepancies_json, []),
        score=cv.score,
        created_at=cv.created_at,
    )


def serialize_document_detail(db: Session, doc: Document) -> DocumentDetailSchema:
    summary = serialize_document_summary(doc)
    cvs = (
        db.query(CrossVerificationResult)
        .filter(
            (CrossVerificationResult.source_document_id == doc.id)
            | (CrossVerificationResult.target_document_id == doc.id)
        )
        .all()
    )
    doc_ids = {doc.id}
    for cv in cvs:
        doc_ids.add(cv.source_document_id)
        if cv.target_document_id:
            doc_ids.add(cv.target_document_id)
    doc_map = {d.id: d for d in db.query(Document).filter(Document.id.in_(doc_ids)).all()}

    return DocumentDetailSchema(
        **summary.model_dump(),
        sha256_hash=doc.sha256_hash,
        raw_text=doc.raw_text,
        pages=[
            DocumentPageSchema(
                id=p.id,
                page_number=p.page_number,
                label=p.label,
                raw_text=p.raw_text,
                structured_data=_safe_json(p.structured_json, None),
                extraction_source=p.extraction_source,
                confidence=p.confidence,
                char_count=p.char_count,
                width=p.width,
                height=p.height,
            )
            for p in doc.pages
        ],
        invoices=[serialize_invoice(inv) for inv in doc.invoices],
        validation_issues=[
            ValidationIssueSchema(
                id=v.id,
                document_id=v.document_id,
                invoice_id=v.invoice_id,
                rule_code=v.rule_code,
                severity=v.severity,
                field_name=v.field_name,
                message=v.message,
                details=_safe_json(v.details_json, {}),
                resolved=v.resolved,
                created_at=v.created_at,
            )
            for v in doc.validation_issues
        ],
        history=[
            ProcessingHistorySchema(
                id=h.id,
                job_id=h.job_id,
                attempt=h.attempt,
                stage=h.stage,
                status=h.status,
                message=h.message,
                duration_ms=h.duration_ms,
                details=_safe_json(h.details_json, {}),
                created_at=h.created_at,
            )
            for h in doc.history
        ],
        cross_verifications=[serialize_cross_verification(cv, doc_map) for cv in cvs],
    )
