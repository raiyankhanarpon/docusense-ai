import React, { useEffect, useState } from 'react';
import { BarChart3, CheckCircle2, Clock, Gauge, ShieldAlert } from 'lucide-react';
import { api } from '../api';
import type { EvaluationReport } from '../types';
import { StatusBadge } from './StatusBadge';

export function EvaluationView() {
  const [report, setReport] = useState<EvaluationReport | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .latestEvaluation()
      .then(setReport)
      .catch((e) => setError(e instanceof Error ? e.message : 'Report unavailable'));
  }, []);

  if (error) {
    return (
      <div className="rounded-xl border border-amber-200 bg-amber-50 p-6 text-sm text-amber-800">
        {error}
      </div>
    );
  }
  if (!report) {
    return (
      <div className="flex h-48 items-center justify-center text-sm text-slate-500">
        Loading evaluation report...
      </div>
    );
  }

  const m = report.overall_metrics;

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Evaluation Benchmark Report</h1>
        <p className="mt-1 text-sm text-slate-500">
          Measured directly against the labeled synthetic dataset ({m.total_documents} files).
          Generated: <span className="font-mono text-xs">{report.generated_at}</span>
        </p>
      </div>

      {/* Top KPIs */}
      <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Field Accuracy
            </span>
            <BarChart3 className="h-4 w-4 text-indigo-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
            {m.overall_field_accuracy}%
          </p>
          <p className="mt-1 text-xs text-slate-500">Across valid labeled docs</p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Success Rate
            </span>
            <CheckCircle2 className="h-4 w-4 text-emerald-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
            {m.document_success_rate}%
          </p>
          <p className="mt-1 text-xs text-slate-500">
            Valid docs ({m.valid_documents}/{m.valid_documents}) · Failure rate: {m.document_failure_rate}%
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Corrupted Catch Rate
            </span>
            <ShieldAlert className="h-4 w-4 text-amber-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
            {m.corrupted_detection_rate}%
          </p>
          <p className="mt-1 text-xs text-slate-500">
            {m.corrupted_documents} corrupted files safely isolated
          </p>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <div className="flex items-center justify-between">
            <span className="text-xs font-medium uppercase tracking-wider text-slate-500">
              Avg / P95 Latency
            </span>
            <Clock className="h-4 w-4 text-sky-600" />
          </div>
          <p className="mt-2 text-2xl font-bold text-slate-900 tabular-nums">
            {Math.round(m.avg_processing_time_ms)} ms
          </p>
          <p className="mt-1 text-xs text-slate-500">
            P50: {Math.round(m.p50_processing_time_ms)} ms · P95: {Math.round(m.p95_processing_time_ms)} ms
          </p>
        </div>
      </div>

      {/* Field-level accuracy bars */}
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
          <h2 className="text-sm font-semibold text-slate-900">Per-Field Extraction Accuracy</h2>
          <div className="mt-4 space-y-3">
            {Object.entries(report.field_accuracy).map(([field, vals]) => (
              <div key={field} className="space-y-1">
                <div className="flex justify-between text-xs">
                  <span className="font-mono font-medium text-slate-700">{field}</span>
                  <span className="font-mono text-slate-600 tabular-nums">
                    {vals.correct}/{vals.total} ({vals.accuracy}%)
                  </span>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className={`h-full rounded-full ${
                      vals.accuracy >= 90
                        ? 'bg-emerald-500'
                        : vals.accuracy >= 75
                          ? 'bg-amber-500'
                          : 'bg-rose-500'
                    }`}
                    style={{ width: `${vals.accuracy}%` }}
                  />
                </div>
              </div>
            ))}
          </div>
        </div>

        <div className="space-y-4">
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm">
            <h2 className="text-sm font-semibold text-slate-900">By File Type</h2>
            <table className="mt-3 min-w-full divide-y divide-slate-100 text-xs">
              <thead className="text-left text-slate-500">
                <tr>
                  <th className="py-2">Type</th>
                  <th className="py-2 text-right">Docs</th>
                  <th className="py-2 text-right">Avg Time</th>
                  <th className="py-2 text-right">Accuracy</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-100 font-mono">
                {Object.entries(report.by_file_type).map(([ft, v]) => (
                  <tr key={ft}>
                    <td className="py-2 font-semibold uppercase text-slate-800">{ft}</td>
                    <td className="py-2 text-right tabular-nums">{v.count}</td>
                    <td className="py-2 text-right tabular-nums">{Math.round(v.avg_ms)} ms</td>
                    <td className="py-2 text-right tabular-nums">{v.field_accuracy}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          {report.scalability_benchmark && (
            <div className="rounded-xl border border-indigo-200 bg-indigo-50 p-5">
              <div className="flex items-center gap-2 text-sm font-semibold text-indigo-900">
                <Gauge className="h-4 w-4" /> High-Volume PDF Throughput Benchmark
              </div>
              <pre className="mt-2 whitespace-pre-wrap font-mono text-xs text-indigo-800">
                {JSON.stringify(report.scalability_benchmark, null, 2)}
              </pre>
            </div>
          )}
        </div>
      </div>

      {/* Per-document table */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm">
        <div className="border-b border-slate-200 px-5 py-3.5">
          <h2 className="text-sm font-semibold text-slate-900">Per-Document Evaluation Results</h2>
        </div>
        <div className="overflow-x-auto">
          <table className="min-w-full divide-y divide-slate-200 text-left text-xs">
            <thead className="bg-slate-50 uppercase text-slate-500">
              <tr>
                <th className="px-4 py-2.5">File</th>
                <th className="px-3 py-2.5">Category</th>
                <th className="px-3 py-2.5">Status</th>
                <th className="px-3 py-2.5 text-right">Time</th>
                <th className="px-3 py-2.5 text-right">Accuracy</th>
                <th className="px-3 py-2.5">Issues / Notes</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {report.per_document_results.map((r) => (
                <tr key={r.filename}>
                  <td className="px-4 py-2 font-mono font-medium text-slate-900">{r.filename}</td>
                  <td className="px-3 py-2 text-slate-600">{r.category}</td>
                  <td className="px-3 py-2">
                    <StatusBadge status={r.status} />
                  </td>
                  <td className="px-3 py-2 text-right font-mono tabular-nums">
                    {r.processing_time_ms} ms
                  </td>
                  <td className="px-3 py-2 text-right font-mono tabular-nums">
                    {r.field_accuracy !== null ? `${r.field_accuracy}%` : '—'}
                  </td>
                  <td className="max-w-xs truncate px-3 py-2 text-slate-500">
                    {r.error ? r.error : r.issues_found.join(', ') || 'clean'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
    </div>
  );
}
