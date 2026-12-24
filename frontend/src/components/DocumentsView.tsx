import React, { useState } from 'react';
import {
  Eye,
  RefreshCw,
  ScanText,
  Search,
  Trash2,
} from 'lucide-react';
import type { DocumentSummary } from '../types';
import { FileTypeBadge, formatBytes, formatDate, formatMoney, StatusBadge } from './StatusBadge';

interface Props {
  documents: DocumentSummary[];
  onSelectDoc: (id: string) => void;
  onReprocess: (id: string) => void;
  onDelete: (id: string) => void;
  onReprocessFailed: () => void;
  onRefresh: () => void;
}

export function DocumentsView({
  documents,
  onSelectDoc,
  onReprocess,
  onDelete,
  onReprocessFailed,
  onRefresh,
}: Props) {
  const [filterText, setFilterText] = useState('');
  const [statusFilter, setStatusFilter] = useState('all');
  const [typeFilter, setTypeFilter] = useState('all');
  const [reviewOnly, setReviewOnly] = useState(false);

  const filtered = documents.filter((d) => {
    if (statusFilter !== 'all' && d.status !== statusFilter) return false;
    if (typeFilter !== 'all' && d.file_type !== typeFilter) return false;
    if (reviewOnly && !d.needs_review) return false;
    if (filterText.trim()) {
      const q = filterText.toLowerCase();
      const hay = `${d.filename} ${d.primary_invoice_number || ''} ${d.primary_supplier || ''}`.toLowerCase();
      if (!hay.includes(q)) return false;
    }
    return true;
  });

  const failedCount = documents.filter((d) => d.status === 'failed').length;

  return (
    <div className="space-y-5">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">Documents</h1>
          <p className="mt-1 text-sm text-slate-500">
            Showing {filtered.length} of {documents.length} ingested documents.
          </p>
        </div>
        <div className="flex gap-2">
          {failedCount > 0 && (
            <button
              onClick={onReprocessFailed}
              className="inline-flex items-center gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-700 hover:bg-rose-100"
            >
              <RefreshCw className="h-3.5 w-3.5" /> Reprocess Failed ({failedCount})
            </button>
          )}
          <button
            onClick={onRefresh}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Refresh
          </button>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm">
        <div className="relative min-w-[220px] flex-1">
          <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-slate-400" />
          <input
            value={filterText}
            onChange={(e) => setFilterText(e.target.value)}
            placeholder="Filter by filename, invoice #, or supplier..."
            className="w-full rounded-lg border border-slate-300 py-2 pl-9 pr-3 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
          />
        </div>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-indigo-500"
        >
          <option value="all">All statuses</option>
          <option value="completed">Completed</option>
          <option value="needs_review">Needs Review</option>
          <option value="processing">Processing</option>
          <option value="queued">Queued</option>
          <option value="failed">Failed</option>
        </select>
        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm outline-none focus:border-indigo-500"
        >
          <option value="all">All types</option>
          <option value="pdf">PDF</option>
          <option value="image">Image</option>
          <option value="xlsx">XLSX</option>
          <option value="xls">XLS</option>
          <option value="csv">CSV</option>
        </select>
        <label className="inline-flex cursor-pointer items-center gap-2 text-sm text-slate-700">
          <input
            type="checkbox"
            checked={reviewOnly}
            onChange={(e) => setReviewOnly(e.target.checked)}
            className="h-4 w-4 rounded border-slate-300 text-indigo-600 focus:ring-indigo-500"
          />
          Review flagged only
        </label>
      </div>

      {/* Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
            <thead className="bg-slate-50 text-xs font-medium uppercase tracking-wider text-slate-500">
              <tr>
                <th className="px-4 py-3">Document</th>
                <th className="px-3 py-3">Type</th>
                <th className="px-3 py-3">Invoice #</th>
                <th className="px-3 py-3">Supplier</th>
                <th className="px-3 py-3">Date</th>
                <th className="px-3 py-3 text-right">Total</th>
                <th className="px-3 py-3">Issues</th>
                <th className="px-3 py-3">Status</th>
                <th className="px-3 py-3 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={9} className="px-4 py-12 text-center text-sm text-slate-500">
                    No documents match your filters.
                  </td>
                </tr>
              ) : (
                filtered.map((doc) => (
                  <tr
                    key={doc.id}
                    className="transition hover:bg-slate-50"
                  >
                    <td className="max-w-[230px] px-4 py-3">
                      <button
                        onClick={() => onSelectDoc(doc.id)}
                        className="block max-w-full truncate text-left font-medium text-slate-900 hover:text-indigo-600"
                      >
                        {doc.filename}
                      </button>
                      <div className="mt-0.5 flex items-center gap-2 text-[11px] text-slate-400">
                        <span>{formatBytes(doc.file_size)}</span>
                        <span>· {doc.page_count} {doc.sheet_count > 0 ? 'sheet(s)' : 'pg'}</span>
                        {doc.ocr_used && (
                          <span className="inline-flex items-center gap-0.5 text-sky-600">
                            <ScanText className="h-3 w-3" /> OCR
                            {doc.ocr_confidence !== null ? ` ${Math.round(doc.ocr_confidence * 100)}%` : ''}
                          </span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      <FileTypeBadge type={doc.file_type} />
                    </td>
                    <td className="px-3 py-3 font-mono text-xs text-slate-700">
                      {doc.primary_invoice_number || '—'}
                      {doc.invoice_count > 1 && (
                        <span className="ml-1 rounded bg-slate-100 px-1.5 py-0.5 text-[10px] text-slate-600">
                          +{doc.invoice_count - 1}
                        </span>
                      )}
                    </td>
                    <td className="max-w-[160px] truncate px-3 py-3 text-slate-600">
                      {doc.primary_supplier || '—'}
                    </td>
                    <td className="px-3 py-3 font-mono text-xs text-slate-600">
                      {doc.primary_date || '—'}
                    </td>
                    <td className="px-3 py-3 text-right font-mono text-xs font-semibold text-slate-900 tabular-nums">
                      {formatMoney(doc.primary_total, doc.primary_currency)}
                    </td>
                    <td className="px-3 py-3">
                      <div className="flex gap-1.5 text-xs font-semibold tabular-nums">
                        {doc.error_count > 0 && (
                          <span className="rounded bg-rose-50 px-1.5 py-0.5 text-rose-700">
                            {doc.error_count}E
                          </span>
                        )}
                        {doc.warning_count > 0 && (
                          <span className="rounded bg-amber-50 px-1.5 py-0.5 text-amber-700">
                            {doc.warning_count}W
                          </span>
                        )}
                        {doc.error_count === 0 && doc.warning_count === 0 && (
                          <span className="text-emerald-600">OK</span>
                        )}
                      </div>
                    </td>
                    <td className="px-3 py-3">
                      <StatusBadge status={doc.status} />
                      <div className="mt-0.5 text-[10px] text-slate-400">
                        {formatDate(doc.created_at)}
                      </div>
                    </td>
                    <td className="px-3 py-3 text-right">
                      <div className="inline-flex items-center gap-1">
                        <button
                          onClick={() => onSelectDoc(doc.id)}
                          title="Inspect & Edit"
                          className="rounded p-1.5 text-slate-500 hover:bg-indigo-50 hover:text-indigo-600"
                        >
                          <Eye className="h-4 w-4" />
                        </button>
                        <button
                          onClick={() => onReprocess(doc.id)}
                          title="Reprocess"
                          className="rounded p-1.5 text-slate-500 hover:bg-amber-50 hover:text-amber-600"
                        >
                          <RefreshCw className="h-4 w-4" />
                        </button>
                        <button
                          onClick={() => onDelete(doc.id)}
                          title="Delete"
                          className="rounded p-1.5 text-slate-500 hover:bg-rose-50 hover:text-rose-600"
                        >
                          <Trash2 className="h-4 w-4" />
                        </button>
                      </div>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
