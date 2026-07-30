"use client";

import { useEffect, useState, useRef } from 'react';
import { motion } from 'framer-motion';
import { DashboardStats } from '@/components/DashboardStats';
import { PipelineChart } from '@/components/PipelineChart';
import { RealtimeTable, PipelineEvent } from '@/components/RealtimeTable';
import { PipelineFlow } from '@/components/PipelineFlow';
import { SourceLogRow, SourceLogEntry } from '@/components/SourceLogRow';

export interface RagTraceEvent {
  event_type: 'rag_trace';
  timestamp: number;
  user_prompt: string;
  sub_queries: string[];
  top_score: number;
  guardrail_blocked: boolean;
  sources: Array<{
    source_file: string;
    // Backend (`rag_service._build_sources`) gửi sẵn 2 field này — dùng để chỉ
    // đúng chunk nào của tài liệu nào đã được trích dẫn.
    doc_id: string;
    chunk_id: string;
    score: number;
    excerpt: string;
  }>;
  answer: string;
  latency_ms: number;
  confidence: string;
}

const SOURCES = [
  { id: 'inbox', name: 'Local Inbox', desc: 'Watch folder (data/inbox)', icon: '📁', color: 'from-blue-500 to-cyan-500' },
  { id: 'gdrive', name: 'Google Drive', desc: 'Rclone Sync & Webhook', icon: '☁️', color: 'from-emerald-500 to-teal-500' },
  { id: 's3', name: 'S3 Bucket', desc: 'LocalStack / AWS SQS', icon: '🪣', color: 'from-amber-500 to-orange-500' },
  { id: 'email', name: 'Email IMAP', desc: 'IMAP IDLE Auto Ingest', icon: '✉️', color: 'from-purple-500 to-indigo-500' },
  { id: 'telegram', name: 'Telegram Bot', desc: '@BotFather Webhook', icon: '✈️', color: 'from-pink-500 to-rose-500' },
];

export default function Dashboard() {
  const [activeTab, setActiveTab] = useState<'ingestion' | 'rag'>('ingestion');
  const [documents, setDocuments] = useState<Record<string, PipelineEvent>>({});
  const [sourceLogs, setSourceLogs] = useState<Record<string, SourceLogEntry[]>>({
    inbox: [],
    gdrive: [],
    s3: [],
    email: [],
    telegram: [],
  });
  const [activeSource, setActiveSource] = useState<string | null>(null);
  const [ragTraces, setRagTraces] = useState<RagTraceEvent[]>([]);
  const [isConnected, setIsConnected] = useState(false);
  const ws = useRef<WebSocket | null>(null);

  useEffect(() => {
    const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
    const wsUrl = process.env.NODE_ENV === 'development'
      ? `ws://localhost:8000/ws/pipeline-status`
      : `${protocol}//${window.location.host}/ws/pipeline-status`;

    ws.current = new WebSocket(wsUrl);

    ws.current.onopen = () => setIsConnected(true);
    ws.current.onclose = () => setIsConnected(false);

    ws.current.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);

        // Check if event is RAG trace
        if (data && data.event_type === 'rag_trace') {
          setRagTraces(prev => [data, ...prev.slice(0, 19)]);
          return;
        }

        // Handle file ingestion event
        if (data && (data.file_path || data.filename)) {
          const filePath = data.file_path || data.filename || `file_${Date.now()}`;
          const fileEvent: PipelineEvent = {
            file_path: filePath,
            filename: data.filename || (filePath ? filePath.split('/').pop() : 'document'),
            status: data.status || 'processing',
            step: data.step || 'read_and_parse',
            timestamp: data.timestamp || Date.now() / 1000,
            details: data
          };

          setDocuments(prev => ({
            ...prev,
            [filePath]: fileEvent
          }));

          const src = data.source || 'inbox';
          setActiveSource(src);
          setTimeout(() => setActiveSource(null), 2500);

          const timeStr = new Date((data.timestamp || Date.now() / 1000) * 1000).toLocaleTimeString();
          // Giữ từng phần riêng (thay vì gộp thành 1 chuỗi) để hàng log render
          // được thành các cột thẳng hàng và tô màu theo status.
          const logItem: SourceLogEntry = {
            time: timeStr,
            filename: fileEvent.filename,
            stage: data.stage || data.status || 'OK',
            message: data.message || '',
            status: data.status || 'info',
            filePath,
          };

          setSourceLogs(prev => ({
            ...prev,
            [src]: [logItem, ...(prev[src] || []).slice(0, 29)]
          }));
        }
      } catch (err) {
        console.error("Failed to parse WS message", err);
      }
    };

    return () => {
      ws.current?.close();
    };
  }, []);

  const docList = Object.values(documents).sort((a, b) => b.timestamp - a.timestamp);

  const stats = {
    total: docList.length,
    processing: docList.filter(d => d.status === 'processing' || d.status === 'queued').length,
    success: docList.filter(d => d.status === 'success' || d.status === 'ok').length,
    failed: docList.filter(d => d.status === 'failed').length,
  };

  const chartEvents = docList.map(d => ({
    timestamp: d.timestamp,
    status: d.status
  }));

  return (
    <>
      <div className="cyber-background" />

      <main className="min-h-screen p-4 md:p-8 max-w-7xl mx-auto flex flex-col gap-6 relative z-10 text-slate-800">

        {/* Header */}
        <motion.header
          initial={{ opacity: 0, y: -20 }}
          animate={{ opacity: 1, y: 0 }}
          className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-slate-200/60 pb-5"
        >
          <div>
            <h1 className="text-3xl md:text-4xl font-extrabold tracking-tight bg-gradient-to-r from-cyan-600 via-indigo-600 to-purple-600 bg-clip-text text-transparent">
              HoiBanTron AI Dual-Pipeline Dashboard
            </h1>
            <p className="text-slate-500 text-sm mt-1">
              Multi-source Ingestion Monitor & User Chat RAG Triad Tracing System
            </p>
          </div>

          <div className="flex items-center gap-4">
            <div className="flex items-center gap-2 px-3.5 py-1.5 rounded-full bg-white/80 border border-slate-200 shadow-sm backdrop-blur">
              <div className={`w-2.5 h-2.5 rounded-full ${isConnected ? 'bg-emerald-500 animate-pulse' : 'bg-red-500'}`} />
              <span className="text-xs font-semibold text-slate-700">
                {isConnected ? 'LIVE WEBSOCKET' : 'RECONNECTING'}
              </span>
            </div>

            <a
              href="http://localhost:3000"
              target="_blank"
              rel="noreferrer"
              className="flex items-center gap-2 px-4 py-2 text-xs font-bold text-white bg-gradient-to-r from-indigo-600 to-purple-600 rounded-lg shadow hover:opacity-90 transition"
            >
              <span>💬 Launch OpenWebUI</span>
            </a>
          </div>
        </motion.header>

        {/* Tab Navigation */}
        <div className="flex gap-3 border-b border-slate-200 pb-2">
          <button
            onClick={() => setActiveTab('ingestion')}
            className={`px-5 py-2.5 text-sm font-bold rounded-xl transition flex items-center gap-2 ${
              activeTab === 'ingestion'
                ? 'bg-gradient-to-r from-cyan-600 to-blue-600 text-white shadow-md'
                : 'bg-white/70 text-slate-600 hover:bg-white hover:text-slate-900 border border-slate-200'
            }`}
          >
            <span>📥 Tab 1: Data Ingestion Pipeline (5 Nguồn Nằm Ngang)</span>
          </button>

          <button
            onClick={() => setActiveTab('rag')}
            className={`px-5 py-2.5 text-sm font-bold rounded-xl transition flex items-center gap-2 ${
              activeTab === 'rag'
                ? 'bg-gradient-to-r from-purple-600 to-indigo-600 text-white shadow-md'
                : 'bg-white/70 text-slate-600 hover:bg-white hover:text-slate-900 border border-slate-200'
            }`}
          >
            <span>🔍 Tab 2: User Chat Data Flow & Step Tracker</span>
          </button>
        </div>

        {/* Tab 1: Data Ingestion Pipeline */}
        {activeTab === 'ingestion' && (
          <motion.div
            initial={{ opacity: 0, y: 15 }}
            animate={{ opacity: 1, y: 0 }}
            className="space-y-8"
          >
            {/* Dashboard Overall Stats */}
            <DashboardStats stats={stats} />

            {/* 5 Data Sources Live Horizontal Grid */}
            <div className="space-y-4">
              <h2 className="text-xl font-bold text-slate-800 flex items-center gap-2">
                <span>🌐 Giám Sát 5 Nguồn Thu Thập Dữ Liệu Real-time</span>
              </h2>

              {/* 5 hàng ngang: mỗi nguồn chiếm trọn chiều rộng để log dễ đọc */}
              <div className="flex flex-col gap-3">
                {SOURCES.map((src) => (
                  <SourceLogRow
                    key={src.id}
                    source={src}
                    logs={sourceLogs[src.id] || []}
                    isActive={activeSource === src.id}
                  />
                ))}
              </div>
            </div>

            {/* Luồng document — ngay bên dưới 5 nguồn */}
            <PipelineFlow documents={docList} />

            {/* Chart and Realtime Table */}
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-8">
              <div className="lg:col-span-1">
                <PipelineChart events={chartEvents} />
              </div>
              <div className="lg:col-span-2">
                <RealtimeTable documents={docList} />
              </div>
            </div>
          </motion.div>
        )}

        {/* Tab 2: User Chat & RAG Monitoring */}
        {activeTab === 'rag' && (
          <motion.div
            initial={{ opacity: 0, y: 15 }}
            animate={{ opacity: 1, y: 0 }}
            className="space-y-6"
          >
            {/* OpenWebUI Integration Banner */}
            <div className="p-6 rounded-2xl bg-gradient-to-r from-indigo-900 via-purple-900 to-slate-900 text-white shadow-xl flex flex-col md:flex-row items-center justify-between gap-6">
              <div>
                <h3 className="text-xl font-bold flex items-center gap-2">
                  <span>🤖 OpenWebUI User Data Flow Tracker</span>
                  <span className="text-xs bg-emerald-500 text-white px-2 py-0.5 rounded-full uppercase">Realtime Monitor</span>
                </h3>
                <p className="text-sm text-slate-300 mt-1 max-w-2xl">
                  Theo dõi trực tiếp luồng dữ liệu của User khi chat qua OpenWebUI (`http://localhost:3000`) đi qua từng bước xử lý trong hệ thống RAG Hybrid.
                </p>
              </div>

              <a
                href="http://localhost:3000"
                target="_blank"
                rel="noreferrer"
                className="px-6 py-3 bg-gradient-to-r from-cyan-500 to-blue-500 font-bold rounded-xl text-white shadow-lg hover:brightness-110 transition whitespace-nowrap"
              >
                Mở OpenWebUI Chat Window ↗
              </a>
            </div>

            {/* User Data Flow & Step Tracker Timeline */}
            <div className="space-y-4">
              <h2 className="text-xl font-bold text-slate-800 flex items-center justify-between">
                <span>🔄 Tiến Trình Xử Lý Data User Theo Các Bước Hệ Thống (Step Flow)</span>
                <span className="text-xs font-normal text-slate-500">Live Tracing via WebSocket</span>
              </h2>

              {ragTraces.length === 0 ? (
                <div className="p-12 text-center bg-white/80 rounded-2xl border border-slate-200 shadow-sm">
                  <span className="text-4xl">💬</span>
                  <h4 className="font-bold text-slate-700 mt-3">Chưa có request chat nào từ User</h4>
                  <p className="text-sm text-slate-500 mt-1">
                    Khi user gửi câu hỏi trên OpenWebUI, luồng data xử lý theo 6 bước hệ thống sẽ tự động xuất hiện ở đây.
                  </p>
                </div>
              ) : (
                <div className="space-y-6">
                  {ragTraces.map((trace, idx) => {
                    const isBlocked = trace.guardrail_blocked;
                    const sources = trace.sources || [];
                    const subQueries = trace.sub_queries || [];
                    const uniqueDocs = new Set(sources.map((s) => s.source_file)).size;

                    return (
                      <motion.div
                        key={idx}
                        initial={{ opacity: 0, y: 10 }}
                        animate={{ opacity: 1, y: 0 }}
                        className="bg-white rounded-2xl border border-slate-200 shadow-md overflow-hidden"
                      >
                        {/* Header gộp: session + prompt 1 dòng + số liệu chính */}
                        <div className="px-5 py-3 border-b border-slate-100 bg-slate-50/60 flex flex-wrap items-center gap-x-4 gap-y-2">
                          <span className="px-2.5 py-1 bg-indigo-50 font-mono text-indigo-700 font-extrabold text-[11px] rounded-lg border border-indigo-200 shrink-0">
                            #{ragTraces.length - idx}
                          </span>
                          <span className="text-[11px] text-slate-500 font-mono shrink-0">
                            {new Date(trace.timestamp * 1000).toLocaleTimeString()}
                          </span>

                          {/* User prompt: thu gọn còn 1 dòng, xem đầy đủ qua tooltip */}
                          <p
                            className="flex-1 min-w-[200px] text-sm font-semibold text-slate-900 truncate"
                            title={trace.user_prompt}
                          >
                            💬 {trace.user_prompt}
                          </p>

                          <div className="flex items-center gap-3 text-[11px] font-semibold shrink-0">
                            <span className="text-slate-500">
                              score <strong className="text-indigo-600 font-mono">{trace.top_score}</strong>
                            </span>
                            <span className="text-slate-500">
                              <strong className="text-purple-600 font-mono">{trace.latency_ms}</strong> ms
                            </span>
                            <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                              isBlocked
                                ? 'bg-red-100 text-red-700 border border-red-200'
                                : 'bg-emerald-100 text-emerald-700 border border-emerald-200'
                            }`}>
                              {isBlocked ? '🛡️ Blocked' : '✅ Answered'}
                            </span>
                          </div>
                        </div>

                        {/* Breadcrumb 6 bước — một dòng mỏng thay cho grid 6 ô */}
                        <div className="px-5 py-2 border-b border-slate-100 flex flex-wrap items-center gap-1.5 text-[10px] font-mono text-slate-500">
                          <span className="px-2 py-0.5 rounded bg-cyan-50 text-cyan-700 border border-cyan-100">1 Input</span>
                          <span className="text-slate-300">›</span>
                          <span className="px-2 py-0.5 rounded bg-blue-50 text-blue-700 border border-blue-100">
                            2 Multi-Query ({subQueries.length || 1})
                          </span>
                          <span className="text-slate-300">›</span>
                          <span className="px-2 py-0.5 rounded bg-purple-50 text-purple-700 border border-purple-100">3 Dense+BM25 RRF</span>
                          <span className="text-slate-300">›</span>
                          <span className="px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-100">4 BGE Rerank</span>
                          <span className="text-slate-300">›</span>
                          <span className={`px-2 py-0.5 rounded border ${
                            isBlocked
                              ? 'bg-red-50 text-red-700 border-red-200'
                              : 'bg-emerald-50 text-emerald-700 border-emerald-100'
                          }`}>
                            5 Guardrail {isBlocked ? '✗' : '✓'} {trace.top_score}
                          </span>
                          <span className="text-slate-300">›</span>
                          <span className="px-2 py-0.5 rounded bg-slate-900 text-emerald-400 border border-slate-800">
                            6 Answer ({sources.length} chunks)
                          </span>
                        </div>

                        {/* NỘI DUNG CHÍNH: các chunk đã được trích dẫn */}
                        <div className="px-5 py-4">
                          {sources.length === 0 ? (
                            <p className="text-xs text-slate-400 italic py-2">
                              Không có chunk nào được trích dẫn{isBlocked ? ' (guardrail chặn trước khi gọi LLM)' : ''}.
                            </p>
                          ) : (
                            <>
                              <div className="flex items-center justify-between mb-2.5">
                                <span className="text-[11px] font-bold text-slate-600 uppercase tracking-wider">
                                  📚 Chunk Được Trích Dẫn
                                </span>
                                <span className="text-[11px] text-slate-500 font-mono">
                                  {sources.length} chunks · {uniqueDocs} tài liệu · top {(sources[0].score * 100).toFixed(1)}%
                                </span>
                              </div>

                              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                                {sources.map((src, sidx) => (
                                  <div
                                    key={src.chunk_id || sidx}
                                    className="p-3 bg-slate-50 rounded-xl border border-slate-200 space-y-2"
                                  >
                                    <div className="flex items-center gap-2 text-[11px]">
                                      <span className="shrink-0 w-5 h-5 flex items-center justify-center rounded-md bg-indigo-100 text-indigo-700 font-bold font-mono">
                                        {sidx + 1}
                                      </span>
                                      <span
                                        className="flex-1 min-w-0 truncate font-bold text-slate-800"
                                        title={src.source_file}
                                      >
                                        📄 {src.source_file}
                                      </span>
                                      {src.chunk_id && (
                                        <span
                                          className="shrink-0 font-mono text-[10px] text-slate-400"
                                          title={`chunk_id: ${src.chunk_id}\ndoc_id: ${src.doc_id}`}
                                        >
                                          {src.chunk_id.slice(0, 8)}
                                        </span>
                                      )}
                                    </div>

                                    {/* Thanh score trực quan thay cho con số đơn lẻ */}
                                    <div className="flex items-center gap-2">
                                      <div className="flex-1 h-1.5 rounded-full bg-slate-200 overflow-hidden">
                                        <div
                                          className="h-full rounded-full bg-gradient-to-r from-cyan-500 to-indigo-600"
                                          style={{ width: `${Math.max(0, Math.min(100, src.score * 100))}%` }}
                                        />
                                      </div>
                                      <span className="text-[11px] font-mono font-extrabold text-indigo-600 shrink-0">
                                        {(src.score * 100).toFixed(1)}%
                                      </span>
                                    </div>

                                    <details className="group">
                                      <summary className="cursor-pointer list-none text-[11px] text-slate-600 italic line-clamp-2 group-open:line-clamp-none bg-white p-2 rounded border border-slate-100">
                                        &quot;{src.excerpt}&quot;
                                      </summary>
                                    </details>
                                  </div>
                                ))}
                              </div>
                            </>
                          )}
                        </div>

                        {/* Chi tiết phụ — mặc định đóng để card gọn */}
                        <div className="px-5 pb-4 space-y-2">
                          {subQueries.length > 0 && (
                            <details className="rounded-xl border border-slate-200 bg-slate-50 overflow-hidden">
                              <summary className="cursor-pointer px-3 py-2 text-[11px] font-bold text-indigo-600 uppercase tracking-wider">
                                🔀 {subQueries.length} câu hỏi phụ (Multi-Query)
                              </summary>
                              <div className="px-3 pb-3 space-y-1">
                                {subQueries.map((sq, sidx) => (
                                  <div key={sidx} className="text-xs text-slate-700 bg-white p-2 rounded border border-slate-200">
                                    🔹 {sq}
                                  </div>
                                ))}
                              </div>
                            </details>
                          )}

                          <details className="rounded-xl border border-slate-800 bg-slate-900 overflow-hidden">
                            <summary className="cursor-pointer px-3 py-2 text-[11px] font-bold text-slate-400 uppercase tracking-wider">
                              💬 Câu trả lời AI ({trace.confidence})
                            </summary>
                            <p className="px-3 pb-3 text-xs leading-relaxed whitespace-pre-wrap text-slate-100 max-h-48 overflow-y-auto">
                              {trace.answer}
                            </p>
                          </details>
                        </div>
                      </motion.div>
                    );
                  })}
                </div>
              )}
            </div>
          </motion.div>
        )}

      </main>
    </>
  );
}


