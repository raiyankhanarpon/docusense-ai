import React from 'react';
import {
  AlertTriangle,
  ArrowRight,
  CheckCircle2,
  Clock,
  FileStack,
  GitCompareArrows,
  RefreshCw,
  ScanText,
  Upload,
  XCircle,
} from 'lucide-react';
import type { DashboardStats, HealthInfo } from '../types';
import { FileTypeBadge, formatDate, formatMoney, StatusBadge } from './StatusBadge';

interface Props {
  stats: DashboardStats | null;
  health: HealthInfo | null;
  onNavigate: (tab: string) => void;
  onSelectDoc: (id: string) => void;
  onReprocessFailed: () => void;
  onRunCrossVerify: () => void;
}

export function DashboardView({
  stats,
  health,
  onNavigate,
  onSelectDoc,
  onReprocessFailed,
  onRunCrossVerify,
}: Props) {
  if (!stats) {
    return (
      <div className="flex h-64 items-center justify-center text-sm text-slate-500">
        Loading dashboard metrics...
      </div>
    );
  }

  const kpis = [
    {
      label: 'Total Documents',
      value: stats.total_documents,
      sub: `${stats.total_pages} pages · ${stats.total_sheets} sheets`,
      icon: FileStack,
      accent: 'text-indigo-600 bg-indigo-50',
    },
    {
      label: 'Success Rate',
      value: `${stats.success_rate}%`,
      sub: `${stats.failure_rate}% failure rate`,
      icon: CheckCircle2,
      accent: 'text-emerald-600 bg-emerald-50',
    },
    {
      label: 'Needs Manual Review',
      value: stats.needs_review_count,
      sub: `${stats.total_validation_errors} errors · ${stats.total_validation_warnings} warnings`,
      icon: AlertTriangle,
      accent: 'text-amber-600 bg-amber-50',
    },
    {
      label: 'Avg Processing Time',
      value: `${Math.round(stats.avg_processing_time_ms)} ms`,
      sub: `${stats.ocr_documents_count} OCR processed`,
      icon: Clock,
      accent: 'text-sky-600 bg-sky-50',
    },
  ];

  const totalDocs = Math.max(1, stats.total_documents);
  const statusBars = [
    { key: 'completed', label: 'Completed', color: 'bg-emerald-500' },
    { key: 'needs_review', label: 'Needs Review', color: 'bg-amber-500' },
    { key: 'processing', label: 'Processing', color: 'bg-indigo-500' },
    { key: 'queued', label: 'Queued', color: 'bg-slate-400' },
    { key: 'failed', label: 'Failed', color: 'bg-rose-500' },
  ];

  return (
    <div className="space-y-6">
      {/* Header banner */}
      <div className="flex flex-col justify-between gap-4 rounded-xl border border-slate-200 bg-white p-6 shadow-sm sm:flex-row sm:items-center">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">
            Document Intelligence Overview
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Automated ingestion, OCR, structured extraction, validation, and PDF↔PDF / PDF↔Excel reconciliation.
          </p>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={() => onNavigate('upload')}
            className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:bg-indigo-700"
          >
            <Upload className="h-4 w-4" />
            Upload Documents
          </button>
          <button
            onClick={onRunCrossVerify}
            className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-sm font-medium text-slate-700 transition hover:bg-slate-50"
          >
            <GitCompareArrows className="h-4 w-4" />
            Cross-Verify
          </button>
          {stats.failed_count > 0 && (
            <button
              onClick={onReprocessFailed}
              className="inline-flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3.5 py-2 text-sm font-medium text-rose-700 transition hover:bg-rose-100"
            >
              <RefreshCw className="h-4 w-4" />
              Reprocess Failed ({stats.failed_count})
            </button>
          )}
        </div>
      </div>

      {/* KPI cards */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {kpis.map((k) => {
          const Icon = k.icon;
          return (
            <div
              key={k.label}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
            >
              <div className="flex items-start justify-between">
                <div>
                  <p className="text-xs font-medium uppercase tracking-wider text-slate-500">
                    {k.label}
                  </p>
                  <p className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
                    {k.value}
                  </p>
                  <p className="mt-1 text-xs text-slate-500">{k.sub}</p>
                </div>
                <div className={`rounded-lg p-2.5 ${k.accent}`}>
                  <Icon className="h-5 w-5" />
                </div>
              </div>
            </div>
          );
        })}
      </div>

      {/* Status distribution & Cross-verification summary */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-3">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm lg:col-span-2">
          <h2 className="text-sm font-semibold text-slate-900">Processing Status Breakdown</h2>
          <div className="mt-4 space-y-3">
            {statusBars.map((b) => {
              const count = stats.status_counts[b.key] || 0;
              const pct = Math.round((count / totalDocs) * 100);
              return (
                <div key={b.key} className="space-y-1">
                  <div className="flex justify-between text-xs">
                    <span className="font-medium text-slate-700">{b.label}</span>
                    <span className="font-mono text-slate-500 tabular-nums">
                      {count} ({pct}%)
                    </span>
                  </div>
                  <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                    <div
                      className={`h-full rounded-full transition-all duration-300 ${b.color}`}
                      style={{ width: `${pct}%` }}
                    />
                  </div>
                </div>
              );
            })}
          </div>

          <div className="mt-5 flex flex-wrap gap-3 border-t border-slate-100 pt-4">
            {Object.entries(stats.file_type_counts).map(([ft, cnt]) => (
              <div
                key={ft}
                className="inline-flex items-center gap-2 rounded-lg bg-slate-50 px-3 py-1.5 text-xs"
              >
                <FileTypeBadge type={ft} />
                <span className="font-semibold text-slate-800 tabular-nums">{cnt}</span>
              </div>
            ))}
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-900">Cross-Verification & Engine</h2>
          <div className="mt-4 space-y-2.5 text-sm">
            <div className="flex items-center justify-between rounded-lg bg-emerald-50 px-3 py-2">
              <span className="text-emerald-800">Matched pairs</span>
              <span className="font-mono font-semibold text-emerald-900 tabular-nums">
                {stats.cross_verification_counts.matched || 0}
              </span>
            </div>
            <div className="flex items-center justify-between rounded-lg bg-rose-50 px-3 py-2">
              <span className="text-rose-800">Discrepancies</span>
              <span className="font-mono font-semibold text-rose-900 tabular-nums">
                {stats.cross_verification_counts.discrepancy || 0}
              </span>
            </div>
            <div className="flex items-center justify-between rounded-lg bg-amber-50 px-3 py-2">
              <span className="text-amber-800">Missing in ledger</span>
              <span className="font-mono font-semibold text-amber-900 tabular-nums">
                {stats.cross_verification_counts.missing_in_target || 0}
              </span>
            </div>
          </div>

          {health && (
            <div className="mt-5 space-y-2 border-t border-slate-100 pt-4 text-xs text-slate-600">
              <div className="flex items-center justify-between">
                <span className="flex items-center gap-1.5">
                  <ScanText className="h-3.5 w-3.5 text-slate-400" /> OCR Engine
                </span>
                <span className="font-mono text-slate-800">{health.ocr.active_engine}</span>
              </div>
              <div className="flex items-center justify-between">
                <span>Extraction Mode</span>
                <span className="font-mono text-slate-800">{health.llm_provider}</span>
              </div>
              <div className="flex items-center justify-between">
                <span>Database / Queue</span>
                <span className="font-mono text-slate-800">
                  {health.database_dialect} / {health.queue_backend}
                </span>
              </div>
            </div>
          )}

          <button
            onClick={() => onNavigate('cross-verify')}
            className="mt-4 inline-flex w-full items-center justify-center gap-1.5 rounded-lg border border-slate-200 px-3 py-2 text-xs font-medium text-slate-700 transition hover:bg-slate-50"
          >
            Open Reconciliation Matrix <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
      </div>

      {/* Recent Documents */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4">
          <h2 className="text-sm font-semibold text-slate-900">Recent Documents</h2>
          <button
            onClick={() => onNavigate('documents')}
            className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:text-indigo-800"
          >
            View all <ArrowRight className="h-3.5 w-3.5" />
          </button>
        </div>
        {stats.recent_documents.length === 0 ? (
          <div className="p-10 text-center">
            <XCircle className="mx-auto h-8 w-8 text-slate-300" />
            <p className="mt-2 text-sm font-medium text-slate-700">No documents processed yet</p>
            <p className="mt-1 text-xs text-slate-500">
              Upload PDFs, scanned images, Excel workbooks, or CSV files to begin.
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="min-w-full divide-y divide-slate-200 text-left text-sm">
              <thead className="bg-slate-50 text-xs font-medium uppercase tracking-wider text-slate-500">
                <tr>
                  <th className="px-5 py-3">Document</th>
                  <th className="px-4 py-3">Type</th>
                  <th className="px-4 py-3">Invoice #</th>
                  <th className="px-4 py-3">Supplier</th>
                  <th className="px-4 py-3 text-right">Total</th>
                  <th className="px-4 py-3">Status</th>
                  <th className="px-4 py-3">Uploaded</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100">
                {stats.recent_documents.map((doc) => (
                  <tr
                    key={doc.id}
                    onClick={() => onSelectDoc(doc.id)}
                    className="cursor-pointer transition hover:bg-slate-50"
                  >
                    <td className="max-w-[240px] truncate px-5 py-3 font-medium text-slate-900">
                      {doc.filename}
                    </td>
                    <td className="px-4 py-3">
                      <FileTypeBadge type={doc.file_type} />
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-700">
                      {doc.primary_invoice_number || '—'}
                    </td>
                    <td className="max-w-[180px] truncate px-4 py-3 text-slate-600">
                      {doc.primary_supplier || '—'}
                    </td>
                    <td className="px-4 py-3 text-right font-mono text-xs font-medium text-slate-900 tabular-nums">
                      {formatMoney(doc.primary_total, doc.primary_currency)}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={doc.status} />
                    </td>
                    <td className="px-4 py-3 text-xs text-slate-500">
                      {formatDate(doc.created_at)}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
