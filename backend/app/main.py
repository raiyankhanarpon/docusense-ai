"""FastAPI application entrypoint & REST API routes for DocuSense AI."""
from __future__ import annotations

import json
import logging
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import List, Optional

from fastapi import Depends, FastAPI, File, HTTPException, Query, UploadFile, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
from sqlalchemy import func
from sqlalchemy.orm import Session

from .config import BASE_DIR, get_settings
from .database import get_db, init_db
from .extraction.extractor import CORE_FIELDS, get_active_llm_provider
from .models import (
    CrossVerificationResult,
    Document,
    ExtractedInvoice,
    LineItem,
    ProcessingHistory,
    ValidationIssue,
)
from .pipeline.ocr_processor import get_ocr_engine_info
from .pipeline.security import (
    SecurityValidationError,
    build_storage_path,
    validate_upload_bytes,
)
from .schemas import (
    CrossVerificationSchema,
    DashboardStatsSchema,
    DocumentDetailSchema,
    DocumentStatusSchema,
    DocumentSummarySchema,
    ManualCorrectionRequest,
    SearchRequest,
    SearchResponse,
    SearchResultItem,
    UploadResponse,
    UploadResponseItem,
)
from .search.search_engine import index_document, remove_document_index, search_documents
from .serializers import (
    serialize_cross_verification,
    serialize_document_detail,
    serialize_document_summary,
)
from .validation.cross_verify import run_cross_verification
from .validation.validator import validate_document
from .worker import job_queue

logging.basicConfig(
    level=getattr(logging, get_settings().LOG_LEVEL.upper(), logging.INFO),
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    job_queue.start()
    logger.info("DocuSense AI backend started. LLM=%s OCR=%s", get_active_llm_provider(), get_ocr_engine_info()["active_engine"])
    yield
    job_queue.stop()


settings = get_settings()
app = FastAPI(
    title=settings.APP_NAME,
    version=settings.APP_VERSION,
    description="AI-Powered Document Intelligence System: multi-format ingestion, OCR, structured extraction, validation, PDF↔PDF & PDF↔Excel cross-verification, and hybrid semantic search.",
    lifespan=lifespan,
)

cors_origins = settings.cors_origins_list
app.add_middleware(
    CORSMiddleware,
    allow_origins=cors_origins,
    allow_credentials="*" not in cors_origins,
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.middleware("http")
async def add_security_headers(request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    if request.url.path.endswith("/file"):
        # Allow cross-origin inline PDF preview from explicitly configured frontends (e.g. Vercel).
        if "*" in cors_origins:
            response.headers["Content-Security-Policy"] = "frame-ancestors *"
        else:
            allowed = " ".join(["'self'", *cors_origins])
            response.headers["Content-Security-Policy"] = f"frame-ancestors {allowed}"
    else:
        response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


# ---------------------------- Health & Dashboard ---------------------------- #

@app.get("/api/health", tags=["System"])
def health_check():
    return {
        "status": "ok",
        "version": settings.APP_VERSION,
        "llm_provider": get_active_llm_provider(),
        "ocr": get_ocr_engine_info(),
        "worker_concurrency": settings.WORKER_CONCURRENCY,
        "queue_backend": "sqlite-threadpool" if not settings.REDIS_URL else "redis-configured",
        "database_dialect": "sqlite" if settings.DATABASE_URL.startswith("sqlite") else "postgresql",
    }


@app.get("/api/stats", response_model=DashboardStatsSchema, tags=["System"])
def get_dashboard_stats(db: Session = Depends(get_db)):
    docs = db.query(Document).order_by(Document.created_at.desc()).all()
    total = len(docs)
    status_counts: dict[str, int] = {}
    file_type_counts: dict[str, int] = {}
    total_pages = 0
    total_sheets = 0
    ocr_docs = 0
    needs_review_count = 0
    failed_count = 0
    times: List[int] = []

    for d in docs:
        status_counts[d.status] = status_counts.get(d.status, 0) + 1
        file_type_counts[d.file_type] = file_type_counts.get(d.file_type, 0) + 1
        total_pages += d.page_count or 0
        total_sheets += d.sheet_count or 0
        if d.ocr_used:
            ocr_docs += 1
        if d.needs_review:
            needs_review_count += 1
        if d.status == "failed":
            failed_count += 1
        if d.processing_time_ms is not None:
            times.append(d.processing_time_ms)

    terminal = sum(1 for d in docs if d.status in ("completed", "needs_review", "failed"))
    succeeded = sum(1 for d in docs if d.status in ("completed", "needs_review"))
    success_rate = round((succeeded / terminal) * 100, 1) if terminal else 100.0
    failure_rate = round((failed_count / terminal) * 100, 1) if terminal else 0.0
    avg_time = round(sum(times) / len(times), 1) if times else 0.0

    total_inv = db.query(func.count(ExtractedInvoice.id)).scalar() or 0
    total_errs = db.query(func.count(ValidationIssue.id)).filter(ValidationIssue.severity == "error").scalar() or 0
    total_warns = db.query(func.count(ValidationIssue.id)).filter(ValidationIssue.severity == "warning").scalar() or 0

    cv_rows = db.query(CrossVerificationResult.status, func.count(CrossVerificationResult.id)).group_by(CrossVerificationResult.status).all()
    cv_counts = {st: cnt for st, cnt in cv_rows}

    return DashboardStatsSchema(
        total_documents=total,
        total_pages=total_pages,
        total_sheets=total_sheets,
        total_invoices_extracted=total_inv,
        status_counts=status_counts,
        file_type_counts=file_type_counts,
        needs_review_count=needs_review_count,
        failed_count=failed_count,
        success_rate=success_rate,
        failure_rate=failure_rate,
        avg_processing_time_ms=avg_time,
        total_validation_errors=total_errs,
        total_validation_warnings=total_warns,
        cross_verification_counts=cv_counts,
        ocr_documents_count=ocr_docs,
        recent_documents=[serialize_document_summary(d) for d in docs[:8]],
    )


# ---------------------------- Upload & Document CRUD ---------------------------- #

@app.post(
    "/api/documents/upload",
    response_model=UploadResponse,
    status_code=status.HTTP_202_ACCEPTED,
    tags=["Documents"],
)
async def upload_documents(
    files: List[UploadFile] = File(...),
    db: Session = Depends(get_db),
):
    if not files:
        raise HTTPException(status_code=400, detail="No files provided.")

    accepted: List[UploadResponseItem] = []
    rejected: List[dict[str, str]] = []

    for f in files:
        raw_name = f.filename or "unnamed"
        try:
            data = await f.read()
            meta, corruption_warning = validate_upload_bytes(raw_name, data, f.content_type)
        except SecurityValidationError as exc:
            rejected.append({"filename": raw_name, "error": str(exc)})
            continue
        except Exception as exc:
            rejected.append({"filename": raw_name, "error": f"Failed reading upload: {exc}"})
            continue

        # Check if exact same hash already exists (still allow upload so duplicate validation triggers)
        existing = db.query(Document).filter(Document.sha256_hash == meta.sha256_hash).first()

        dest = build_storage_path(meta.safe_filename)
        dest.write_bytes(data)

        doc = Document(
            filename=meta.original_filename,
            stored_path=str(dest),
            sha256_hash=meta.sha256_hash,
            file_type=meta.file_type,
            mime_type=meta.mime_type,
            file_size=meta.file_size,
            status="queued",
            stage="queued",
            progress=0,
        )
        db.add(doc)
        db.commit()
        db.refresh(doc)

        if corruption_warning:
            db.add(
                ProcessingHistory(
                    document_id=doc.id,
                    attempt=1,
                    stage="ingestion",
                    status="info",
                    message=f"Upload warning: {corruption_warning}",
                )
            )
            db.commit()

        job = job_queue.enqueue(doc.id, job_type="process")
        accepted.append(
            UploadResponseItem(
                document_id=doc.id,
                job_id=job.id,
                filename=doc.filename,
                status="queued",
                duplicate_of=existing.id if existing else None,
                error=corruption_warning,
            )
        )

    if not accepted and rejected:
        return JSONResponse(
            status_code=400,
            content={"accepted": [], "rejected": rejected, "detail": "All uploaded files were rejected."},
        )

    return UploadResponse(accepted=accepted, rejected=rejected)


@app.get("/api/documents", response_model=List[DocumentSummarySchema], tags=["Documents"])
def list_documents(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    file_type: Optional[str] = Query(default=None),
    needs_review: Optional[bool] = Query(default=None),
    q: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
):
    query = db.query(Document)
    if status_filter:
        query = query.filter(Document.status == status_filter.lower())
    if file_type:
        query = query.filter(Document.file_type == file_type.lower())
    if needs_review is not None:
        query = query.filter(Document.needs_review == needs_review)
    if q:
        like = f"%{q.strip()}%"
        query = query.filter(Document.filename.ilike(like) | Document.raw_text.ilike(like))

    docs = query.order_by(Document.created_at.desc()).offset(offset).limit(limit).all()
    return [serialize_document_summary(d) for d in docs]


@app.get("/api/documents/{document_id}", response_model=DocumentDetailSchema, tags=["Documents"])
def get_document_detail(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    return serialize_document_detail(db, doc)


@app.get("/api/documents/{document_id}/status", response_model=DocumentStatusSchema, tags=["Documents"])
def get_document_status(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")
    return DocumentStatusSchema(
        id=doc.id,
        filename=doc.filename,
        status=doc.status,
        stage=doc.stage,
        progress=doc.progress,
        error_message=doc.error_message,
        needs_review=doc.needs_review,
        processing_time_ms=doc.processing_time_ms,
        updated_at=doc.updated_at,
    )


@app.get("/api/documents/{document_id}/file", tags=["Documents"])
def download_document_file(
    document_id: str,
    download: bool = Query(default=False),
    db: Session = Depends(get_db),
):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    path = Path(doc.stored_path).resolve()
    storage_root = settings.storage_path.resolve()
    if storage_root not in path.parents or not path.exists():
        raise HTTPException(status_code=404, detail="Stored file not available.")

    disposition = "attachment" if download else "inline"
    return FileResponse(
        path=str(path),
        media_type=doc.mime_type,
        filename=doc.filename,
        headers={"Content-Disposition": f'{disposition}; filename="{doc.filename}"'},
    )


@app.delete("/api/documents/{document_id}", tags=["Documents"])
def delete_document(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    # Remove stored file safely
    try:
        path = Path(doc.stored_path).resolve()
        if settings.storage_path.resolve() in path.parents and path.exists():
            path.unlink()
    except OSError:
        pass

    remove_document_index(db, doc.id)
    db.delete(doc)
    db.commit()
    return {"deleted": True, "document_id": document_id}


# ---------------------------- Manual Correction & Reprocessing ---------------------------- #

@app.patch("/api/documents/{document_id}/extraction", response_model=DocumentDetailSchema, tags=["Documents"])
def correct_extraction(
    document_id: str,
    payload: ManualCorrectionRequest,
    db: Session = Depends(get_db),
):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    inv: Optional[ExtractedInvoice] = None
    if payload.invoice_id:
        inv = (
            db.query(ExtractedInvoice)
            .filter(ExtractedInvoice.id == payload.invoice_id, ExtractedInvoice.document_id == doc.id)
            .first()
        )
    elif doc.invoices:
        inv = doc.invoices[0]
    else:
        # Allow reviewer to manually enter data on a document where extraction returned nothing
        inv = ExtractedInvoice(document_id=doc.id, page_number=1)
        db.add(inv)
        db.flush()

    if not inv:
        raise HTTPException(status_code=404, detail="Invoice record not found for document.")

    changed_fields = []
    for field_name in CORE_FIELDS:
        new_val = getattr(payload, field_name)
        old_val = getattr(inv, field_name)
        if field_name in payload.model_fields_set and new_val != old_val:
            setattr(inv, field_name, new_val)
            changed_fields.append({"field": field_name, "old": old_val, "new": new_val})

    if payload.line_items is not None:
        db.query(LineItem).filter(LineItem.invoice_id == inv.id).delete()
        db.flush()
        for idx, li in enumerate(payload.line_items, start=1):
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
        changed_fields.append({"field": "line_items", "count": len(payload.line_items)})

    # Boost confidence to 1.0 for reviewer-confirmed fields
    confs = {}
    for f in CORE_FIELDS:
        confs[f] = 1.0 if getattr(inv, f) is not None else 0.0
    inv.field_confidences_json = json.dumps(confs)
    inv.uncertain_fields_json = json.dumps([f for f in CORE_FIELDS if getattr(inv, f) is None])
    inv.is_manually_corrected = True
    inv.corrected_by = payload.corrected_by or "reviewer"
    inv.corrected_at = datetime.now(timezone.utc)
    inv.raw_json = json.dumps(
        {
            "invoice_number": inv.invoice_number,
            "invoice_date": inv.invoice_date,
            "supplier_name": inv.supplier_name,
            "customer_name": inv.customer_name,
            "subtotal": inv.subtotal,
            "tax": inv.tax,
            "total": inv.total,
            "currency": inv.currency,
            "line_items": [
                {
                    "description": li.description,
                    "quantity": li.quantity,
                    "unit_price": li.unit_price,
                    "amount": li.amount,
                }
                for li in inv.line_items
            ],
        }
    )

    if doc.status == "failed":
        doc.status = "completed"
        doc.error_message = None

    db.flush()
    db.refresh(doc)

    # Re-run validation, update search indexes, and refresh cross-verification
    validate_document(db, doc)
    index_document(db, doc)
    run_cross_verification(db)

    db.add(
        ProcessingHistory(
            document_id=doc.id,
            attempt=1,
            stage="manual_correction",
            status="completed",
            message=f"Manual correction saved by {inv.corrected_by} ({len(changed_fields)} change(s)). Re-validated & re-indexed.",
            details_json=json.dumps({"changes": changed_fields, "notes": payload.notes}),
        )
    )
    db.commit()
    db.refresh(doc)
    return serialize_document_detail(db, doc)


@app.post("/api/documents/{document_id}/reprocess", status_code=status.HTTP_202_ACCEPTED, tags=["Documents"])
def reprocess_document(document_id: str, db: Session = Depends(get_db)):
    doc = db.query(Document).filter(Document.id == document_id).first()
    if not doc:
        raise HTTPException(status_code=404, detail="Document not found.")

    doc.status = "queued"
    doc.stage = "queued"
    doc.progress = 0
    doc.error_message = None
    db.commit()

    job = job_queue.enqueue(doc.id, job_type="reprocess")
    return {"document_id": doc.id, "job_id": job.id, "status": "queued"}


@app.post("/api/documents/reprocess-failed", status_code=status.HTTP_202_ACCEPTED, tags=["Documents"])
def reprocess_all_failed(db: Session = Depends(get_db)):
    failed_docs = db.query(Document).filter(Document.status == "failed").all()
    queued = []
    for doc in failed_docs:
        doc.status = "queued"
        doc.stage = "queued"
        doc.progress = 0
        doc.error_message = None
        db.commit()
        job = job_queue.enqueue(doc.id, job_type="reprocess")
        queued.append({"document_id": doc.id, "job_id": job.id, "filename": doc.filename})
    return {"requeued_count": len(queued), "jobs": queued}


# ---------------------------- Search ---------------------------- #

@app.post("/api/search", response_model=SearchResponse, tags=["Search"])
def search_post(payload: SearchRequest, db: Session = Depends(get_db)):
    raw_results, took_ms = search_documents(
        db=db,
        query=payload.query,
        mode=payload.mode,
        file_type=payload.file_type,
        status=payload.status,
        supplier=payload.supplier,
        currency=payload.currency,
        date_from=payload.date_from,
        date_to=payload.date_to,
        min_total=payload.min_total,
        max_total=payload.max_total,
        needs_review=payload.needs_review,
        limit=payload.limit,
    )
    return SearchResponse(
        query=payload.query,
        mode=payload.mode,
        total=len(raw_results),
        took_ms=took_ms,
        results=[
            SearchResultItem(
                document=serialize_document_summary(item["document"]),
                score=item["score"],
                keyword_score=item["keyword_score"],
                semantic_score=item["semantic_score"],
                snippet=item["snippet"],
                match_reason=item["match_reason"],
            )
            for item in raw_results
        ],
    )


@app.get("/api/search", response_model=SearchResponse, tags=["Search"])
def search_get(
    q: str = Query(default=""),
    mode: str = Query(default="hybrid"),
    file_type: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    supplier: Optional[str] = Query(default=None),
    currency: Optional[str] = Query(default=None),
    needs_review: Optional[bool] = Query(default=None),
    limit: int = Query(default=30, ge=1, le=200),
    db: Session = Depends(get_db),
):
    return search_post(
        SearchRequest(
            query=q,
            mode=mode,
            file_type=file_type,
            status=status_filter,
            supplier=supplier,
            currency=currency,
            needs_review=needs_review,
            limit=limit,
        ),
        db=db,
    )


# ---------------------------- Cross-Verification ---------------------------- #

@app.post("/api/cross-verify/run", response_model=List[CrossVerificationSchema], tags=["Cross-Verification"])
def trigger_cross_verify(db: Session = Depends(get_db)):
    results = run_cross_verification(db)
    db.commit()
    doc_ids = set()
    for r in results:
        doc_ids.add(r.source_document_id)
        if r.target_document_id:
            doc_ids.add(r.target_document_id)
    doc_map = {d.id: d for d in db.query(Document).filter(Document.id.in_(doc_ids)).all()} if doc_ids else {}
    return [serialize_cross_verification(r, doc_map) for r in results]


@app.get("/api/cross-verify", response_model=List[CrossVerificationSchema], tags=["Cross-Verification"])
def list_cross_verifications(
    match_type: Optional[str] = Query(default=None),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    db: Session = Depends(get_db),
):
    q = db.query(CrossVerificationResult)
    if match_type:
        q = q.filter(CrossVerificationResult.match_type == match_type.lower())
    if status_filter:
        q = q.filter(CrossVerificationResult.status == status_filter.lower())
    results = q.order_by(CrossVerificationResult.created_at.desc()).all()
    doc_ids = set()
    for r in results:
        doc_ids.add(r.source_document_id)
        if r.target_document_id:
            doc_ids.add(r.target_document_id)
    doc_map = {d.id: d for d in db.query(Document).filter(Document.id.in_(doc_ids)).all()} if doc_ids else {}
    return [serialize_cross_verification(r, doc_map) for r in results]


# ---------------------------- Evaluation Report ---------------------------- #

@app.get("/api/evaluation/latest", tags=["Evaluation"])
def get_latest_evaluation():
    candidates = [
        BASE_DIR.parent / "evaluation" / "report.json",
        BASE_DIR / "evaluation" / "report.json",
    ]
    report_path = next((p for p in candidates if p.exists()), None)
    if report_path is None:
        raise HTTPException(
            status_code=404,
            detail="Evaluation report not generated yet. Run evaluation/run_evaluation.py.",
        )
    return json.loads(report_path.read_text(encoding="utf-8"))
