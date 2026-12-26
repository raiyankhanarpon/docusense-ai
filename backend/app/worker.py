"""Durable background job queue & end-to-end document processing orchestrator."""
from __future__ import annotations

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from sqlalchemy.orm import Session

from .config import get_settings
from .database import SessionLocal
from .extraction.extractor import ExtractedInvoiceData, extract_invoice_from_text, extract_invoices_from_sheets
from .models import (
    BackgroundJob,
    Document,
    DocumentPage,
    ExtractedInvoice,
    LineItem,
    ProcessingHistory,
)
from .search.search_engine import index_document
from .validation.cross_verify import run_cross_verification
from .validation.validator import validate_document

logger = logging.getLogger(__name__)


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _log_history(
    db: Session,
    doc_id: str,
    job_id: Optional[str],
    attempt: int,
    stage: str,
    status: str,
    message: str,
    duration_ms: Optional[int] = None,
    details: Optional[dict] = None,
) -> None:
    db.add(
        ProcessingHistory(
            document_id=doc_id,
            job_id=job_id,
            attempt=attempt,
            stage=stage,
            status=status,
            message=message,
            duration_ms=duration_ms,
            details_json=json.dumps(details or {}),
        )
    )
    db.flush()


def _persist_invoices(db: Session, doc: Document, extracted: List[ExtractedInvoiceData]) -> None:
    # Clear old extracted invoices (for reprocessing)
    db.query(ExtractedInvoice).filter(ExtractedInvoice.document_id == doc.id).delete()
    db.flush()

    for data in extracted:
        inv = ExtractedInvoice(
            document_id=doc.id,
            page_number=data.page_number,
            invoice_number=data.invoice_number,
            invoice_date=data.invoice_date,
            supplier_name=data.supplier_name,
            customer_name=data.customer_name,
            subtotal=data.subtotal,
            tax=data.tax,
            total=data.total,
            currency=data.currency,
            raw_json=json.dumps(data.to_dict()),
            field_confidences_json=json.dumps(data.field_confidences),
            uncertain_fields_json=json.dumps(data.uncertain_fields),
            is_manually_corrected=False,
            needs_review=False,
        )
        db.add(inv)
        db.flush()

        for idx, li in enumerate(data.line_items, start=1):
            db.add(
                LineItem(
                    invoice_id=inv.id,
                    line_number=idx,
                    description=li.description,
                    quantity=li.quantity,
                    unit_price=li.unit_price,
                    amount=li.amount,
                )
            )
    db.flush()


def process_document_sync(document_id: str, job_id: Optional[str] = None, run_xverify: bool = True) -> dict:
    """
    Execute the complete processing pipeline synchronously inside a dedicated DB session.
    Stages: parsing/OCR -> AI extraction -> validation -> indexing -> cross-verification.
    """
    overall_start = time.perf_counter()
    db = SessionLocal()
    attempt = 1

    try:
        doc = db.query(Document).filter(Document.id == document_id).first()
        if not doc:
            return {"status": "missing", "document_id": document_id}

        job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first() if job_id else None
        if job:
            job.status = "running"
            job.attempts = (job.attempts or 0) + 1
            job.started_at = _utcnow()
            attempt = job.attempts

        doc.status = "processing"
        doc.stage = "parsing"
        doc.progress = 10
        doc.error_message = None
        db.commit()

        _log_history(db, doc.id, job_id, attempt, "parsing", "started", f"Processing started for '{doc.filename}'.")
        db.commit()

        file_path = Path(doc.stored_path)
        if not file_path.exists():
            raise FileNotFoundError(f"Stored file missing: {doc.filename}")

        # Clear previous pages on reprocess
        db.query(DocumentPage).filter(DocumentPage.document_id == doc.id).delete()
        db.flush()

        # ---------------- Stage 1: Parse / OCR ---------------- #
        t_stage = time.perf_counter()
        extracted_invoices: List[ExtractedInvoiceData] = []
        extraction_method = "heuristic_local"

        if doc.file_type == "pdf":
            from .pipeline.pdf_processor import process_pdf_file

            def _on_pdf_progress(done: int, total: int, src: str):
                pct = 10 + int((done / max(1, total)) * 45)
                doc.progress = min(55, pct)
                doc.stage = "ocr" if src == "ocr" else "extracting_text"
                db.commit()

            pdf_res = process_pdf_file(file_path, progress_callback=_on_pdf_progress)
            doc.page_count = pdf_res.page_count
            doc.sheet_count = 0
            doc.ocr_used = pdf_res.ocr_used
            doc.ocr_confidence = pdf_res.ocr_confidence
            doc.raw_text = pdf_res.full_text

            for pg in pdf_res.pages:
                db.add(
                    DocumentPage(
                        document_id=doc.id,
                        page_number=pg.page_number,
                        label=pg.label,
                        raw_text=pg.text,
                        extraction_source=pg.extraction_source,
                        confidence=pg.confidence,
                        char_count=len(pg.text),
                        width=pg.width,
                        height=pg.height,
                    )
                )
            db.commit()
            _log_history(
                db,
                doc.id,
                job_id,
                attempt,
                "ocr" if pdf_res.ocr_used else "extracting_text",
                "completed",
                f"Extracted {pdf_res.page_count} page(s) (OCR used: {pdf_res.ocr_used}).",
                duration_ms=int((time.perf_counter() - t_stage) * 1000),
                details={"page_count": pdf_res.page_count, "ocr_used": pdf_res.ocr_used, "ocr_confidence": pdf_res.ocr_confidence},
            )

        elif doc.file_type == "image":
            from .pipeline.ocr_processor import process_image_file

            doc.stage = "ocr"
            doc.progress = 20
            db.commit()
            ocr_pages = process_image_file(file_path)
            doc.page_count = len(ocr_pages)
            doc.sheet_count = 0
            doc.ocr_used = True
            confs = [p.confidence for p in ocr_pages]
            doc.ocr_confidence = round(sum(confs) / len(confs), 4) if confs else 0.0
            doc.raw_text = "\n\n--- FRAME BREAK ---\n\n".join(
                f"[{p.label} | ocr]\n{p.text}" for p in ocr_pages
            )
            for pg in ocr_pages:
                db.add(
                    DocumentPage(
                        document_id=doc.id,
                        page_number=pg.page_number,
                        label=pg.label,
                        raw_text=pg.text,
                        structured_json=json.dumps({"lines": pg.lines, "preprocessing": pg.preprocessing_applied}),
                        extraction_source="ocr",
                        confidence=pg.confidence,
                        char_count=len(pg.text),
                        width=pg.width,
                        height=pg.height,
                    )
                )
            db.commit()
            _log_history(
                db,
                doc.id,
                job_id,
                attempt,
                "ocr",
                "completed",
                f"OCR processed {len(ocr_pages)} image frame(s) (avg confidence: {doc.ocr_confidence:.1%}).",
                duration_ms=int((time.perf_counter() - t_stage) * 1000),
                details={"frames": len(ocr_pages), "ocr_confidence": doc.ocr_confidence},
            )

        elif doc.file_type in ("xlsx", "xls", "csv"):
            from .pipeline.spreadsheet_processor import process_spreadsheet_file, serialize_sheet_data

            doc.stage = "parsing_spreadsheet"
            doc.progress = 30
            db.commit()
            sheet_res = process_spreadsheet_file(file_path, doc.file_type)
            doc.sheet_count = sheet_res.sheet_count
            doc.page_count = sheet_res.sheet_count
            doc.ocr_used = False
            doc.ocr_confidence = None
            doc.raw_text = sheet_res.full_text

            for sh in sheet_res.sheets:
                db.add(
                    DocumentPage(
                        document_id=doc.id,
                        page_number=sh.sheet_index,
                        label=f"Sheet: {sh.sheet_name}",
                        raw_text=sh.raw_text,
                        structured_json=serialize_sheet_data(sh),
                        extraction_source=sh.extraction_source,
                        confidence=0.99,
                        char_count=len(sh.raw_text),
                    )
                )
            db.commit()
            _log_history(
                db,
                doc.id,
                job_id,
                attempt,
                "parsing_spreadsheet",
                "completed",
                f"Parsed {sheet_res.sheet_count} sheet(s) ({sum(s.row_count for s in sheet_res.sheets)} data rows).",
                duration_ms=int((time.perf_counter() - t_stage) * 1000),
            )

            # ---------------- Stage 2 (Spreadsheet): Structured Extraction ---------------- #
            t_ext = time.perf_counter()
            doc.stage = "ai_extraction"
            doc.progress = 62
            db.commit()
            extracted_invoices = extract_invoices_from_sheets(sheet_res.sheets, filename=doc.filename)
            extraction_method = extracted_invoices[0].extraction_method if extracted_invoices else "spreadsheet_structured"
            _log_history(
                db,
                doc.id,
                job_id,
                attempt,
                "ai_extraction",
                "completed",
                f"Extracted {len(extracted_invoices)} structured record(s) via {extraction_method}.",
                duration_ms=int((time.perf_counter() - t_ext) * 1000),
            )
        else:
            raise ValueError(f"Unsupported file type: {doc.file_type}")

        # ---------------- Stage 2 (PDF / Image): AI Information Extraction ---------------- #
        if doc.file_type in ("pdf", "image"):
            t_ext = time.perf_counter()
            doc.stage = "ai_extraction"
            doc.progress = 65
            db.commit()
            if not doc.raw_text.strip():
                raise ValueError("No readable text could be extracted from document (blank or severely corrupted).")

            inv_data = extract_invoice_from_text(
                doc.raw_text,
                filename=doc.filename,
                file_type=doc.file_type,
                ocr_confidence=doc.ocr_confidence,
            )
            extracted_invoices = [inv_data]
            extraction_method = inv_data.extraction_method
            _log_history(
                db,
                doc.id,
                job_id,
                attempt,
                "ai_extraction",
                "completed",
                f"Extracted structured invoice fields via {extraction_method} (uncertain fields: {len(inv_data.uncertain_fields)}).",
                duration_ms=int((time.perf_counter() - t_ext) * 1000),
                details={"method": extraction_method, "uncertain_fields": inv_data.uncertain_fields},
            )

        doc.extraction_method = extraction_method
        _persist_invoices(db, doc, extracted_invoices)
        db.commit()

        # ---------------- Stage 3: Validation ---------------- #
        t_val = time.perf_counter()
        doc.stage = "validating"
        doc.progress = 80
        db.commit()
        issues = validate_document(db, doc)
        db.commit()
        err_cnt = sum(1 for i in issues if i.severity == "error")
        warn_cnt = sum(1 for i in issues if i.severity == "warning")
        _log_history(
            db,
            doc.id,
            job_id,
            attempt,
            "validating",
            "completed",
            f"Validation complete: {err_cnt} error(s), {warn_cnt} warning(s). Needs review: {doc.needs_review}.",
            duration_ms=int((time.perf_counter() - t_val) * 1000),
        )

        # ---------------- Stage 4: Search & Vector Indexing ---------------- #
        t_idx = time.perf_counter()
        doc.stage = "indexing"
        doc.progress = 92
        db.commit()
        index_document(db, doc)
        db.commit()
        _log_history(
            db,
            doc.id,
            job_id,
            attempt,
            "indexing",
            "completed",
            "Updated FTS5 keyword index and semantic embeddings.",
            duration_ms=int((time.perf_counter() - t_idx) * 1000),
        )

        # ---------------- Stage 5: Cross-Verification ---------------- #
        if run_xverify:
            run_cross_verification(db)
            db.commit()

        total_ms = int((time.perf_counter() - overall_start) * 1000)
        doc.processing_time_ms = total_ms
        doc.stage = "completed"
        doc.progress = 100
        doc.status = "needs_review" if doc.needs_review else "completed"

        if job:
            job.status = "completed"
            job.completed_at = _utcnow()
            job.error_message = None

        _log_history(
            db,
            doc.id,
            job_id,
            attempt,
            "completed",
            "completed",
            f"Pipeline finished in {total_ms} ms with status '{doc.status}'.",
            duration_ms=total_ms,
        )
        db.commit()

        return {"status": doc.status, "document_id": doc.id, "processing_time_ms": total_ms}

    except Exception as exc:
        db.rollback()
        logger.exception("Processing failed for document %s", document_id)
        total_ms = int((time.perf_counter() - overall_start) * 1000)
        doc = db.query(Document).filter(Document.id == document_id).first()
        if doc:
            doc.status = "failed"
            doc.stage = "failed"
            doc.progress = 100
            doc.error_message = str(exc)
            doc.processing_time_ms = total_ms
            doc.needs_review = True
            _log_history(
                db,
                doc.id,
                job_id,
                attempt,
                "failed",
                "failed",
                str(exc),
                duration_ms=total_ms,
            )
        if job_id:
            job = db.query(BackgroundJob).filter(BackgroundJob.id == job_id).first()
            if job:
                job.status = "failed"
                job.error_message = str(exc)
                job.completed_at = _utcnow()
        db.commit()
        return {"status": "failed", "document_id": document_id, "error": str(exc)}
    finally:
        db.close()


class BackgroundJobQueue:
    """
    Thread-pool backed durable job queue (persisted in SQLite `background_jobs`).
    Cleanly abstracts enqueueing so swapping to Redis/BullMQ or Celery requires only
    replacing this class while keeping all API routes unchanged.
    """

    def __init__(self, max_workers: int = 4):
        self._max_workers = max_workers
        self._executor: Optional[ThreadPoolExecutor] = None
        self._lock = threading.Lock()

    def start(self) -> None:
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers, thread_name_prefix="doc-worker"
                )
        self.recover_pending_jobs()

    def stop(self) -> None:
        with self._lock:
            if self._executor is not None:
                self._executor.shutdown(wait=False)
                self._executor = None

    def recover_pending_jobs(self) -> int:
        """Re-queue jobs left in `queued` or `running` state after an unexpected restart."""
        db = SessionLocal()
        try:
            stale = (
                db.query(BackgroundJob)
                .filter(BackgroundJob.status.in_(["queued", "running"]))
                .all()
            )
            requeue = []
            for job in stale:
                if (job.attempts or 0) >= (job.max_attempts or 3):
                    job.status = "failed"
                    job.error_message = "Exceeded max processing attempts after unexpected restart."
                    job.completed_at = _utcnow()
                    doc = db.query(Document).filter(Document.id == job.document_id).first()
                    if doc:
                        doc.status = "failed"
                        doc.stage = "failed"
                        doc.progress = 100
                        doc.error_message = job.error_message
                        doc.needs_review = True
                else:
                    job.status = "queued"
                    requeue.append((job.document_id, job.id))
            db.commit()
            for doc_id, job_id in requeue:
                self._submit(doc_id, job_id)
            if requeue:
                logger.info("Recovered %d pending background job(s).", len(requeue))
            return len(requeue)
        finally:
            db.close()

    def enqueue(self, document_id: str, job_type: str = "process") -> BackgroundJob:
        db = SessionLocal()
        try:
            job = BackgroundJob(
                document_id=document_id,
                job_type=job_type,
                status="queued",
            )
            db.add(job)
            db.commit()
            db.refresh(job)
            job_id = job.id
        finally:
            db.close()

        self._submit(document_id, job_id)
        return job

    def _submit(self, document_id: str, job_id: str) -> None:
        with self._lock:
            if self._executor is None:
                self._executor = ThreadPoolExecutor(
                    max_workers=self._max_workers, thread_name_prefix="doc-worker"
                )
            self._executor.submit(process_document_sync, document_id, job_id, True)


job_queue = BackgroundJobQueue(max_workers=get_settings().WORKER_CONCURRENCY)
