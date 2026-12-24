import React, { useCallback, useEffect, useState } from 'react';
import {
  BarChart3,
  FileStack,
  GitCompareArrows,
  LayoutDashboard,
  ScanText,
  Search,
  Upload,
} from 'lucide-react';
import { api } from './api';
import type { CrossVerification, DashboardStats, DocumentSummary, HealthInfo } from './types';
import { CrossVerifyView } from './components/CrossVerifyView';
import { DashboardView } from './components/DashboardView';
import { DocumentDetailView } from './components/DocumentDetailView';
import { DocumentsView } from './components/DocumentsView';
import { EvaluationView } from './components/EvaluationView';
import { SearchView } from './components/SearchView';
import { UploadView } from './components/UploadView';

type Tab = 'dashboard' | 'upload' | 'documents' | 'search' | 'cross-verify' | 'evaluation';

export default function App() {
  const [tab, setTab] = useState<Tab>('dashboard');
  const [selectedDocId, setSelectedDocId] = useState<string | null>(null);
  const [stats, setStats] = useState<DashboardStats | null>(null);
  const [health, setHealth] = useState<HealthInfo | null>(null);
  const [documents, setDocuments] = useState<DocumentSummary[]>([]);
  const [crossVerify, setCrossVerify] = useState<CrossVerification[]>([]);
  const [toast, setToast] = useState<string | null>(null);

  const showToast = (msg: string) => {
    setToast(msg);
    setTimeout(() => setToast(null), 3500);
  };

  const refreshAll = useCallback(async () => {
    try {
      const [s, d, cv, h] = await Promise.all([
        api.stats(),
        api.listDocuments(),
        api.listCrossVerify(),
        api.health(),
      ]);
      setStats(s);
      setDocuments(d);
      setCrossVerify(cv);
      setHealth(h);
    } catch {
      // Backend might be restarting; keep UI usable
    }
  }, []);

  useEffect(() => {
    refreshAll();
  }, [refreshAll]);

  // Auto-refresh when jobs are actively queued/processing
  useEffect(() => {
    const hasActive = documents.some(
      (d) => d.status === 'queued' || d.status === 'processing'
    );
    if (!hasActive) return;
    const t = setInterval(refreshAll, 2000);
    return () => clearInterval(t);
  }, [documents, refreshAll]);

  const handleSelectDoc = (id: string) => {
    setSelectedDocId(id);
  };

  const handleNavigate = (next: string) => {
    setSelectedDocId(null);
    setTab(next as Tab);
  };

  const handleReprocessFailed = async () => {
    const res = await api.reprocessAllFailed();
    showToast(`Re-queued ${res.requeued_count} failed document(s) for processing.`);
    refreshAll();
  };

  const handleReprocessOne = async (id: string) => {
    await api.reprocessDocument(id);
    showToast('Document re-queued for processing.');
    refreshAll();
  };

  const handleDeleteOne = async (id: string) => {
    await api.deleteDocument(id);
    showToast('Document deleted.');
    refreshAll();
  };

  const handleRunCrossVerify = async () => {
    const res = await api.runCrossVerify();
    setCrossVerify(res);
    showToast(`Cross-verification completed (${res.length} pair(s) analyzed).`);
    refreshAll();
  };

  const navItems: { id: Tab; label: string; icon: React.ComponentType<{ className?: string }>; badge?: number }[] = [
    { id: 'dashboard', label: 'Dashboard', icon: LayoutDashboard },
    { id: 'upload', label: 'Upload', icon: Upload },
    { id: 'documents', label: 'Documents', icon: FileStack, badge: stats?.total_documents },
    { id: 'search', label: 'Search', icon: Search },
    {
      id: 'cross-verify',
      label: 'Cross-Verify',
      icon: GitCompareArrows,
      badge: stats?.cross_verification_counts?.discrepancy || undefined,
    },
    { id: 'evaluation', label: 'Evaluation', icon: BarChart3 },
  ];

  return (
    <div className="min-h-screen bg-slate-50 text-slate-900">
      {/* Sidebar + Content */}
      <div className="flex min-h-screen">
        {/* Sidebar */}
        <aside className="hidden w-60 shrink-0 flex-col border-r border-slate-200 bg-white lg:flex">
          <div className="flex items-center gap-2.5 border-b border-slate-200 px-5 py-4">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-indigo-600 text-white shadow-sm">
              <ScanText className="h-5 w-5" />
            </div>
            <div>
              <p className="text-sm font-bold leading-tight text-slate-900">DocuSense AI</p>
              <p className="text-[11px] text-slate-500">Document Intelligence</p>
            </div>
          </div>

          <nav className="flex-1 space-y-1 p-3">
            {navItems.map((item) => {
              const Icon = item.icon;
              const active = !selectedDocId && tab === item.id;
              return (
                <button
                  key={item.id}
                  onClick={() => handleNavigate(item.id)}
                  className={`flex w-full items-center justify-between rounded-lg px-3 py-2 text-sm font-medium transition ${
                    active
                      ? 'bg-indigo-50 text-indigo-700'
                      : 'text-slate-600 hover:bg-slate-100 hover:text-slate-900'
                  }`}
                >
                  <span className="flex items-center gap-2.5">
                    <Icon className="h-4 w-4" />
                    {item.label}
                  </span>
                  {item.badge !== undefined && item.badge > 0 && (
                    <span
                      className={`rounded-full px-2 py-0.5 text-[11px] font-semibold tabular-nums ${
                        item.id === 'cross-verify'
                          ? 'bg-rose-100 text-rose-700'
                          : 'bg-slate-100 text-slate-600'
                      }`}
                    >
                      {item.badge}
                    </span>
                  )}
                </button>
              );
            })}
          </nav>

          {health && (
            <div className="border-t border-slate-200 p-4 text-[11px] text-slate-500">
              <div className="flex items-center gap-1.5 font-medium text-emerald-700">
                <span className="h-2 w-2 rounded-full bg-emerald-500" />
                API Connected (v{health.version})
              </div>
              <p className="mt-1 truncate font-mono text-[10px]">
                OCR: {health.ocr.active_engine}
              </p>
              <p className="truncate font-mono text-[10px]">
                LLM: {health.llm_provider}
              </p>
            </div>
          )}
        </aside>

        {/* Main */}
        <div className="flex min-w-0 flex-1 flex-col">
          {/* Mobile top nav */}
          <header className="flex items-center gap-2 overflow-x-auto border-b border-slate-200 bg-white px-4 py-2.5 lg:hidden">
            <span className="mr-2 font-bold text-indigo-600">DocuSense</span>
            {navItems.map((item) => (
              <button
                key={item.id}
                onClick={() => handleNavigate(item.id)}
                className={`whitespace-nowrap rounded-md px-2.5 py-1 text-xs font-medium ${
                  !selectedDocId && tab === item.id
                    ? 'bg-indigo-50 text-indigo-700'
                    : 'text-slate-600'
                }`}
              >
                {item.label}
              </button>
            ))}
          </header>

          <main className="mx-auto w-full max-w-7xl flex-1 p-5 sm:p-6">
            {selectedDocId ? (
              <DocumentDetailView
                documentId={selectedDocId}
                onBack={() => setSelectedDocId(null)}
                onChanged={refreshAll}
                onSelectDoc={handleSelectDoc}
              />
            ) : tab === 'dashboard' ? (
              <DashboardView
                stats={stats}
                health={health}
                onNavigate={handleNavigate}
                onSelectDoc={handleSelectDoc}
                onReprocessFailed={handleReprocessFailed}
                onRunCrossVerify={handleRunCrossVerify}
              />
            ) : tab === 'upload' ? (
              <UploadView onUploaded={refreshAll} onSelectDoc={handleSelectDoc} />
            ) : tab === 'documents' ? (
              <DocumentsView
                documents={documents}
                onSelectDoc={handleSelectDoc}
                onReprocess={handleReprocessOne}
                onDelete={handleDeleteOne}
                onReprocessFailed={handleReprocessFailed}
                onRefresh={refreshAll}
              />
            ) : tab === 'search' ? (
              <SearchView onSelectDoc={handleSelectDoc} />
            ) : tab === 'cross-verify' ? (
              <CrossVerifyView
                items={crossVerify}
                onRun={handleRunCrossVerify}
                onSelectDoc={handleSelectDoc}
              />
            ) : (
              <EvaluationView />
            )}
          </main>
        </div>
      </div>

      {/* Toast */}
      {toast && (
        <div className="fixed bottom-5 right-5 z-50 rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-medium text-white shadow-lg">
          {toast}
        </div>
      )}
    </div>
  );
}
