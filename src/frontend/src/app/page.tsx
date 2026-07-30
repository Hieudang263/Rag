"use client";

import { useEffect, useState, useRef } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { DashboardStats } from '@/components/DashboardStats';
import { PipelineChart } from '@/components/PipelineChart';
import { RealtimeTable, PipelineEvent } from '@/components/RealtimeTable';
import { PipelineFlow } from '@/components/PipelineFlow';
import { JobTracker } from '@/components/JobTracker';

export interface RagTraceEvent {
  event_type: 'rag_trace';
  timestamp: number;
  user_prompt: string;
  sub_queries: string[];
  top_score: number;
  guardrail_blocked: boolean;
  sources: Array<{
    source_file: string;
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
  const [sourceLogs, setSourceLogs] = useState<Record<string, Array<{ time: string; text: string; status: string }>>>({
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
          const logItem = {
            time: timeStr,
            text: `${filePath} [${data.stage || data.status || 'OK'}] - ${data.message || ''}`,
            status: data.status || 'info'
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
                <span>🌐 Giám Sát 5 Nguồn Thu Thập Dữ Liệu Real-time (Nằm Ngang)</span>
              </h2>

              <div className="grid grid-cols-1 md:grid-cols-5 gap-4">
                {SOURCES.map((src) => {
                  const isGlowing = activeSource === src.id;
                  const logs = sourceLogs[src.id] || [];
                  return (
                    <motion.div
                      key={src.id}
                      animate={{ scale: isGlowing ? 1.03 : 1 }}
                      className={`p-4 rounded-2xl border transition-all duration-300 backdrop-blur flex flex-col justify-between ${
                        isGlowing
                          ? 'bg-white border-cyan-500 shadow-xl ring-4 ring-cyan-400/30'
                          : 'bg-white/90 border-slate-200 shadow-sm hover:shadow-md'
                      }`}
                    >
                      <div>
                        <div className="flex items-center justify-between">
                          <span className="text-2xl">{src.icon}</span>
                          <span className={`text-[10px] uppercase font-extrabold px-2 py-0.5 rounded-full text-white bg-gradient-to-r ${src.color}`}>
                            {src.id}
                          </span>
                        </div>
                        <h3 className="font-bold text-slate-900 mt-2 text-sm">{src.name}</h3>
                        <p className="text-[11px] text-slate-500 mt-0.5 truncate" title={src.desc}>{src.desc}</p>
                      </div>

                      {/* Live Activity Log Box for Source (Bright / Light Theme) */}
                      <div className="mt-4 pt-3 border-t border-slate-200">
                        <div className="text-[11px] font-bold text-slate-700 mb-1.5 flex items-center justify-between">
                          <span>Live Logs (Màu Sáng)</span>
                          <span className="text-[10px] text-slate-500 font-mono">({logs.length})</span>
                        </div>
                        <div className="h-32 overflow-y-auto bg-slate-50 border border-slate-200/80 rounded-xl p-2.5 text-[10px] font-mono leading-relaxed space-y-1.5 text-slate-800 shadow-inner">
                          {logs.length === 0 ? (
                            <span className="text-slate-400 italic">Sẵn sàng chờ sự thay đổi...</span>
                          ) : (
                            logs.map((log, idx) => (
                              <div key={idx} className="border-b border-slate-200/60 pb-1 flex flex-col">
                                <span className="text-indigo-600 font-bold">[{log.time}]</span>
                                <span className="text-slate-700 break-words">{log.text}</span>
                              </div>
                            ))
                          )}
                        </div>
                      </div>
                    </motion.div>
                  );
                })}
              </div>
            </div>

            {/* Pipeline Visual Flow */}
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

            {/* Job Tracker */}
            <div className="pt-6 border-t border-slate-200">
              <JobTracker jobs={docList as any} isConnected={isConnected} />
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
                    return (
                      <motion.div
                        key={idx}
                        initial={{ opacity: 0, y: 10 }}
                        animate={{ opacity: 1, y: 0 }}
                        className="p-6 bg-white rounded-2xl border border-slate-200 shadow-md space-y-6"
                      >
                        {/* Session Header */}
                        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-100 pb-3">
                          <div className="flex items-center gap-3">
                            <span className="px-3 py-1 bg-indigo-50 font-mono text-indigo-700 font-extrabold text-xs rounded-lg border border-indigo-200">
                              Session #{ragTraces.length - idx}
                            </span>
                            <span className="text-xs text-slate-500 font-mono">
                              ⏰ {new Date(trace.timestamp * 1000).toLocaleTimeString()}
                            </span>
                          </div>

                          <div className="flex items-center gap-4 text-xs font-semibold">
                            <span className="text-slate-600">Top Cosine Score: <strong className="text-indigo-600 font-mono">{trace.top_score}</strong></span>
                            <span className="text-slate-600">Tổng Thời Gian: <strong className="text-purple-600 font-mono">{trace.latency_ms} ms</strong></span>
                            <span className={`px-2.5 py-0.5 rounded-full text-[11px] font-bold ${
                              isBlocked ? 'bg-red-100 text-red-700 border border-red-200' : 'bg-emerald-100 text-emerald-700 border border-emerald-200'
                            }`}>
                              {isBlocked ? '🛡️ Guardrail Blocked' : '✅ Completed Step 6'}
                            </span>
                          </div>
                        </div>

                        {/* 6-Step Visual System Pipeline Stepper */}
                        <div className="space-y-2">
                          <span className="text-xs font-bold text-slate-500 uppercase tracking-wider block">
                            Luồng Dữ Liệu User Đang Đi Qua Hệ Thống (System Pipeline Steps):
                          </span>

                          <div className="grid grid-cols-2 md:grid-cols-6 gap-2">
                            {/* Step 1: User Input */}
                            <div className="p-3 rounded-xl border bg-cyan-50 border-cyan-200 text-cyan-900 flex flex-col justify-between">
                              <div>
                                <span className="text-[10px] font-extrabold uppercase text-cyan-600 block">Bước 1: Input</span>
                                <span className="font-bold text-xs">📥 User Prompt</span>
                              </div>
                              <span className="text-[10px] text-cyan-700 mt-2 font-mono">OpenWebUI Received</span>
                            </div>

                            {/* Step 2: Multi-Query */}
                            <div className="p-3 rounded-xl border bg-blue-50 border-blue-200 text-blue-900 flex flex-col justify-between">
                              <div>
                                <span className="text-[10px] font-extrabold uppercase text-blue-600 block">Bước 2: Expansion</span>
                                <span className="font-bold text-xs">🔀 Multi-Query</span>
                              </div>
                              <span className="text-[10px] text-blue-700 mt-2 font-mono">{trace.sub_queries?.length || 1} Sub-Queries</span>
                            </div>

                            {/* Step 3: Hybrid Retrieval */}
                            <div className="p-3 rounded-xl border bg-purple-50 border-purple-200 text-purple-900 flex flex-col justify-between">
                              <div>
                                <span className="text-[10px] font-extrabold uppercase text-purple-600 block">Bước 3: Retrieval</span>
                                <span className="font-bold text-xs">🔍 Dense + BM25</span>
                              </div>
                              <span className="text-[10px] text-purple-700 mt-2 font-mono">Qdrant RRF Fusion</span>
                            </div>

                            {/* Step 4: Rerank */}
                            <div className="p-3 rounded-xl border bg-indigo-50 border-indigo-200 text-indigo-900 flex flex-col justify-between">
                              <div>
                                <span className="text-[10px] font-extrabold uppercase text-indigo-600 block">Bước 4: Reranking</span>
                                <span className="font-bold text-xs">🎯 Cross-Encoder</span>
                              </div>
                              <span className="text-[10px] text-indigo-700 mt-2 font-mono">BGE Reranker Base</span>
                            </div>

                            {/* Step 5: Guardrail */}
                            <div className={`p-3 rounded-xl border flex flex-col justify-between ${
                              isBlocked ? 'bg-red-50 border-red-300 text-red-900' : 'bg-emerald-50 border-emerald-200 text-emerald-900'
                            }`}>
                              <div>
                                <span className="text-[10px] font-extrabold uppercase block">Bước 5: Guardrail</span>
                                <span className="font-bold text-xs">{isBlocked ? '🛡️ Score < 0.65' : '🛡️ Score ≥ 0.65'}</span>
                              </div>
                              <span className="text-[10px] font-mono mt-2">{isBlocked ? 'Từ Chối Trả Lời' : 'Cho Phép Gọi LLM'}</span>
                            </div>

                            {/* Step 6: LLM Answer */}
                            <div className="p-3 rounded-xl border bg-slate-900 text-white flex flex-col justify-between">
                              <div>
                                <span className="text-[10px] font-extrabold uppercase text-slate-400 block">Bước 6: Answer</span>
                                <span className="font-bold text-xs">💬 Ollama LLM</span>
                              </div>
                              <span className="text-[10px] text-emerald-400 font-mono mt-2">{trace.sources?.length || 0} Sources Cited</span>
                            </div>
                          </div>
                        </div>

                        {/* Detail Accordion Panel */}
                        <div className="grid grid-cols-1 md:grid-cols-2 gap-4 pt-2 border-t border-slate-100">
                          {/* Left: User Prompt & Expanded Sub-queries */}
                          <div className="bg-slate-50 p-4 rounded-xl border border-slate-200/80 space-y-3">
                            <div>
                              <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider block mb-1">User Prompt (Câu Hỏi Ban Đầu)</span>
                              <p className="text-sm font-bold text-slate-900">{trace.user_prompt}</p>
                            </div>

                            {trace.sub_queries && trace.sub_queries.length > 0 && (
                              <div className="pt-2 border-t border-slate-200">
                                <span className="text-[11px] font-bold text-indigo-600 uppercase tracking-wider block mb-1">3 Câu Hỏi Phụ (Multi-Query Sub-queries)</span>
                                <div className="space-y-1">
                                  {trace.sub_queries.map((sq, sidx) => (
                                    <div key={sidx} className="text-xs text-slate-700 bg-white p-2 rounded border border-slate-200">
                                      🔹 {sq}
                                    </div>
                                  ))}
                                </div>
                              </div>
                            )}
                          </div>

                          {/* Right: AI Answer */}
                          <div className="bg-slate-900 text-slate-100 p-4 rounded-xl border border-slate-800 space-y-2">
                            <span className="text-[11px] font-bold text-slate-400 uppercase tracking-wider block">AI Response (Kết Quả Cuối Cùng)</span>
                            <p className="text-xs leading-relaxed whitespace-pre-wrap">{trace.answer}</p>
                          </div>
                        </div>

                        {/* Retrieved Sources Section */}
                        {trace.sources && trace.sources.length > 0 && (
                          <div className="pt-2 border-t border-slate-100">
                            <span className="text-[11px] font-bold text-slate-600 uppercase tracking-wider block mb-2">
                              📚 Các Đoạn Văn Bản Trích Dẫn Cho User (Retrieved Context Chunks)
                            </span>
                            <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
                              {trace.sources.map((src, sidx) => (
                                <div key={sidx} className="p-3 bg-slate-50 rounded-xl border border-slate-200 text-xs space-y-1">
                                  <div className="flex items-center justify-between font-bold text-slate-800 text-[11px]">
                                    <span className="truncate max-w-[160px]" title={src.source_file}>📄 {src.source_file}</span>
                                    <span className="text-indigo-600 font-mono font-extrabold">{(src.score * 100).toFixed(1)}%</span>
                                  </div>
                                  <p className="text-[11px] text-slate-600 italic line-clamp-3 bg-white p-2 rounded border border-slate-100">
                                    &quot;{src.excerpt}&quot;
                                  </p>
                                </div>
                              ))}
                            </div>
                          </div>
                        )}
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


