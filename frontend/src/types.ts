export interface LineItem {
  id?: string;
  line_number: number;
  description: string | null;
  quantity: number | null;
  unit_price: number | null;
  amount: number | null;
}

export interface ExtractedInvoice {
  id: string;
  document_id: string;
  page_number: number;
  invoice_number: string | null;
  invoice_date: string | null;
  supplier_name: string | null;
  customer_name: string | null;
  subtotal: number | null;
  tax: number | null;
  total: number | null;
  currency: string | null;
  field_confidences: Record<string, number>;
  uncertain_fields: string[];
  line_items: LineItem[];
  is_manually_corrected: boolean;
  corrected_by: string | null;
  corrected_at: string | null;
  needs_review: boolean;
  raw_json: Record<string, unknown>;
}

export interface ValidationIssue {
  id: string;
  document_id: string;
  invoice_id: string | null;
  rule_code: string;
  severity: 'error' | 'warning' | 'info';
  field_name: string | null;
  message: string;
  details: Record<string, unknown>;
  resolved: boolean;
  created_at: string;
}

export interface DocumentPage {
  id: string;
  page_number: number;
  label: string;
  raw_text: string;
  structured_data: {
    sheet_name?: string;
    headers?: string[];
    row_count?: number;
    truncated?: boolean;
    rows?: Record<string, unknown>[];
    lines?: { text: string; confidence: number }[];
    preprocessing?: string[];
  } | null;
  extraction_source: string;
  confidence: number | null;
  char_count: number;
  width: number | null;
  height: number | null;
}

export interface ProcessingHistory {
  id: string;
  job_id: string | null;
  attempt: number;
  stage: string;
  status: string;
  message: string;
  duration_ms: number | null;
  details: Record<string, unknown>;
  created_at: string;
}

export interface CrossVerification {
  id: string;
  source_document_id: string;
  source_filename: string | null;
  source_file_type: string | null;
  target_document_id: string | null;
  target_filename: string | null;
  target_file_type: string | null;
  match_type: string;
  match_key: string;
  status: 'matched' | 'discrepancy' | 'missing_in_target';
  discrepancies: {
    field: string;
    source_value: unknown;
    target_value: unknown;
    delta: number | null;
    severity: string;
    message: string;
  }[];
  score: number;
  created_at: string;
}

export interface DocumentSummary {
  id: string;
  filename: string;
  file_type: string;
  mime_type: string;
  file_size: number;
  page_count: number;
  sheet_count: number;
  status: 'queued' | 'processing' | 'completed' | 'needs_review' | 'failed';
  stage: string;
  progress: number;
  error_message: string | null;
  ocr_used: boolean;
  ocr_confidence: number | null;
  extraction_method: string | null;
  needs_review: boolean;
  processing_time_ms: number | null;
  invoice_count: number;
  primary_invoice_number: string | null;
  primary_supplier: string | null;
  primary_date: string | null;
  primary_total: number | null;
  primary_currency: string | null;
  error_count: number;
  warning_count: number;
  created_at: string;
  updated_at: string;
}

export interface DocumentDetail extends DocumentSummary {
  sha256_hash: string;
  raw_text: string;
  pages: DocumentPage[];
  invoices: ExtractedInvoice[];
  validation_issues: ValidationIssue[];
  history: ProcessingHistory[];
  cross_verifications: CrossVerification[];
}

export interface DocumentStatus {
  id: string;
  filename: string;
  status: DocumentSummary['status'];
  stage: string;
  progress: number;
  error_message: string | null;
  needs_review: boolean;
  processing_time_ms: number | null;
  updated_at: string;
}

export interface DashboardStats {
  total_documents: number;
  total_pages: number;
  total_sheets: number;
  total_invoices_extracted: number;
  status_counts: Record<string, number>;
  file_type_counts: Record<string, number>;
  needs_review_count: number;
  failed_count: number;
  success_rate: number;
  failure_rate: number;
  avg_processing_time_ms: number;
  total_validation_errors: number;
  total_validation_warnings: number;
  cross_verification_counts: Record<string, number>;
  ocr_documents_count: number;
  recent_documents: DocumentSummary[];
}

export interface SearchResultItem {
  document: DocumentSummary;
  score: number;
  keyword_score: number;
  semantic_score: number;
  snippet: string;
  match_reason: string;
}

export interface SearchResponse {
  query: string;
  mode: string;
  total: int;
  took_ms: number;
  results: SearchResultItem[];
}

type int = number;

export interface HealthInfo {
  status: string;
  version: string;
  llm_provider: string;
  ocr: {
    rapidocr_available: boolean;
    tesseract_available: boolean;
    opencv_available: boolean;
    active_engine: string;
  };
  queue_backend: string;
  database_dialect: string;
}

export interface EvaluationReport {
  generated_at: string;
  dataset_summary: Record<string, unknown>;
  overall_metrics: {
    total_documents: number;
    valid_documents: number;
    corrupted_documents: number;
    document_success_rate: number;
    document_failure_rate: number;
    corrupted_detection_rate: number;
    overall_field_accuracy: number;
    avg_processing_time_ms: number;
    p50_processing_time_ms: number;
    p95_processing_time_ms: number;
    throughput_pages_per_sec?: number;
  };
  field_accuracy: Record<
    string,
    { correct: number; total: number; accuracy: number; null_correct?: number }
  >;
  by_file_type: Record<
    string,
    { count: number; avg_ms: number; success_rate: number; field_accuracy: number }
  >;
  validation_detection?: Record<string, unknown>;
  cross_verification_metrics?: Record<string, unknown>;
  scalability_benchmark?: Record<string, unknown>;
  per_document_results: {
    filename: string;
    category: string;
    status: string;
    processing_time_ms: number;
    field_accuracy: number | null;
    issues_found: string[];
    error?: string | null;
  }[];
}
