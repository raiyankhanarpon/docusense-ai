import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  AlertCircle,
  ArrowRight,
  CheckCircle2,
  FileUp,
  Loader2,
  UploadCloud,
  XCircle,
} from 'lucide-react';
import { api, ApiError } from '../api';
import type { DocumentStatus } from '../types';
import { formatBytes, StatusBadge } from './StatusBadge';

interface TrackedUpload {
  document_id: string;
  job_id: string;
  filename: string;
  warning?: string | null;
  duplicate_of?: string | null;
  status: DocumentStatus['status'];
  stage: string;
  progress: number;
  error_message?: string | null;
  processing_time_ms?: number | null;
}

interface Props {
  onUploaded: () => void;
  onSelectDoc: (id: string) => void;
}

export function UploadView({ onUploaded, onSelectDoc }: Props) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [dragging, setDragging] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [selectedFiles, setSelectedFiles] = useState<File[]>([]);
  const [tracked, setTracked] = useState<TrackedUpload[]>([]);
  const [rejected, setRejected] = useState<{ filename: string; error: string }[]>([]);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const addFiles = useCallback((files: FileList | File[]) => {
    const arr = Array.from(files);
    setSelectedFiles((prev) => [...prev, ...arr]);
    setErrorMsg(null);
  }, []);

  const handleUpload = async () => {
    if (!selectedFiles.length) return;
    setUploading(true);
    setErrorMsg(null);
    setRejected([]);
    try {
      const res = await api.uploadFiles(selectedFiles);
      setRejected(res.rejected || []);
      const newTracked: TrackedUpload[] = res.accepted.map((a) => ({
        document_id: a.document_id,
        job_id: a.job_id,
        filename: a.filename,
        warning: a.error,
        duplicate_of: a.duplicate_of,
        status: 'queued',
        stage: 'queued',
        progress: 0,
      }));
      setTracked((prev) => [...newTracked, ...prev]);
      setSelectedFiles([]);
      onUploaded();
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setUploading(false);
    }
  };

  // Poll active background jobs every 1 second
  useEffect(() => {
    const active = tracked.filter(
      (t) => t.status === 'queued' || t.status === 'processing'
    );
    if (active.length === 0) return;

    const timer = setInterval(async () => {
      let changed = false;
      const updates = await Promise.all(
        active.map(async (t) => {
          try {
            return { ok: true as const, data: await api.getDocumentStatus(t.document_id) };
          } catch (err) {
            if (err instanceof ApiError && err.status === 404) {
              return {
                ok: false as const,
                document_id: t.document_id,
                error: 'Document is no longer on the server (instance restarted or redeployed). Please upload it again.',
              };
            }
            return null;
          }
        })
      );

      setTracked((prev) =>
        prev.map((item) => {
          const hit = updates.find(
            (u) =>
              u &&
              (u.ok ? u.data.id === item.document_id : u.document_id === item.document_id)
          );
          if (!hit) return item;
          if (!hit.ok) {
            changed = true;
            return {
              ...item,
              status: 'failed',
              stage: 'failed',
              progress: 100,
              error_message: hit.error,
            };
          }
          const upd = hit.data;
          if (
            upd.status !== item.status ||
            upd.progress !== item.progress ||
            upd.stage !== item.stage
          ) {
            changed = true;
          }
          return {
            ...item,
            status: upd.status,
            stage: upd.stage,
            progress: upd.progress,
            error_message: upd.error_message,
            processing_time_ms: upd.processing_time_ms,
          };
        })
      );

      if (changed) onUploaded();
    }, 1000);

    return () => clearInterval(timer);
  }, [tracked, onUploaded]);

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-slate-900">Upload & Process Documents</h1>
        <p className="mt-1 text-sm text-slate-500">
          Drop multiple invoices, receipts, scanned PDFs, images (JPG, PNG, TIFF), Excel workbooks (XLSX, XLS), or CSV files.
          Processing runs asynchronously in background workers with live progress tracking.
        </p>
      </div>

      {/* Dropzone */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          setDragging(true);
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragging(false);
          if (e.dataTransfer.files?.length) addFiles(e.dataTransfer.files);
        }}
        onClick={() => inputRef.current?.click()}
        className={`cursor-pointer rounded-xl border-2 border-dashed p-12 text-center transition ${
          dragging
            ? 'border-indigo-500 bg-indigo-50/70'
            : 'border-slate-300 bg-white hover:border-indigo-400 hover:bg-slate-50'
        }`}
      >
        <input
          ref={inputRef}
          type="file"
          multiple
          accept=".pdf,.jpg,.jpeg,.png,.tif,.tiff,.xlsx,.xls,.csv"
          className="hidden"
          onChange={(e) => {
            if (e.target.files?.length) addFiles(e.target.files);
            e.target.value = '';
          }}
        />
        <div className="mx-auto flex h-14 w-14 items-center justify-center rounded-full bg-indigo-50 text-indigo-600">
          <UploadCloud className="h-7 w-7" />
        </div>
        <p className="mt-4 text-sm font-semibold text-slate-900">
          Click to select files or drag and drop here
        </p>
        <p className="mt-1 text-xs text-slate-500">
          PDF · JPG · PNG · TIFF (multi-frame) · XLSX (multi-sheet) · XLS · CSV — up to 50 MB per file
        </p>
      </div>

      {errorMsg && (
        <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-sm text-rose-700">
          <XCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{errorMsg}</span>
        </div>
      )}

      {/* Pending queue before upload */}
      {selectedFiles.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="flex items-center justify-between border-b border-slate-200 px-5 py-3.5">
            <span className="text-sm font-semibold text-slate-900">
              Ready to upload ({selectedFiles.length} file{selectedFiles.length > 1 ? 's' : ''})
            </span>
            <div className="flex gap-2">
              <button
                onClick={() => setSelectedFiles([])}
                className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50"
              >
                Clear
              </button>
              <button
                onClick={handleUpload}
                disabled={uploading}
                className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-4 py-1.5 text-xs font-medium text-white hover:bg-indigo-700 disabled:opacity-50"
              >
                {uploading ? (
                  <Loader2 className="h-3.5 w-3.5 animate-spin" />
                ) : (
                  <FileUp className="h-3.5 w-3.5" />
                )}
                Start Processing
              </button>
            </div>
          </div>
          <ul className="divide-y divide-slate-100">
            {selectedFiles.map((f, idx) => (
              <li key={`${f.name}-${idx}`} className="flex items-center justify-between px-5 py-2.5 text-sm">
                <span className="truncate font-medium text-slate-800">{f.name}</span>
                <div className="flex items-center gap-3">
                  <span className="font-mono text-xs text-slate-500">{formatBytes(f.size)}</span>
                  <button
                    onClick={() => setSelectedFiles((prev) => prev.filter((_, i) => i !== idx))}
                    className="text-xs text-rose-600 hover:underline"
                  >
                    Remove
                  </button>
                </div>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Rejected files */}
      {rejected.length > 0 && (
        <div className="rounded-xl border border-rose-200 bg-rose-50 p-4">
          <p className="text-sm font-semibold text-rose-800">Rejected files ({rejected.length})</p>
          <ul className="mt-2 space-y-1 text-xs text-rose-700">
            {rejected.map((r, i) => (
              <li key={i}>
                <span className="font-medium">{r.filename}:</span> {r.error}
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Live processing tracker */}
      {tracked.length > 0 && (
        <div className="rounded-xl border border-slate-200 bg-white shadow-sm">
          <div className="border-b border-slate-200 px-5 py-3.5">
            <h2 className="text-sm font-semibold text-slate-900">
              Live Processing Monitor ({tracked.length})
            </h2>
          </div>
          <div className="divide-y divide-slate-100">
            {tracked.map((t) => (
              <div key={t.document_id} className="space-y-2 px-5 py-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-slate-900">{t.filename}</p>
                    <p className="mt-0.5 text-xs text-slate-500">
                      Stage: <span className="font-mono text-slate-700">{t.stage}</span>
                      {t.processing_time_ms ? ` · ${t.processing_time_ms} ms` : ''}
                    </p>
                  </div>
                  <div className="flex items-center gap-3">
                    <StatusBadge status={t.status} />
                    {(t.status === 'completed' || t.status === 'needs_review' || t.status === 'failed') && (
                      <button
                        onClick={() => onSelectDoc(t.document_id)}
                        className="inline-flex items-center gap-1 text-xs font-medium text-indigo-600 hover:text-indigo-800"
                      >
                        Inspect <ArrowRight className="h-3.5 w-3.5" />
                      </button>
                    )}
                  </div>
                </div>
                <div className="h-2 w-full overflow-hidden rounded-full bg-slate-100">
                  <div
                    className={`h-full rounded-full transition-all duration-300 ${
                      t.status === 'failed'
                        ? 'bg-rose-500'
                        : t.status === 'needs_review'
                          ? 'bg-amber-500'
                          : t.status === 'completed'
                            ? 'bg-emerald-500'
                            : 'bg-indigo-600'
                    }`}
                    style={{ width: `${t.progress}%` }}
                  />
                </div>
                {t.warning && (
                  <p className="flex items-center gap-1.5 text-xs text-amber-700">
                    <AlertCircle className="h-3.5 w-3.5" /> {t.warning}
                  </p>
                )}
                {t.duplicate_of && (
                  <p className="flex items-center gap-1.5 text-xs text-amber-700">
                    <AlertCircle className="h-3.5 w-3.5" /> Identical file hash already exists in system (flagged during validation).
                  </p>
                )}
                {t.error_message && (
                  <p className="flex items-center gap-1.5 text-xs text-rose-700">
                    <XCircle className="h-3.5 w-3.5" /> {t.error_message}
                  </p>
                )}
                {t.status === 'completed' && (
                  <p className="flex items-center gap-1.5 text-xs text-emerald-700">
                    <CheckCircle2 className="h-3.5 w-3.5" /> Extracted, validated, indexed, and cross-verified cleanly.
                  </p>
                )}
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
