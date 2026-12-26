import type {
  CrossVerification,
  DashboardStats,
  DocumentDetail,
  DocumentStatus,
  DocumentSummary,
  EvaluationReport,
  HealthInfo,
  LineItem,
  SearchResponse,
} from './types';

const RAW_API_URL = (import.meta.env.VITE_API_URL as string | undefined)?.trim();
const API_BASE = RAW_API_URL
  ? `${RAW_API_URL.replace(/\/+$/, '').replace(/\/api$/, '')}/api`
  : '/api';

export class ApiError extends Error {
  status: number;
  constructor(message: string, status: number) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API_BASE}${path}`, init);
  if (!res.ok) {
    let msg = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      msg = body.detail || body.error || msg;
    } catch {
      // ignore parse errors
    }
    throw new ApiError(msg, res.status);
  }
  return res.json() as Promise<T>;
}

export const api = {
  health: () => request<HealthInfo>('/health'),

  stats: () => request<DashboardStats>('/stats'),

  uploadFiles: async (files: File[]) => {
    const form = new FormData();
    files.forEach((f) => form.append('files', f));
    return request<{
      accepted: {
        document_id: string;
        job_id: string;
        filename: string;
        status: string;
        duplicate_of: string | null;
        error: string | null;
      }[];
      rejected: { filename: string; error: string }[];
    }>('/documents/upload', { method: 'POST', body: form });
  },

  listDocuments: (params?: {
    status?: string;
    file_type?: string;
    needs_review?: boolean;
    q?: string;
  }) => {
    const sp = new URLSearchParams();
    if (params?.status) sp.set('status', params.status);
    if (params?.file_type) sp.set('file_type', params.file_type);
    if (params?.needs_review !== undefined)
      sp.set('needs_review', String(params.needs_review));
    if (params?.q) sp.set('q', params.q);
    const qs = sp.toString();
    return request<DocumentSummary[]>(`/documents${qs ? `?${qs}` : ''}`);
  },

  getDocument: (id: string) => request<DocumentDetail>(`/documents/${id}`),

  getDocumentStatus: (id: string) =>
    request<DocumentStatus>(`/documents/${id}/status`),

  getDocumentFileUrl: (id: string, download = false) =>
    `${API_BASE}/documents/${id}/file${download ? '?download=true' : ''}`,

  deleteDocument: (id: string) =>
    request<{ deleted: boolean }>(`/documents/${id}`, { method: 'DELETE' }),

  correctExtraction: (
    id: string,
    payload: {
      invoice_id?: string;
      invoice_number?: string | null;
      invoice_date?: string | null;
      supplier_name?: string | null;
      customer_name?: string | null;
      subtotal?: number | null;
      tax?: number | null;
      total?: number | null;
      currency?: string | null;
      line_items?: LineItem[];
      corrected_by?: string;
      notes?: string;
    }
  ) =>
    request<DocumentDetail>(`/documents/${id}/extraction`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  reprocessDocument: (id: string) =>
    request<{ document_id: string; job_id: string; status: string }>(
      `/documents/${id}/reprocess`,
      { method: 'POST' }
    ),

  reprocessAllFailed: () =>
    request<{ requeued_count: number }>('/documents/reprocess-failed', {
      method: 'POST',
    }),

  search: (payload: {
    query: string;
    mode: 'keyword' | 'semantic' | 'hybrid';
    file_type?: string;
    status?: string;
    supplier?: string;
    currency?: string;
    date_from?: string;
    date_to?: string;
    min_total?: number;
    max_total?: number;
    needs_review?: boolean;
    limit?: number;
  }) =>
    request<SearchResponse>('/search', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    }),

  runCrossVerify: () =>
    request<CrossVerification[]>('/cross-verify/run', { method: 'POST' }),

  listCrossVerify: (params?: { match_type?: string; status?: string }) => {
    const sp = new URLSearchParams();
    if (params?.match_type) sp.set('match_type', params.match_type);
    if (params?.status) sp.set('status', params.status);
    const qs = sp.toString();
    return request<CrossVerification[]>(`/cross-verify${qs ? `?${qs}` : ''}`);
  },

  latestEvaluation: () => request<EvaluationReport>('/evaluation/latest'),
};
