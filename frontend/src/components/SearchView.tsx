import React, { useState } from 'react';
import { Filter, Search, Sparkles } from 'lucide-react';
import { api } from '../api';
import type { SearchResponse } from '../types';
import { FileTypeBadge, formatMoney, StatusBadge } from './StatusBadge';

interface Props {
  onSelectDoc: (id: string) => void;
}

export function SearchView({ onSelectDoc }: Props) {
  const [query, setQuery] = useState('');
  const [mode, setMode] = useState<'hybrid' | 'keyword' | 'semantic'>('hybrid');
  const [showFilters, setShowFilters] = useState(false);
  const [filters, setFilters] = useState({
    file_type: '',
    status: '',
    supplier: '',
    currency: '',
    date_from: '',
    date_to: '',
    min_total: '',
    max_total: '',
    needs_review: false,
  });
  const [response, setResponse] = useState<SearchResponse | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const runSearch = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    setLoading(true);
    setError(null);
    try {
      const res = await api.search({
        query,
        mode,
        file_type: filters.file_type || undefined,
        status: filters.status || undefined,
        supplier: filters.supplier || undefined,
        currency: filters.currency || undefined,
        date_from: filters.date_from || undefined,
        date_to: filters.date_to || undefined,
        min_total: filters.min_total ? Number(filters.min_total) : undefined,
        max_total: filters.max_total ? Number(filters.max_total) : undefined,
        needs_review: filters.needs_review ? true : undefined,
      });
      setResponse(res);
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Search failed');
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="space-y-5">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Keyword & Semantic Search</h1>
        <p className="mt-1 text-sm text-slate-500">
          Combine exact FTS5 keyword matching with vector cosine semantic similarity (Reciprocal Rank Fusion).
          Try conceptual queries like <em>"cloud hosting"</em>, <em>"freight shipping"</em>, or exact invoice numbers.
        </p>
      </div>

      <form onSubmit={runSearch} className="space-y-3 rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
        <div className="flex flex-col gap-3 sm:flex-row">
          <div className="relative flex-1">
            <Search className="pointer-events-none absolute left-3.5 top-3 h-4 w-4 text-slate-400" />
            <input
              value={query}
              onChange={(e) => setQuery(e.target.value)}
              placeholder="Search invoices, suppliers, line items, or concepts..."
              className="w-full rounded-lg border border-slate-300 py-2.5 pl-10 pr-4 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20"
            />
          </div>
          <div className="flex rounded-lg border border-slate-300 bg-slate-50 p-1">
            {(['hybrid', 'keyword', 'semantic'] as const).map((m) => (
              <button
                key={m}
                type="button"
                onClick={() => setMode(m)}
                className={`inline-flex items-center gap-1 rounded-md px-3 py-1.5 text-xs font-medium capitalize transition ${
                  mode === m
                    ? 'bg-white text-indigo-700 shadow-sm'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {m === 'semantic' && <Sparkles className="h-3 w-3" />}
                {m}
              </button>
            ))}
          </div>
          <button
            type="button"
            onClick={() => setShowFilters((v) => !v)}
            className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <Filter className="h-3.5 w-3.5" /> Filters
          </button>
          <button
            type="submit"
            disabled={loading}
            className="rounded-lg bg-indigo-600 px-5 py-2 text-sm font-medium text-white shadow-sm hover:bg-indigo-700 disabled:opacity-50"
          >
            {loading ? 'Searching...' : 'Search'}
          </button>
        </div>

        {showFilters && (
          <div className="grid grid-cols-1 gap-3 border-t border-slate-100 pt-4 sm:grid-cols-2 lg:grid-cols-4">
            <select
              value={filters.file_type}
              onChange={(e) => setFilters((f) => ({ ...f, file_type: e.target.value }))}
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
            >
              <option value="">All file types</option>
              <option value="pdf">PDF</option>
              <option value="image">Image</option>
              <option value="xlsx">XLSX</option>
              <option value="xls">XLS</option>
              <option value="csv">CSV</option>
            </select>
            <select
              value={filters.status}
              onChange={(e) => setFilters((f) => ({ ...f, status: e.target.value }))}
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
            >
              <option value="">All statuses</option>
              <option value="completed">Completed</option>
              <option value="needs_review">Needs Review</option>
              <option value="failed">Failed</option>
            </select>
            <input
              value={filters.supplier}
              onChange={(e) => setFilters((f) => ({ ...f, supplier: e.target.value }))}
              placeholder="Supplier contains..."
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
            <input
              value={filters.currency}
              onChange={(e) => setFilters((f) => ({ ...f, currency: e.target.value }))}
              placeholder="Currency (e.g. USD)"
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
            <input
              type="date"
              value={filters.date_from}
              onChange={(e) => setFilters((f) => ({ ...f, date_from: e.target.value }))}
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
            <input
              type="date"
              value={filters.date_to}
              onChange={(e) => setFilters((f) => ({ ...f, date_to: e.target.value }))}
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
            <input
              type="number"
              placeholder="Min total"
              value={filters.min_total}
              onChange={(e) => setFilters((f) => ({ ...f, min_total: e.target.value }))}
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
            <input
              type="number"
              placeholder="Max total"
              value={filters.max_total}
              onChange={(e) => setFilters((f) => ({ ...f, max_total: e.target.value }))}
              className="rounded-lg border border-slate-300 px-3 py-2 text-xs"
            />
            <label className="inline-flex items-center gap-2 text-xs text-slate-700">
              <input
                type="checkbox"
                checked={filters.needs_review}
                onChange={(e) => setFilters((f) => ({ ...f, needs_review: e.target.checked }))}
              />
              Needs review only
            </label>
          </div>
        )}
      </form>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          {error}
        </div>
      )}

      {response && (
        <div className="space-y-3">
          <div className="flex items-center justify-between text-xs text-slate-500">
            <span>
              Found <strong className="text-slate-800">{response.total}</strong> result(s) in{' '}
              <span className="font-mono">{response.took_ms} ms</span> using{' '}
              <strong className="capitalize">{response.mode}</strong> mode
            </span>
          </div>

          {response.results.length === 0 ? (
            <div className="rounded-xl border border-slate-200 bg-white p-10 text-center text-sm text-slate-500">
              No matching documents found. Try switching to Hybrid or Semantic mode.
            </div>
          ) : (
            <div className="space-y-3">
              {response.results.map((r) => (
                <div
                  key={r.document.id}
                  onClick={() => onSelectDoc(r.document.id)}
                  className="cursor-pointer rounded-xl border border-slate-200 bg-white p-4 shadow-sm transition hover:border-indigo-300 hover:shadow"
                >
                  <div className="flex flex-wrap items-start justify-between gap-2">
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="truncate font-semibold text-slate-900">
                          {r.document.filename}
                        </span>
                        <FileTypeBadge type={r.document.file_type} />
                        <StatusBadge status={r.document.status} />
                      </div>
                      <p className="mt-1 flex flex-wrap gap-x-3 text-xs text-slate-500">
                        {r.document.primary_invoice_number && (
                          <span className="font-mono text-slate-700">
                            {r.document.primary_invoice_number}
                          </span>
                        )}
                        {r.document.primary_supplier && <span>{r.document.primary_supplier}</span>}
                        {r.document.primary_total !== null && (
                          <span className="font-mono font-semibold text-slate-800">
                            {formatMoney(r.document.primary_total, r.document.primary_currency)}
                          </span>
                        )}
                      </p>
                    </div>
                    <div className="text-right font-mono text-[11px] text-slate-500">
                      <span className="rounded bg-indigo-50 px-2 py-0.5 font-semibold text-indigo-700">
                        Score {(r.score * 100).toFixed(0)}%
                      </span>
                      <div className="mt-1 text-[10px]">{r.match_reason}</div>
                    </div>
                  </div>
                  {r.snippet && (
                    <p className="mt-2.5 rounded bg-slate-50 px-3 py-2 font-mono text-[11px] leading-relaxed text-slate-600">
                      {r.snippet}
                    </p>
                  )}
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}
