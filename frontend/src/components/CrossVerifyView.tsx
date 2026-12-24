import React, { useState } from 'react';
import {
  AlertTriangle,
  CheckCircle2,
  GitCompareArrows,
  RefreshCw,
  XCircle,
} from 'lucide-react';
import type { CrossVerification } from '../types';
import { FileTypeBadge } from './StatusBadge';

interface Props {
  items: CrossVerification[];
  onRun: () => Promise<void>;
  onSelectDoc: (id: string) => void;
}

export function CrossVerifyView({ items, onRun, onSelectDoc }: Props) {
  const [running, setRunning] = useState(false);
  const [typeFilter, setTypeFilter] = useState('all');
  const [statusFilter, setStatusFilter] = useState('all');

  const handleRun = async () => {
    setRunning(true);
    try {
      await onRun();
    } finally {
      setRunning(false);
    }
  };

  const filtered = items.filter((it) => {
    if (typeFilter !== 'all' && it.match_type !== typeFilter) return false;
    if (statusFilter !== 'all' && it.status !== statusFilter) return false;
    return true;
  });

  const matched = items.filter((i) => i.status === 'matched').length;
  const disc = items.filter((i) => i.status === 'discrepancy').length;
  const missing = items.filter((i) => i.status === 'missing_in_target').length;

  return (
    <div className="space-y-5">
      <div className="flex flex-col justify-between gap-3 sm:flex-row sm:items-center">
        <div>
          <h1 className="text-xl font-semibold text-slate-900">
            Cross-Verification Matrix
          </h1>
          <p className="mt-1 text-sm text-slate-500">
            Automated reconciliation for <strong>PDF ↔ PDF</strong> duplicates/revisions and{' '}
            <strong>PDF ↔ Excel/CSV</strong> ledger verification.
          </p>
        </div>
        <button
          onClick={handleRun}
          disabled={running}
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
        >
          <RefreshCw className={`h-4 w-4 ${running ? 'animate-spin' : ''}`} />
          {running ? 'Verifying...' : 'Run Cross-Verification'}
        </button>
      </div>

      {/* Summary pills */}
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-3">
        <div className="flex items-center justify-between rounded-xl border border-emerald-200 bg-emerald-50 p-4">
          <div className="flex items-center gap-2 text-sm font-medium text-emerald-800">
            <CheckCircle2 className="h-5 w-5 text-emerald-600" /> Matched
          </div>
          <span className="text-2xl font-bold text-emerald-900 tabular-nums">{matched}</span>
        </div>
        <div className="flex items-center justify-between rounded-xl border border-rose-200 bg-rose-50 p-4">
          <div className="flex items-center gap-2 text-sm font-medium text-rose-800">
            <XCircle className="h-5 w-5 text-rose-600" /> Discrepancies
          </div>
          <span className="text-2xl font-bold text-rose-900 tabular-nums">{disc}</span>
        </div>
        <div className="flex items-center justify-between rounded-xl border border-amber-200 bg-amber-50 p-4">
          <div className="flex items-center gap-2 text-sm font-medium text-amber-800">
            <AlertTriangle className="h-5 w-5 text-amber-600" /> Missing in Ledger
          </div>
          <span className="text-2xl font-bold text-amber-900 tabular-nums">{missing}</span>
        </div>
      </div>

      {/* Filters */}
      <div className="flex flex-wrap gap-3">
        <select
          value={typeFilter}
          onChange={(e) => setTypeFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium"
        >
          <option value="all">All pair types</option>
          <option value="pdf_pdf">PDF ↔ PDF</option>
          <option value="pdf_spreadsheet">PDF ↔ Excel/CSV</option>
          <option value="spreadsheet_spreadsheet">Spreadsheet ↔ Spreadsheet</option>
        </select>
        <select
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium"
        >
          <option value="all">All results</option>
          <option value="matched">Matched</option>
          <option value="discrepancy">Discrepancy</option>
          <option value="missing_in_target">Missing in ledger</option>
        </select>
      </div>

      {/* List */}
      <div className="space-y-3">
        {filtered.length === 0 ? (
          <div className="rounded-xl border border-slate-200 bg-white p-12 text-center text-sm text-slate-500">
            <GitCompareArrows className="mx-auto mb-2 h-8 w-8 text-slate-300" />
            No cross-verification results match your filters. Upload matching PDF invoices and an Excel/CSV ledger, then run verification.
          </div>
        ) : (
          filtered.map((cv) => (
            <div
              key={cv.id}
              className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm"
            >
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div className="flex flex-wrap items-center gap-2">
                  <span className="rounded-md bg-indigo-50 px-2.5 py-1 font-mono text-xs font-semibold text-indigo-700">
                    {cv.match_type === 'pdf_pdf'
                      ? 'PDF ↔ PDF'
                      : cv.match_type === 'pdf_spreadsheet'
                        ? 'PDF ↔ Excel/CSV'
                        : 'Sheet ↔ Sheet'}
                  </span>
                  <span className="font-mono text-sm font-semibold text-slate-900">
                    {cv.match_key}
                  </span>
                </div>
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-semibold ${
                    cv.status === 'matched'
                      ? 'bg-emerald-50 text-emerald-700 ring-1 ring-inset ring-emerald-600/20'
                      : cv.status === 'discrepancy'
                        ? 'bg-rose-50 text-rose-700 ring-1 ring-inset ring-rose-600/20'
                        : 'bg-amber-50 text-amber-800 ring-1 ring-inset ring-amber-600/20'
                  }`}
                >
                  {cv.status} · {Math.round(cv.score * 100)}% match
                </span>
              </div>

              <div className="mt-3 grid grid-cols-1 gap-3 text-xs sm:grid-cols-2">
                <button
                  onClick={() => onSelectDoc(cv.source_document_id)}
                  className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left hover:border-indigo-300"
                >
                  <span className="truncate font-medium text-slate-800">{cv.source_filename}</span>
                  {cv.source_file_type && <FileTypeBadge type={cv.source_file_type} />}
                </button>
                {cv.target_document_id ? (
                  <button
                    onClick={() => onSelectDoc(cv.target_document_id!)}
                    className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50 px-3 py-2 text-left hover:border-indigo-300"
                  >
                    <span className="truncate font-medium text-slate-800">{cv.target_filename}</span>
                    {cv.target_file_type && <FileTypeBadge type={cv.target_file_type} />}
                  </button>
                ) : (
                  <div className="flex items-center rounded-lg border border-dashed border-amber-300 bg-amber-50 px-3 py-2 text-amber-800">
                    No matching record in uploaded spreadsheets
                  </div>
                )}
              </div>

              {cv.discrepancies.length > 0 && (
                <div className="mt-3 overflow-x-auto rounded-lg border border-rose-100">
                  <table className="min-w-full divide-y divide-rose-100 text-xs">
                    <thead className="bg-rose-50/60 text-rose-800">
                      <tr>
                        <th className="px-3 py-1.5 text-left">Field</th>
                        <th className="px-3 py-1.5 text-left">Source Value</th>
                        <th className="px-3 py-1.5 text-left">Target Value</th>
                        <th className="px-3 py-1.5 text-left">Detail</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-100">
                      {cv.discrepancies.map((d, idx) => (
                        <tr key={idx}>
                          <td className="px-3 py-1.5 font-mono font-semibold text-slate-800">
                            {d.field}
                          </td>
                          <td className="px-3 py-1.5 font-mono text-slate-700">
                            {d.source_value === null || d.source_value === undefined
                              ? '—'
                              : String(d.source_value)}
                          </td>
                          <td className="px-3 py-1.5 font-mono text-slate-700">
                            {d.target_value === null || d.target_value === undefined
                              ? '—'
                              : String(d.target_value)}
                          </td>
                          <td className="px-3 py-1.5 text-slate-600">{d.message}</td>
                        </tr>
                      ))}
                    </tbody>
                  </table>
                </div>
              )}
            </div>
          ))
        )}
      </div>
    </div>
  );
}
