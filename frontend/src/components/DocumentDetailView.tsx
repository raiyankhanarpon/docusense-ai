import React, { useEffect, useState } from 'react';
import {
  AlertTriangle,
  ArrowLeft,
  CheckCircle2,
  Download,
  GitCompareArrows,
  History,
  Plus,
  RefreshCw,
  Save,
  Trash2,
  XCircle,
} from 'lucide-react';
import { api } from '../api';
import type { DocumentDetail, LineItem } from '../types';
import {
  ConfidencePill,
  FileTypeBadge,
  formatBytes,
  formatDate,
  formatMoney,
  StatusBadge,
} from './StatusBadge';

interface Props {
  documentId: string;
  onBack: () => void;
  onChanged: () => void;
  onSelectDoc: (id: string) => void;
}

export function DocumentDetailView({ documentId, onBack, onChanged, onSelectDoc }: Props) {
  const [doc, setDoc] = useState<DocumentDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [rightTab, setRightTab] = useState<'extract' | 'validation' | 'xverify' | 'history'>('extract');
  const [leftTab, setLeftTab] = useState<'preview' | 'text'>('preview');
  const [activeInvIdx, setActiveInvIdx] = useState(0);
  const [saving, setSaving] = useState(false);
  const [saveMsg, setSaveMsg] = useState<string | null>(null);

  // Editable form state
  const [form, setForm] = useState({
    invoice_number: '',
    invoice_date: '',
    supplier_name: '',
    customer_name: '',
    subtotal: '',
    tax: '',
    total: '',
    currency: '',
    corrected_by: 'reviewer',
    notes: '',
  });
  const [lineItems, setLineItems] = useState<LineItem[]>([]);

  const load = async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await api.getDocument(documentId);
      setDoc(data);
      const idx = Math.min(activeInvIdx, Math.max(0, data.invoices.length - 1));
      setActiveInvIdx(idx);
      const inv = data.invoices[idx];
      if (inv) {
        setForm({
          invoice_number: inv.invoice_number ?? '',
          invoice_date: inv.invoice_date ?? '',
          supplier_name: inv.supplier_name ?? '',
          customer_name: inv.customer_name ?? '',
          subtotal: inv.subtotal !== null && inv.subtotal !== undefined ? String(inv.subtotal) : '',
          tax: inv.tax !== null && inv.tax !== undefined ? String(inv.tax) : '',
          total: inv.total !== null && inv.total !== undefined ? String(inv.total) : '',
          currency: inv.currency ?? '',
          corrected_by: 'reviewer',
          notes: '',
        });
        setLineItems(inv.line_items || []);
      } else {
        setForm({
          invoice_number: '',
          invoice_date: '',
          supplier_name: '',
          customer_name: '',
          subtotal: '',
          tax: '',
          total: '',
          currency: '',
          corrected_by: 'reviewer',
          notes: '',
        });
        setLineItems([]);
      }
      if (data.file_type === 'xlsx' || data.file_type === 'xls' || data.file_type === 'csv') {
        setLeftTab('text');
      } else {
        setLeftTab('preview');
      }
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to load document');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [documentId]);

  const selectInvoice = (idx: number) => {
    if (!doc) return;
    setActiveInvIdx(idx);
    const inv = doc.invoices[idx];
    if (!inv) return;
    setForm({
      invoice_number: inv.invoice_number ?? '',
      invoice_date: inv.invoice_date ?? '',
      supplier_name: inv.supplier_name ?? '',
      customer_name: inv.customer_name ?? '',
      subtotal: inv.subtotal !== null && inv.subtotal !== undefined ? String(inv.subtotal) : '',
      tax: inv.tax !== null && inv.tax !== undefined ? String(inv.tax) : '',
      total: inv.total !== null && inv.total !== undefined ? String(inv.total) : '',
      currency: inv.currency ?? '',
      corrected_by: 'reviewer',
      notes: '',
    });
    setLineItems(inv.line_items || []);
  };

  const toNum = (s: string): number | null => {
    const trimmed = s.trim();
    if (!trimmed) return null;
    const n = Number(trimmed);
    return Number.isFinite(n) ? n : null;
  };

  const handleSave = async () => {
    if (!doc) return;
    setSaving(true);
    setSaveMsg(null);
    setError(null);
    try {
      const activeInv = doc.invoices[activeInvIdx];
      const updated = await api.correctExtraction(doc.id, {
        invoice_id: activeInv?.id,
        invoice_number: form.invoice_number.trim() || null,
        invoice_date: form.invoice_date.trim() || null,
        supplier_name: form.supplier_name.trim() || null,
        customer_name: form.customer_name.trim() || null,
        subtotal: toNum(form.subtotal),
        tax: toNum(form.tax),
        total: toNum(form.total),
        currency: form.currency.trim().toUpperCase() || null,
        line_items: lineItems.map((li, i) => ({
          line_number: i + 1,
          description: li.description,
          quantity: li.quantity,
          unit_price: li.unit_price,
          amount: li.amount,
        })),
        corrected_by: form.corrected_by || 'reviewer',
        notes: form.notes || undefined,
      });
      setDoc(updated);
      setSaveMsg('Corrections saved. Validation, search indexes, and cross-verification updated.');
      onChanged();
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to save corrections');
    } finally {
      setSaving(false);
    }
  };

  const handleReprocess = async () => {
    if (!doc) return;
    try {
      await api.reprocessDocument(doc.id);
      setSaveMsg('Reprocessing job queued. Refreshing shortly...');
      onChanged();
      setTimeout(load, 1500);
    } catch (e) {
      setError(e instanceof Error ? e.message : 'Failed to reprocess');
    }
  };

  if (loading) {
    return (
      <div className="flex h-64 items-center justify-center text-sm text-slate-500">
        Loading document details...
      </div>
    );
  }
  if (!doc) {
    return (
      <div className="space-y-4">
        <button onClick={onBack} className="inline-flex items-center gap-1 text-sm text-indigo-600">
          <ArrowLeft className="h-4 w-4" /> Back
        </button>
        <div className="rounded-lg border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700">
          {error || 'Document not found.'}
        </div>
      </div>
    );
  }

  const activeInv = doc.invoices[activeInvIdx];
  const confs = activeInv?.field_confidences || {};
  const errCount = doc.validation_issues.filter((i) => i.severity === 'error').length;
  const warnCount = doc.validation_issues.filter((i) => i.severity === 'warning').length;

  return (
    <div className="space-y-4">
      {/* Top header */}
      <div className="flex flex-col justify-between gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm lg:flex-row lg:items-center">
        <div className="flex min-w-0 items-start gap-3">
          <button
            onClick={onBack}
            className="mt-0.5 rounded-lg border border-slate-200 p-2 text-slate-600 hover:bg-slate-50"
          >
            <ArrowLeft className="h-4 w-4" />
          </button>
          <div className="min-w-0">
            <div className="flex flex-wrap items-center gap-2">
              <h1 className="truncate text-lg font-semibold text-slate-900">{doc.filename}</h1>
              <FileTypeBadge type={doc.file_type} />
              <StatusBadge status={doc.status} />
            </div>
            <p className="mt-1 flex flex-wrap gap-x-3 gap-y-0.5 text-xs text-slate-500">
              <span>{formatBytes(doc.file_size)}</span>
              <span>{doc.page_count} {doc.sheet_count > 0 ? 'sheet(s)' : 'page(s)'}</span>
              {doc.extraction_method && <span>Method: {doc.extraction_method}</span>}
              {doc.ocr_used && (
                <span>
                  OCR: {doc.ocr_confidence !== null ? `${Math.round(doc.ocr_confidence * 100)}%` : 'used'}
                </span>
              )}
              {doc.processing_time_ms !== null && <span>{doc.processing_time_ms} ms</span>}
              <span className="font-mono">SHA256: {doc.sha256_hash.slice(0, 12)}…</span>
            </p>
          </div>
        </div>
        <div className="flex flex-wrap gap-2">
          <button
            onClick={handleReprocess}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <RefreshCw className="h-3.5 w-3.5" /> Reprocess
          </button>
          <a
            href={api.getDocumentFileUrl(doc.id, true)}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
          >
            <Download className="h-3.5 w-3.5" /> Download
          </a>
        </div>
      </div>

      {error && (
        <div className="rounded-lg border border-rose-200 bg-rose-50 px-4 py-2.5 text-sm text-rose-700">
          {error}
        </div>
      )}
      {saveMsg && (
        <div className="flex items-center gap-2 rounded-lg border border-emerald-200 bg-emerald-50 px-4 py-2.5 text-sm text-emerald-800">
          <CheckCircle2 className="h-4 w-4" /> {saveMsg}
        </div>
      )}
      {doc.error_message && (
        <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-sm text-rose-800">
          <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <div>
            <p className="font-semibold">Processing failed</p>
            <p className="mt-0.5 text-xs">{doc.error_message}</p>
          </div>
        </div>
      )}

      {/* Split pane */}
      <div className="grid grid-cols-1 gap-4 xl:grid-cols-12">
        {/* Left: Preview / Extracted Text & Sheets */}
        <div className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm xl:col-span-5">
          <div className="flex items-center gap-1 border-b border-slate-200 bg-slate-50 px-3 py-2">
            <button
              onClick={() => setLeftTab('preview')}
              className={`rounded-md px-3 py-1.5 text-xs font-medium ${
                leftTab === 'preview'
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Document Preview
            </button>
            <button
              onClick={() => setLeftTab('text')}
              className={`rounded-md px-3 py-1.5 text-xs font-medium ${
                leftTab === 'text'
                  ? 'bg-white text-slate-900 shadow-sm'
                  : 'text-slate-600 hover:text-slate-900'
              }`}
            >
              Extracted Pages / Sheets ({doc.pages.length})
            </button>
          </div>

          <div className="max-h-[720px] flex-1 overflow-auto p-4">
            {leftTab === 'preview' ? (
              doc.file_type === 'pdf' ? (
                <iframe
                  title={doc.filename}
                  src={api.getDocumentFileUrl(doc.id)}
                  className="h-[660px] w-full rounded border border-slate-200"
                />
              ) : doc.file_type === 'image' ? (
                <div className="flex justify-center rounded border border-slate-200 bg-slate-100 p-2">
                  <img
                    src={api.getDocumentFileUrl(doc.id)}
                    alt={doc.filename}
                    className="max-h-[640px] w-auto rounded object-contain"
                  />
                </div>
              ) : (
                <div className="rounded-lg border border-dashed border-slate-300 bg-slate-50 p-8 text-center text-sm text-slate-600">
                  Spreadsheet preview is available in the <strong>Extracted Pages / Sheets</strong> tab,
                  or download the original workbook above.
                </div>
              )
            ) : (
              <div className="space-y-4">
                {doc.pages.length === 0 ? (
                  <p className="text-sm text-slate-500">No extracted page text available.</p>
                ) : (
                  doc.pages.map((pg) => (
                    <div key={pg.id} className="overflow-hidden rounded-lg border border-slate-200">
                      <div className="flex items-center justify-between bg-slate-50 px-3 py-2 text-xs">
                        <span className="font-semibold text-slate-800">{pg.label}</span>
                        <span className="flex items-center gap-2 text-slate-500">
                          <span className="rounded bg-slate-200/70 px-1.5 py-0.5 font-mono text-[10px]">
                            {pg.extraction_source}
                          </span>
                          {pg.confidence !== null && (
                            <ConfidencePill value={pg.confidence} />
                          )}
                        </span>
                      </div>
                      {pg.structured_data?.headers && pg.structured_data?.rows ? (
                        <div className="max-h-72 overflow-auto">
                          <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
                            <thead className="sticky top-0 bg-slate-100">
                              <tr>
                                {pg.structured_data.headers.map((h) => (
                                  <th key={h} className="whitespace-nowrap px-2.5 py-1.5 font-semibold text-slate-700">
                                    {h}
                                  </th>
                                ))}
                              </tr>
                            </thead>
                            <tbody className="divide-y divide-slate-100 font-mono">
                              {pg.structured_data.rows.slice(0, 50).map((r, rIdx) => (
                                <tr key={rIdx}>
                                  {pg.structured_data!.headers!.map((h) => (
                                    <td key={h} className="whitespace-nowrap px-2.5 py-1 text-slate-700">
                                      {r[h] === null || r[h] === undefined ? '' : String(r[h])}
                                    </td>
                                  ))}
                                </tr>
                              ))}
                            </tbody>
                          </table>
                        </div>
                      ) : (
                        <pre className="max-h-72 overflow-auto whitespace-pre-wrap bg-white p-3 font-mono text-[11px] leading-relaxed text-slate-700">
                          {pg.raw_text || '(empty)'}
                        </pre>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}
          </div>
        </div>

        {/* Right: Structured Data / Validation / Cross-Verify / History */}
        <div className="flex flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm xl:col-span-7">
          <div className="flex flex-wrap items-center gap-1 border-b border-slate-200 bg-slate-50 px-3 py-2">
            {[
              { id: 'extract', label: `Extracted Data (${doc.invoices.length})` },
              {
                id: 'validation',
                label: `Validation (${errCount}E / ${warnCount}W)`,
                alert: errCount > 0,
              },
              {
                id: 'xverify',
                label: `Cross-Verify (${doc.cross_verifications.length})`,
              },
              { id: 'history', label: `History (${doc.history.length})` },
            ].map((t) => (
              <button
                key={t.id}
                onClick={() => setRightTab(t.id as typeof rightTab)}
                className={`rounded-md px-3 py-1.5 text-xs font-medium transition ${
                  rightTab === t.id
                    ? 'bg-white text-slate-900 shadow-sm'
                    : t.alert
                      ? 'text-rose-700 hover:bg-rose-50'
                      : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                {t.label}
              </button>
            ))}
          </div>

          <div className="max-h-[720px] flex-1 overflow-auto p-5">
            {rightTab === 'extract' && (
              <div className="space-y-5">
                {doc.invoices.length > 1 && (
                  <div className="flex flex-wrap items-center gap-2 rounded-lg bg-slate-50 p-2.5">
                    <span className="text-xs font-medium text-slate-600">Select record:</span>
                    {doc.invoices.map((inv, idx) => (
                      <button
                        key={inv.id}
                        onClick={() => selectInvoice(idx)}
                        className={`rounded-md px-2.5 py-1 text-xs font-mono ${
                          idx === activeInvIdx
                            ? 'bg-indigo-600 text-white'
                            : 'bg-white text-slate-700 ring-1 ring-slate-200 hover:bg-slate-100'
                        }`}
                      >
                        {inv.invoice_number || `Record ${idx + 1}`}
                      </button>
                    ))}
                  </div>
                )}

                {activeInv?.is_manually_corrected && (
                  <div className="flex items-center gap-2 rounded-lg bg-indigo-50 px-3 py-2 text-xs text-indigo-800">
                    <CheckCircle2 className="h-4 w-4" />
                    Manually corrected by <strong>{activeInv.corrected_by}</strong> on{' '}
                    {formatDate(activeInv.corrected_at)}.
                  </div>
                )}

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  {[
                    { key: 'invoice_number', label: 'Invoice Number', mono: true },
                    { key: 'invoice_date', label: 'Invoice Date (YYYY-MM-DD)', mono: true },
                    { key: 'supplier_name', label: 'Supplier Name' },
                    { key: 'customer_name', label: 'Customer Name' },
                    { key: 'subtotal', label: 'Subtotal', mono: true },
                    { key: 'tax', label: 'Tax', mono: true },
                    { key: 'total', label: 'Total Amount', mono: true },
                    { key: 'currency', label: 'Currency (ISO)', mono: true },
                  ].map((f) => {
                    const uncertain = activeInv?.uncertain_fields?.includes(f.key);
                    return (
                      <div key={f.key}>
                        <div className="mb-1 flex items-center justify-between">
                          <label className="text-xs font-medium text-slate-700">
                            {f.label}
                          </label>
                          <div className="flex items-center gap-1">
                            {uncertain && (
                              <span className="rounded bg-amber-50 px-1.5 py-0.5 text-[10px] font-medium text-amber-700">
                                uncertain
                              </span>
                            )}
                            <ConfidencePill value={confs[f.key]} />
                          </div>
                        </div>
                        <input
                          value={form[f.key as keyof typeof form]}
                          onChange={(e) =>
                            setForm((prev) => ({ ...prev, [f.key]: e.target.value }))
                          }
                          placeholder="null (not extracted)"
                          className={`w-full rounded-lg border px-3 py-2 text-sm outline-none focus:border-indigo-500 focus:ring-2 focus:ring-indigo-500/20 ${
                            f.mono ? 'font-mono tabular-nums' : ''
                          } ${
                            uncertain
                              ? 'border-amber-300 bg-amber-50/30'
                              : 'border-slate-300 bg-white'
                          }`}
                        />
                      </div>
                    );
                  })}
                </div>

                {/* Line items editor */}
                <div>
                  <div className="mb-2 flex items-center justify-between">
                    <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-600">
                      Line Items ({lineItems.length})
                    </h3>
                    <button
                      onClick={() =>
                        setLineItems((prev) => [
                          ...prev,
                          {
                            line_number: prev.length + 1,
                            description: '',
                            quantity: 1,
                            unit_price: 0,
                            amount: 0,
                          },
                        ])
                      }
                      className="inline-flex items-center gap-1 rounded bg-slate-100 px-2 py-1 text-xs font-medium text-slate-700 hover:bg-slate-200"
                    >
                      <Plus className="h-3.5 w-3.5" /> Add row
                    </button>
                  </div>
                  <div className="overflow-x-auto rounded-lg border border-slate-200">
                    <table className="min-w-full divide-y divide-slate-200 text-xs">
                      <thead className="bg-slate-50 text-slate-600">
                        <tr>
                          <th className="px-2.5 py-2 text-left">Description</th>
                          <th className="w-20 px-2 py-2 text-right">Qty</th>
                          <th className="w-24 px-2 py-2 text-right">Unit Price</th>
                          <th className="w-24 px-2 py-2 text-right">Amount</th>
                          <th className="w-8 px-1 py-2"></th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100">
                        {lineItems.length === 0 ? (
                          <tr>
                            <td colSpan={5} className="px-3 py-4 text-center text-slate-400">
                              No line items extracted.
                            </td>
                          </tr>
                        ) : (
                          lineItems.map((li, idx) => (
                            <tr key={idx}>
                              <td className="px-2 py-1.5">
                                <input
                                  value={li.description ?? ''}
                                  onChange={(e) =>
                                    setLineItems((prev) =>
                                      prev.map((row, i) =>
                                        i === idx ? { ...row, description: e.target.value } : row
                                      )
                                    )
                                  }
                                  className="w-full rounded border border-slate-200 px-2 py-1 outline-none focus:border-indigo-400"
                                />
                              </td>
                              {(['quantity', 'unit_price', 'amount'] as const).map((k) => (
                                <td key={k} className="px-1.5 py-1.5">
                                  <input
                                    type="number"
                                    step="any"
                                    value={li[k] ?? ''}
                                    onChange={(e) =>
                                      setLineItems((prev) =>
                                        prev.map((row, i) =>
                                          i === idx
                                            ? {
                                                ...row,
                                                [k]:
                                                  e.target.value === ''
                                                    ? null
                                                    : Number(e.target.value),
                                              }
                                            : row
                                        )
                                      )
                                    }
                                    className="w-full rounded border border-slate-200 px-2 py-1 text-right font-mono tabular-nums outline-none focus:border-indigo-400"
                                  />
                                </td>
                              ))}
                              <td className="px-1 py-1.5 text-center">
                                <button
                                  onClick={() =>
                                    setLineItems((prev) => prev.filter((_, i) => i !== idx))
                                  }
                                  className="text-slate-400 hover:text-rose-600"
                                >
                                  <Trash2 className="h-3.5 w-3.5" />
                                </button>
                              </td>
                            </tr>
                          ))
                        )}
                      </tbody>
                    </table>
                  </div>
                </div>

                {/* Reviewer note + Save */}
                <div className="flex flex-col gap-3 border-t border-slate-100 pt-4 sm:flex-row sm:items-end">
                  <div className="flex-1">
                    <label className="mb-1 block text-xs font-medium text-slate-600">
                      Correction Notes (optional)
                    </label>
                    <input
                      value={form.notes}
                      onChange={(e) => setForm((prev) => ({ ...prev, notes: e.target.value }))}
                      placeholder="e.g., Verified total against original scan"
                      className="w-full rounded-lg border border-slate-300 px-3 py-2 text-sm outline-none focus:border-indigo-500"
                    />
                  </div>
                  <button
                    onClick={handleSave}
                    disabled={saving}
                    className="inline-flex items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2 text-sm font-medium text-white shadow-sm transition hover:bg-indigo-700 disabled:opacity-50"
                  >
                    <Save className="h-4 w-4" />
                    {saving ? 'Saving...' : 'Save Corrections & Re-validate'}
                  </button>
                </div>
              </div>
            )}

            {rightTab === 'validation' && (
              <div className="space-y-3">
                {doc.validation_issues.length === 0 ? (
                  <div className="rounded-lg border border-emerald-200 bg-emerald-50 p-6 text-center text-sm text-emerald-800">
                    <CheckCircle2 className="mx-auto mb-2 h-7 w-7 text-emerald-600" />
                    All validation rules passed with zero errors or warnings.
                  </div>
                ) : (
                  doc.validation_issues.map((iss) => (
                    <div
                      key={iss.id}
                      className={`rounded-lg border p-3.5 text-sm ${
                        iss.severity === 'error'
                          ? 'border-rose-200 bg-rose-50/70'
                          : 'border-amber-200 bg-amber-50/70'
                      }`}
                    >
                      <div className="flex items-start justify-between gap-2">
                        <div className="flex items-start gap-2">
                          {iss.severity === 'error' ? (
                            <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-rose-600" />
                          ) : (
                            <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                          )}
                          <div>
                            <div className="flex flex-wrap items-center gap-2">
                              <span className="font-mono text-xs font-semibold text-slate-900">
                                {iss.rule_code}
                              </span>
                              {iss.field_name && (
                                <span className="rounded bg-white/80 px-1.5 py-0.5 font-mono text-[10px] text-slate-600">
                                  {iss.field_name}
                                </span>
                              )}
                            </div>
                            <p className="mt-1 text-xs text-slate-700">{iss.message}</p>
                          </div>
                        </div>
                        <span
                          className={`rounded px-1.5 py-0.5 text-[10px] font-semibold uppercase ${
                            iss.severity === 'error'
                              ? 'bg-rose-100 text-rose-700'
                              : 'bg-amber-100 text-amber-800'
                          }`}
                        >
                          {iss.severity}
                        </span>
                      </div>
                    </div>
                  ))
                )}
              </div>
            )}

            {rightTab === 'xverify' && (
              <div className="space-y-3">
                {doc.cross_verifications.length === 0 ? (
                  <div className="rounded-lg border border-slate-200 bg-slate-50 p-6 text-center text-sm text-slate-500">
                    <GitCompareArrows className="mx-auto mb-2 h-7 w-7 text-slate-300" />
                    No linked PDF↔PDF or PDF↔Excel cross-verification pairs found for this document.
                  </div>
                ) : (
                  doc.cross_verifications.map((cv) => (
                    <div
                      key={cv.id}
                      className="rounded-lg border border-slate-200 p-4 text-xs"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <div className="flex items-center gap-2">
                          <span className="rounded bg-indigo-50 px-2 py-0.5 font-mono font-semibold text-indigo-700">
                            {cv.match_type.replace('_', ' ↔ ')}
                          </span>
                          <span className="font-mono font-semibold text-slate-900">
                            {cv.match_key}
                          </span>
                        </div>
                        <span
                          className={`rounded-full px-2 py-0.5 font-semibold ${
                            cv.status === 'matched'
                              ? 'bg-emerald-50 text-emerald-700'
                              : cv.status === 'discrepancy'
                                ? 'bg-rose-50 text-rose-700'
                                : 'bg-amber-50 text-amber-700'
                          }`}
                        >
                          {cv.status} ({Math.round(cv.score * 100)}%)
                        </span>
                      </div>
                      <div className="mt-2 flex flex-wrap gap-x-4 gap-y-1 text-slate-600">
                        <button
                          onClick={() => onSelectDoc(cv.source_document_id)}
                          className="hover:text-indigo-600 hover:underline"
                        >
                          Source: {cv.source_filename}
                        </button>
                        {cv.target_document_id && (
                          <button
                            onClick={() => onSelectDoc(cv.target_document_id!)}
                            className="hover:text-indigo-600 hover:underline"
                          >
                            Target: {cv.target_filename}
                          </button>
                        )}
                      </div>
                      {cv.discrepancies.length > 0 && (
                        <ul className="mt-2 space-y-1 border-t border-slate-100 pt-2 text-rose-700">
                          {cv.discrepancies.map((d, idx) => (
                            <li key={idx}>• {d.message}</li>
                          ))}
                        </ul>
                      )}
                    </div>
                  ))
                )}
              </div>
            )}

            {rightTab === 'history' && (
              <div className="space-y-3">
                {doc.history.map((h) => (
                  <div
                    key={h.id}
                    className="flex items-start gap-3 rounded-lg border border-slate-100 bg-slate-50/60 p-3 text-xs"
                  >
                    <History className="mt-0.5 h-4 w-4 shrink-0 text-slate-400" />
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono font-semibold text-slate-800">
                          {h.stage} · {h.status}
                        </span>
                        <span className="text-slate-400">
                          {formatDate(h.created_at)}
                          {h.duration_ms !== null ? ` (${h.duration_ms} ms)` : ''}
                        </span>
                      </div>
                      <p className="mt-1 text-slate-600">{h.message}</p>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
