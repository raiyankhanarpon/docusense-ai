"""Pydantic request/response schemas."""
from __future__ import annotations

from datetime import datetime
from typing import Any, Dict, List, Optional

from pydantic import BaseModel, ConfigDict, Field


class LineItemSchema(BaseModel):
    id: Optional[str] = None
    line_number: int = 1
    description: Optional[str] = None
    quantity: Optional[float] = None
    unit_price: Optional[float] = None
    amount: Optional[float] = None

    model_config = ConfigDict(from_attributes=True)


class ExtractedInvoiceSchema(BaseModel):
    id: str
    document_id: str
    page_number: int = 1
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    field_confidences: Dict[str, float] = Field(default_factory=dict)
    uncertain_fields: List[str] = Field(default_factory=list)
    line_items: List[LineItemSchema] = Field(default_factory=list)
    is_manually_corrected: bool = False
    corrected_by: Optional[str] = None
    corrected_at: Optional[datetime] = None
    needs_review: bool = False
    raw_json: Dict[str, Any] = Field(default_factory=dict)


class ManualCorrectionRequest(BaseModel):
    invoice_id: Optional[str] = None
    invoice_number: Optional[str] = None
    invoice_date: Optional[str] = None
    supplier_name: Optional[str] = None
    customer_name: Optional[str] = None
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    total: Optional[float] = None
    currency: Optional[str] = None
    line_items: Optional[List[LineItemSchema]] = None
    corrected_by: Optional[str] = "reviewer"
    notes: Optional[str] = None


class ValidationIssueSchema(BaseModel):
    id: str
    document_id: str
    invoice_id: Optional[str] = None
    rule_code: str
    severity: str
    field_name: Optional[str] = None
    message: str
    details: Dict[str, Any] = Field(default_factory=dict)
    resolved: bool = False
    created_at: datetime


class DocumentPageSchema(BaseModel):
    id: str
    page_number: int
    label: str
    raw_text: str
    structured_data: Optional[Any] = None
    extraction_source: str
    confidence: Optional[float] = None
    char_count: int
    width: Optional[int] = None
    height: Optional[int] = None


class ProcessingHistorySchema(BaseModel):
    id: str
    job_id: Optional[str] = None
    attempt: int
    stage: str
    status: str
    message: str
    duration_ms: Optional[int] = None
    details: Dict[str, Any] = Field(default_factory=dict)
    created_at: datetime


class CrossVerificationSchema(BaseModel):
    id: str
    source_document_id: str
    source_filename: Optional[str] = None
    source_file_type: Optional[str] = None
    target_document_id: Optional[str] = None
    target_filename: Optional[str] = None
    target_file_type: Optional[str] = None
    match_type: str
    match_key: str
    status: str
    discrepancies: List[Dict[str, Any]] = Field(default_factory=list)
    score: float
    created_at: datetime


class DocumentSummarySchema(BaseModel):
    id: str
    filename: str
    file_type: str
    mime_type: str
    file_size: int
    page_count: int
    sheet_count: int
    status: str
    stage: str
    progress: int
    error_message: Optional[str] = None
    ocr_used: bool
    ocr_confidence: Optional[float] = None
    extraction_method: Optional[str] = None
    needs_review: bool
    processing_time_ms: Optional[int] = None
    invoice_count: int = 0
    primary_invoice_number: Optional[str] = None
    primary_supplier: Optional[str] = None
    primary_date: Optional[str] = None
    primary_total: Optional[float] = None
    primary_currency: Optional[str] = None
    error_count: int = 0
    warning_count: int = 0
    created_at: datetime
    updated_at: datetime


class DocumentDetailSchema(DocumentSummarySchema):
    sha256_hash: str
    raw_text: str
    pages: List[DocumentPageSchema] = Field(default_factory=list)
    invoices: List[ExtractedInvoiceSchema] = Field(default_factory=list)
    validation_issues: List[ValidationIssueSchema] = Field(default_factory=list)
    history: List[ProcessingHistorySchema] = Field(default_factory=list)
    cross_verifications: List[CrossVerificationSchema] = Field(default_factory=list)


class DocumentStatusSchema(BaseModel):
    id: str
    filename: str
    status: str
    stage: str
    progress: int
    error_message: Optional[str] = None
    needs_review: bool
    processing_time_ms: Optional[int] = None
    updated_at: datetime


class UploadResponseItem(BaseModel):
    document_id: str
    job_id: str
    filename: str
    status: str
    duplicate_of: Optional[str] = None
    error: Optional[str] = None


class UploadResponse(BaseModel):
    accepted: List[UploadResponseItem]
    rejected: List[Dict[str, str]] = Field(default_factory=list)


class SearchRequest(BaseModel):
    query: str = ""
    mode: str = "hybrid"  # keyword | semantic | hybrid
    file_type: Optional[str] = None
    status: Optional[str] = None
    supplier: Optional[str] = None
    currency: Optional[str] = None
    date_from: Optional[str] = None
    date_to: Optional[str] = None
    min_total: Optional[float] = None
    max_total: Optional[float] = None
    needs_review: Optional[bool] = None
    limit: int = Field(default=30, ge=1, le=200)


class SearchResultItem(BaseModel):
    document: DocumentSummarySchema
    score: float
    keyword_score: float = 0.0
    semantic_score: float = 0.0
    snippet: str = ""
    match_reason: str = ""


class SearchResponse(BaseModel):
    query: str
    mode: str
    total: int
    took_ms: int
    results: List[SearchResultItem]


class DashboardStatsSchema(BaseModel):
    total_documents: int
    total_pages: int
    total_sheets: int
    total_invoices_extracted: int
    status_counts: Dict[str, int]
    file_type_counts: Dict[str, int]
    needs_review_count: int
    failed_count: int
    success_rate: float
    failure_rate: float
    avg_processing_time_ms: float
    total_validation_errors: int
    total_validation_warnings: int
    cross_verification_counts: Dict[str, int]
    ocr_documents_count: int
    recent_documents: List[DocumentSummarySchema]
