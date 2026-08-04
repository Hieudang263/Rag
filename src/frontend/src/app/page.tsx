"use client";

import { useEffect, useState, useRef } from 'react';
import { motion } from 'framer-motion';
import {
  Radio,
  ExternalLink,
  Inbox as InboxIcon,
  Search,
  FolderOpen,
  Cloud,
  Package,
  Mail,
  Send,
  MessageSquareText,
  ShieldAlert,
  CheckCircle2,
  FileText,
  BookOpen,
  Shuffle,
} from 'lucide-react';
import { DashboardStats } from '@/components/DashboardStats';
import { PipelineChart } from '@/components/PipelineChart';
import { RealtimeTable, PipelineEvent } from '@/components/RealtimeTable';
import { PipelineFlow } from '@/components/PipelineFlow';
import { SourceLogRow, SourceLogEntry } from '@/components/SourceLogRow';
import { ThemeToggle } from '@/components/ThemeToggle';
import AnimatedBackground from "@/components/AnimatedBackground";
import { GlassModeToggle } from '@/components/GlassModeToggle';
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
  { id: 'inbox', name: 'Local Inbox', desc: 'Watch folder (data/inbox)', icon: <FolderOpen className="w-4 h-4" /> },
  { id: 'gdrive', name: 'Google Drive', desc: 'Rclone Sync & Webhook', icon: <Cloud className="w-4 h-4" /> },
  { id: 's3', name: 'S3 Bucket', desc: 'LocalStack / AWS SQS', icon: <Package className="w-4 h-4" /> },
  { id: 'email', name: 'Email IMAP', desc: 'IMAP IDLE Auto Ingest', icon: <Mail className="w-4 h-4" /> },
  { id: 'telegram', name: 'Telegram Bot', desc: '@BotFather Webhook', icon: <Send className="w-4 h-4" /> },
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
      <AnimatedBackground />

      <main className="min-h-screen p-4 md:p-8 max-w-7xl mx-auto flex flex-col gap-6 relative z-10 text-ink">

        {/* Header */}
        <motion.header
          initial={{ opacity: 0, y: -20 }}
          animate={{ opacity: 1, y: 0 }}
          className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-line pb-5"
        >
          <div>
            <p className="text-[11px] font-mono uppercase tracking-[0.2em] text-mark-amber mb-1">
              // Pipeline Manifest — Live Monitor
            </p>
            <h1 className="text-2xl md:text-3xl font-mono font-bold tracking-tight text-ink">
              HoiBanTron AI Dual-Pipeline Dashboard
            </h1>
            <p className="text-ink-soft text-sm mt-1">
              Multi-source Ingestion Monitor &amp; User Chat RAG Triad Tracing System
            </p>
          </div>

          <div className="flex items-center gap-3">
            <ThemeToggle />
            <GlassModeToggle />
            <div className="flex items-center gap-2 px-3.5 py-1.5 rounded border border-line bg-panel">
              <Radio className={`w-3.5 h-3.5 ${isConnected ? 'text-mark-green' : 'text-mark-red'}`} />
              <span className="text-[11px] font-mono font-semibold text-ink">
                {isConnected ? 'LIVE WEBSOCKET' : 'RECONNECTING'}
              </span>
            </div>

            <a
              href="http://localhost:3000"
              target="_blank"
              rel="noreferrer"
              className="flex items-center gap-2 px-4 py-2 text-xs font-mono font-bold text-paper bg-ink rounded hover:opacity-90 transition"
            >
              <span>Launch OpenWebUI</span>
              <ExternalLink className="w-3.5 h-3.5" />
            </a>
          </div>
        </motion.header>

        {/* Tab Navigation */}
        <div className="flex gap-2 border-b border-line pb-2">
          <button
            onClick={() => setActiveTab('ingestion')}
            className={`px-4 py-2.5 text-xs font-mono font-semibold uppercase tracking-wide rounded transition flex items-center gap-2 ${
              activeTab === 'ingestion'
                ? 'bg-ink text-paper'
                : 'bg-panel text-ink-soft hover:text-ink border border-line'
            }`}
          >
            <InboxIcon className="w-4 h-4" />
            <span>Tab 1: Data Ingestion Pipeline (5 Nguồn Nằm Ngang)</span>
          </button>

          <button
            onClick={() => setActiveTab('rag')}
            className={`px-4 py-2.5 text-xs font-mono font-semibold uppercase tracking-wide rounded transition flex items-center gap-2 ${
              activeTab === 'rag'
                ? 'bg-ink text-paper'
                : 'bg-panel text-ink-soft hover:text-ink border border-line'
            }`}
          >
            <Search className="w-4 h-4" />
            <span>Tab 2: User Chat Data Flow &amp; Step Tracker</span>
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
              <h2 className="text-sm font-mono font-semibold uppercase tracking-wider text-ink">
                Giám Sát 5 Nguồn Thu Thập Dữ Liệu Real-time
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
            <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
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
            <div className="blueprint-panel p-6 rounded-lg bg-ink text-paper flex flex-col md:flex-row items-center justify-between gap-6">
              <div>
                <h3 className="text-lg font-mono font-semibold flex items-center gap-2">
                  <span>OpenWebUI User Data Flow Tracker</span>
                  <span className="text-[10px] bg-mark-green text-ink px-2 py-0.5 rounded-full uppercase font-bold">Realtime Monitor</span>
                </h3>
                <p className="text-sm text-paper/70 mt-1 max-w-2xl">
                  Theo dõi trực tiếp luồng dữ liệu của User khi chat qua OpenWebUI (`http://localhost:3000`) đi qua từng bước xử lý trong hệ thống RAG Hybrid.
                </p>
              </div>

              <a
                href="http://localhost:3000"
                target="_blank"
                rel="noreferrer"
                className="flex items-center gap-2 px-6 py-3 bg-mark-amber font-mono font-bold text-sm rounded text-ink hover:brightness-105 transition whitespace-nowrap"
              >
                Mở OpenWebUI Chat Window
                <ExternalLink className="w-4 h-4" />
              </a>
            </div>

            {/* User Data Flow & Step Tracker Timeline */}
            <div className="space-y-4">
              <h2 className="text-sm font-mono font-semibold uppercase tracking-wider text-ink flex items-center justify-between">
                <span>Tiến Trình Xử Lý Data User Theo Các Bước Hệ Thống (Step Flow)</span>
                <span className="text-[11px] font-normal normal-case text-ink-soft">Live Tracing via WebSocket</span>
              </h2>

              {ragTraces.length === 0 ? (
                <div className="blueprint-panel p-12 text-center bg-panel rounded-lg border border-line">
                  <MessageSquareText className="w-9 h-9 text-ink-soft mx-auto" />
                  <h4 className="font-semibold text-ink mt-3">Chưa có request chat nào từ User</h4>
                  <p className="text-sm text-ink-soft mt-1">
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
                        className="blueprint-panel bg-panel rounded-lg border border-line overflow-hidden"
                      >
                        {/* Header gộp: session + prompt 1 dòng + số liệu chính */}
                        <div className="px-5 py-3 border-b border-line bg-paper/60 flex flex-wrap items-center gap-x-4 gap-y-2">
                          <span className="px-2.5 py-1 bg-paper font-mono text-ink font-extrabold text-[11px] rounded border border-line shrink-0">
                            #{ragTraces.length - idx}
                          </span>
                          <span className="text-[11px] text-ink-soft font-mono shrink-0">
                            {new Date(trace.timestamp * 1000).toLocaleTimeString()}
                          </span>

                          {/* User prompt: thu gọn còn 1 dòng, xem đầy đủ qua tooltip */}
                          <p
                            className="flex-1 min-w-[200px] text-sm font-semibold text-ink truncate"
                            title={trace.user_prompt}
                          >
                            {trace.user_prompt}
                          </p>

                          <div className="flex items-center gap-3 text-[11px] font-mono font-semibold shrink-0">
                            <span className="text-ink-soft">
                              score <strong className="text-ink">{trace.top_score}</strong>
                            </span>
                            <span className="text-ink-soft">
                              <strong className="text-ink">{trace.latency_ms}</strong> ms
                            </span>
                            <span className={`flex items-center gap-1 px-2 py-0.5 rounded-full text-[10px] font-bold border ${
                              isBlocked
                                ? 'bg-mark-red/10 text-mark-red border-mark-red/30'
                                : 'bg-mark-green/10 text-mark-green border-mark-green/30'
                            }`}>
                              {isBlocked ? <ShieldAlert className="w-3 h-3" /> : <CheckCircle2 className="w-3 h-3" />}
                              {isBlocked ? 'Blocked' : 'Answered'}
                            </span>
                          </div>
                        </div>

                        {/* Breadcrumb 6 bước — một dòng mỏng thay cho grid 6 ô */}
                        <div className="px-5 py-2 border-b border-line flex flex-wrap items-center gap-1.5 text-[10px] font-mono text-ink-soft">
                          <span className="px-2 py-0.5 rounded border border-line">1 INPUT</span>
                          <span className="text-line">›</span>
                          <span className="px-2 py-0.5 rounded border border-line">
                            2 MULTI-QUERY ({subQueries.length || 1})
                          </span>
                          <span className="text-line">›</span>
                          <span className="px-2 py-0.5 rounded border border-line">3 DENSE+BM25 RRF</span>
                          <span className="text-line">›</span>
                          <span className="px-2 py-0.5 rounded border border-line">4 BGE RERANK</span>
                          <span className="text-line">›</span>
                          <span className={`px-2 py-0.5 rounded border ${
                            isBlocked
                              ? 'border-mark-red text-mark-red'
                              : 'border-mark-green text-mark-green'
                          }`}>
                            5 GUARDRAIL {isBlocked ? '✗' : '✓'} {trace.top_score}
                          </span>
                          <span className="text-line">›</span>
                          <span className="px-2 py-0.5 rounded bg-ink text-paper border border-ink">
                            6 ANSWER ({sources.length} CHUNKS)
                          </span>
                        </div>

                        {/* NỘI DUNG CHÍNH: các chunk đã được trích dẫn */}
                        <div className="px-5 py-4">
                          {sources.length === 0 ? (
                            <p className="text-xs text-ink-soft italic py-2">
                              Không có chunk nào được trích dẫn{isBlocked ? ' (guardrail chặn trước khi gọi LLM)' : ''}.
                            </p>
                          ) : (
                            <>
                              <div className="flex items-center justify-between mb-2.5">
                                <span className="text-[11px] font-mono font-bold text-ink-soft uppercase tracking-wider flex items-center gap-1.5">
                                  <BookOpen className="w-3.5 h-3.5" />
                                  Chunk Được Trích Dẫn
                                </span>
                                <span className="text-[11px] text-ink-soft font-mono">
                                  {sources.length} chunks · {uniqueDocs} tài liệu · top {(sources[0].score * 100).toFixed(1)}%
                                </span>
                              </div>

                              <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
                                {sources.map((src, sidx) => (
                                  <div
                                    key={src.chunk_id || sidx}
                                    className="p-3 bg-paper/60 rounded border border-line space-y-2"
                                  >
                                    <div className="flex items-center gap-2 text-[11px]">
                                      <span className="shrink-0 w-5 h-5 flex items-center justify-center rounded bg-ink text-paper font-bold font-mono text-[10px]">
                                        {sidx + 1}
                                      </span>
                                      <FileText className="w-3.5 h-3.5 text-ink-soft shrink-0" />
                                      <span
                                        className="flex-1 min-w-0 truncate font-bold text-ink"
                                        title={src.source_file}
                                      >
                                        {src.source_file}
                                      </span>
                                      {src.chunk_id && (
                                        <span
                                          className="shrink-0 font-mono text-[10px] text-ink-soft"
                                          title={`chunk_id: ${src.chunk_id}\ndoc_id: ${src.doc_id}`}
                                        >
                                          {src.chunk_id.slice(0, 8)}
                                        </span>
                                      )}
                                    </div>

                                    {/* Thanh score trực quan thay cho con số đơn lẻ */}
                                    <div className="flex items-center gap-2">
                                      <div className="flex-1 h-1.5 rounded-full bg-line overflow-hidden">
                                        <div
                                          className="h-full rounded-full bg-mark-amber"
                                          style={{ width: `${Math.max(0, Math.min(100, src.score * 100))}%` }}
                                        />
                                      </div>
                                      <span className="text-[11px] font-mono font-extrabold text-ink shrink-0">
                                        {(src.score * 100).toFixed(1)}%
                                      </span>
                                    </div>

                                    <details className="group">
                                      <summary className="cursor-pointer list-none text-[11px] text-ink-soft italic line-clamp-2 group-open:line-clamp-none bg-panel p-2 rounded border border-line">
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
                            <details className="rounded-lg border border-line bg-paper/60 overflow-hidden">
                              <summary className="cursor-pointer px-3 py-2 text-[11px] font-mono font-bold text-ink-soft uppercase tracking-wider flex items-center gap-1.5">
                                <Shuffle className="w-3.5 h-3.5" />
                                {subQueries.length} câu hỏi phụ (Multi-Query)
                              </summary>
                              <div className="px-3 pb-3 space-y-1">
                                {subQueries.map((sq, sidx) => (
                                  <div key={sidx} className="text-xs text-ink bg-panel p-2 rounded border border-line">
                                    {sq}
                                  </div>
                                ))}
                              </div>
                            </details>
                          )}

                          <details className="rounded-lg border border-line bg-ink overflow-hidden">
                            <summary className="cursor-pointer px-3 py-2 text-[11px] font-mono font-bold text-paper/70 uppercase tracking-wider">
                              Câu trả lời AI ({trace.confidence})
                            </summary>
                            <p className="px-3 pb-3 text-xs leading-relaxed whitespace-pre-wrap text-paper max-h-48 overflow-y-auto">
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
