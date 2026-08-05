"use client";

import React, { useCallback, useEffect, useState, useRef } from 'react';
import { motion } from 'framer-motion';
import { DashboardStats } from '@/components/DashboardStats';
import { PipelineChart } from '@/components/PipelineChart';
import { RealtimeTable, PipelineEvent } from '@/components/RealtimeTable';
import { PipelineFlow } from '@/components/PipelineFlow';
import { SourceLogRow, SourceLogEntry } from '@/components/SourceLogRow';
import InboxFileManager from '@/components/InboxFileManager';
import {
  SystemHealthPanel,
  InfraService,
  ConnectorHealth,
  SemanticCacheStats,
  EffectiveConfig,
} from '@/components/SystemHealthPanel';
import { RagTriadChart, TriadPoint } from '@/components/RagTriadChart';
import { DlqPanel, DlqItem } from '@/components/DlqPanel';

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
  // Cấu hình thật của lượt chạy (backend `_publish_rag_trace` gửi kèm) — dùng để
  // render breadcrumb theo dữ liệu thay vì hardcode. Optional vì trace cũ chưa có.
  reranker_type?: string;
  reranker_model?: string;
  hybrid_enabled?: boolean;
  multi_query_used?: boolean;
}

/** Số liệu từ GET /metrics/basic — đổ vào lúc mở trang để dashboard không trống. */
export interface SystemMetrics {
  uptime: number;
  total_requests: number;
  error_requests: number;
  error_rate: number;
  last_ingest_job_status: string | null;
  vectors_count: number;
  // Số FILE duy nhất trong Qdrant (get_all_sources, đã gộp alias) — KHÁC
  // vectors_count (số chunk). Dùng cho thẻ Total, tách hẳn khỏi lịch sử job.
  total_documents: number | null;
}

/** 1 job ingest từ GET /jobs (khớp `JobDetailResponse` của routes/jobs.py).
 *  CỐ TÌNH tách khỏi PipelineEvent: job ≠ file — 1 job xử lý nhiều file, trộn
 *  chung sẽ làm các ô thống kê total/success/failed đếm sai. */
export interface JobItem {
  job_id: string;
  status: string;
  created_at: string;
  duration_seconds: number | null;
  docs_total: number;
  docs_processed: number;
  docs_failed: number;
  docs_skipped: number;
}

/** 1 file trong job, từ GET /jobs/{id}/files. Endpoint /jobs (list) trả
 *  `files: []` nên tên file phải lấy riêng — nạp theo yêu cầu lúc bấm mở rộng
 *  thay vì fetch sẵn cho mọi job (100 job = 100 request). */
export interface JobFile {
  filename: string;
  status: string;
}

/** Base URL của API: dev chạy Next riêng cổng 3001 nên phải trỏ tuyệt đối;
 *  production FastAPI serve static nên cùng origin. Khớp quy ước của WebSocket. */
const API_BASE = process.env.NODE_ENV === 'development' ? 'http://localhost:8000' : '';

/** fetch + timeout RIÊNG cho từng request (AbortSignal.timeout). Không có
 *  timeout riêng thì 1 endpoint bị treo (vd backend kẹt chờ Redis chết) sẽ
 *  giữ `fetch()` sống vô thời hạn — và vì hydrate() gộp nhiều fetch vào 1
 *  Promise.allSettled, cái treo đó kéo CẢ NHÓM đứng khựng theo (Promise.
 *  allSettled vẫn phải chờ MỌI promise settle, kể cả đã lỗi/timeout). Trả
 *  null khi lỗi/timeout thay vì throw, để không phá luồng Promise.allSettled. */
async function fetchJson(url: string, timeoutMs = 5000): Promise<any> {
  try {
    const res = await fetch(url, { signal: AbortSignal.timeout(timeoutMs) });
    return res.ok ? await res.json() : null;
  } catch {
    return null;
  }
}

/** Số job hiện mặc định, và trần cứng của endpoint (`Query(20, ge=1, le=100)`)
 *  — không thể lấy quá 100 dù bấm "Xem tất cả". */
const JOBS_COLLAPSED = 10;
const JOBS_MAX = 100;

const SOURCES = [
  { id: 'inbox', name: 'Local Inbox', desc: 'Watch folder (data/inbox)', icon: '📁', color: 'from-blue-500 to-cyan-500' },
  { id: 'gdrive', name: 'Google Drive', desc: 'Rclone Sync & Webhook', icon: '☁️', color: 'from-emerald-500 to-teal-500' },
  { id: 's3', name: 'S3 Bucket', desc: 'LocalStack / AWS SQS', icon: '🪣', color: 'from-amber-500 to-orange-500' },
  { id: 'email', name: 'Email IMAP', desc: 'IMAP IDLE Auto Ingest', icon: '✉️', color: 'from-purple-500 to-indigo-500' },
  { id: 'telegram', name: 'Telegram Bot', desc: '@BotFather Webhook', icon: '✈️', color: 'from-pink-500 to-rose-500' },
  // Không phải nguồn thu thập — log RIÊNG cho thao tác ghi/xoá vector Qdrant
  // (upsert lúc ingest, delete lúc xoá file). Sự kiện của hàng này mang
  // `event_type: 'qdrant_log'`, KHÔNG lọt vào `documents` (tránh đếm trùng ở
  // stats/PipelineFlow) — xem nhánh xử lý riêng trong socket.onmessage.
  { id: 'qdrant', name: 'Qdrant DB', desc: 'Vector Upsert & Delete', icon: '🗄️', color: 'from-violet-500 to-fuchsia-500' },
];

// Trạng thái ĐÃ KẾT THÚC — chỉ những trạng thái này mới đáng lưu qua các phiên.
const TERMINAL_STATUSES = new Set(['success', 'ok', 'skipped', 'failed']);

/**
 * Lọc bỏ document còn dở dang (`processing` / `queued`) khỏi state được lưu
 * localStorage.
 *
 * `documents` là map theo file_path giữ EVENT CUỐI CÙNG. Nếu tab bị đóng giữa
 * chừng, WebSocket rớt, hoặc backend restart ngay sau event "Processing", entry
 * đó kẹt vĩnh viễn ở trạng thái dở dang: bộ đếm "Processing" không bao giờ về 0
 * và node Inbox trong sơ đồ luồng sáng mãi. Trạng thái đang chạy là thông tin
 * tức thời — phải đến từ WebSocket/backfill, không phải từ cache phiên trước.
 */
function keepTerminalDocuments(
  docs: Record<string, PipelineEvent>,
): Record<string, PipelineEvent> {
  const kept: Record<string, PipelineEvent> = {};
  for (const [filePath, doc] of Object.entries(docs || {})) {
    if (doc && TERMINAL_STATUSES.has(doc.status)) kept[filePath] = doc;
  }
  return kept;
}

export default function Dashboard() {
  const [activeTab, setActiveTab] = useState<'ingestion' | 'rag' | 'files' | 'health'>('ingestion');
  const [documents, setDocuments] = useState<Record<string, PipelineEvent>>({});
  const [sourceLogs, setSourceLogs] = useState<Record<string, SourceLogEntry[]>>({
    inbox: [],
    gdrive: [],
    s3: [],
    email: [],
    telegram: [],
    qdrant: [],
  });
  const [activeSource, setActiveSource] = useState<string | null>(null);
  const [ragTraces, setRagTraces] = useState<RagTraceEvent[]>([]);
  const [isConnected, setIsConnected] = useState(false);
  const [metrics, setMetrics] = useState<SystemMetrics | null>(null);
  // ── Monitoring dashboards state ──────────────────────────────────────────────
  const [infraServices, setInfraServices] = useState<InfraService[]>([]);
  const [connectors, setConnectors] = useState<ConnectorHealth[]>([]);
  const [healthUpdate, setHealthUpdate] = useState<number | null>(null);
  const [healthOverall, setHealthOverall] = useState<'ok' | 'degraded' | null>(null);
  const [corpusVersion, setCorpusVersion] = useState<number | null>(null);
  const [effectiveConfig, setEffectiveConfig] = useState<EffectiveConfig | null>(null);
  const [semanticCache, setSemanticCache] = useState<SemanticCacheStats | null>(null);
  const [dlq, setDlq] = useState<{ total: number; recent: DlqItem[] }>({ total: 0, recent: [] });
  const [evalHistory, setEvalHistory] = useState<TriadPoint[]>([]);
  const [recentJobs, setRecentJobs] = useState<JobItem[]>([]);
  const [jobsTotal, setJobsTotal] = useState(0);
  const [jobsExpanded, setJobsExpanded] = useState(false);
  const [openJob, setOpenJob] = useState<string | null>(null);
  const [jobFiles, setJobFiles] = useState<Record<string, JobFile[]>>({});
  const [confirmModal, setConfirmModal] = useState<{
    isOpen: boolean;
    title: string;
    message: string;
    onConfirm: () => void;
  } | null>(null);
  const ws = useRef<WebSocket | null>(null);
  // Cho phép cleanup chặn vòng reconnect sau khi component unmount.
  const shouldReconnect = useRef(true);
  const reconnectTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const retryCount = useRef(0);

  const jobsLimit = jobsExpanded ? JOBS_MAX : JOBS_COLLAPSED;

  // Nạp dữ liệu quá khứ: WebSocket chỉ đẩy sự kiện MỚI nên nếu không fetch thì mở
  // trang lúc hệ thống rảnh sẽ trống trơn (trông như hỏng). Dùng chung cho: lúc
  // mount, poll định kỳ, và ngay sau khi reconnect (lấp dữ liệu mất lúc đứt).
  const hydrate = useCallback(async () => {
    const [metricsRes, jobsRes, tracesRes, healthRes, connRes, dlqRes, evalRes, configRes, semCacheRes] =
      await Promise.allSettled([
        fetchJson(`${API_BASE}/metrics/basic`),
        fetchJson(`${API_BASE}/jobs?limit=${jobsLimit}`),
        fetchJson(`${API_BASE}/rag/traces`),
        // Snapshot ban đầu cho các dashboard giám sát — WebSocket chỉ mang delta
        // khi ĐỔI trạng thái, nên không có bước này thì bảng trống tới lần đổi đầu.
        // Timeout NGẮN hơn (2s): đây là dữ liệu "sức khỏe hệ thống" — thà báo
        // trễ/thiếu còn hơn giữ cả hydrate() chờ 1 backend đang tự nó cũng kẹt.
        fetchJson(`${API_BASE}/health/services`, 2000),
        fetchJson(`${API_BASE}/health/connectors`, 2000),
        fetchJson(`${API_BASE}/metrics/dlq`),
        fetchJson(`${API_BASE}/eval/rag-triad/history`),
        // Config runtime (đã che secret) + hit-rate semantic cache — tĩnh hơn
        // các mục trên nhiều, nhưng fetch chung 1 vòng cho đơn giản (rẻ, không
        // gọi mạng ra ngoài).
        fetchJson(`${API_BASE}/config/effective`),
        fetchJson(`${API_BASE}/metrics/semantic-cache`),
      ]);
    if (metricsRes.status === 'fulfilled' && metricsRes.value) {
      setMetrics(metricsRes.value as SystemMetrics);
    }
    if (jobsRes.status === 'fulfilled' && jobsRes.value) {
      setRecentJobs(jobsRes.value.items ?? []);
      setJobsTotal(jobsRes.value.total_count ?? 0);
    }
    if (tracesRes.status === 'fulfilled' && tracesRes.value) {
      const traces = tracesRes.value.traces ?? [];
      if (traces.length > 0) {
        setRagTraces(traces);
      }
    }
    if (healthRes.status === 'fulfilled' && healthRes.value) {
      setInfraServices(healthRes.value.services ?? []);
      setHealthUpdate(healthRes.value.timestamp ?? Date.now() / 1000);
      setHealthOverall(healthRes.value.overall ?? null);
      if (typeof healthRes.value.corpus_version === 'number') {
        setCorpusVersion(healthRes.value.corpus_version);
      }
    }
    if (connRes.status === 'fulfilled' && connRes.value) {
      setConnectors(connRes.value.connectors ?? []);
    }
    if (dlqRes.status === 'fulfilled' && dlqRes.value) {
      setDlq({ total: dlqRes.value.total ?? 0, recent: dlqRes.value.recent ?? [] });
    }
    if (evalRes.status === 'fulfilled' && evalRes.value) {
      setEvalHistory(evalRes.value.history ?? []);
    }
    if (configRes.status === 'fulfilled' && configRes.value) {
      setEffectiveConfig(configRes.value);
    }
    if (semCacheRes.status === 'fulfilled' && semCacheRes.value) {
      setSemanticCache(semCacheRes.value);
    }
    // API chưa sẵn sàng → im lặng, lần poll sau tự thử lại.
  }, [jobsLimit]);

  // Backfill lịch sử cấp-FILE — chỉ 1 LẦN lúc mount, KHÔNG lặp mỗi 15s.
  // Card Total/Processing/Success/Failed (DashboardStats) và PipelineChart/
  // RealtimeTable/PipelineFlow đều đọc từ `documents`, mà state đó CHỈ được
  // WebSocket đổ vào — mở trang lúc không có ingest nào đang chạy thì mọi thứ
  // = 0 dù kho tri thức đã có hàng nghìn chunk từ trước. Không có endpoint
  // liệt kê file cross-job nên phải ghép `/jobs` + `/jobs/{id}/files` (N+1,
  // chấp nhận được vì chỉ chạy 1 lần, không phải polling).
  useEffect(() => {
    let alive = true;
    const backfillDocuments = async () => {
      try {
        const jobsRes = await fetch(`${API_BASE}/jobs?limit=${JOBS_COLLAPSED}`);
        if (!jobsRes.ok) return;
        const jobsData = await jobsRes.json();
        const jobs: JobItem[] = jobsData.items ?? [];

        const perJobFiles = await Promise.all(
          jobs.map((j) =>
            fetch(`${API_BASE}/jobs/${j.job_id}/files`)
              .then((r) => (r.ok ? r.json() : null))
              .catch(() => null)
          )
        );
        if (!alive) return;

        // Nhãn status của job_store (processing/failed/processed/updated/skipped)
        // không trùng union PipelineStatus của RealtimeTable — quy đổi tương ứng.
        const mapStatus = (raw: string): PipelineEvent['status'] => {
          if (raw === 'processing') return 'processing';
          if (raw === 'queued') return 'queued';
          if (raw === 'failed') return 'failed';
          if (raw === 'skipped') return 'skipped';
          if (raw === 'processed' || raw === 'updated' || raw === 'succeeded') return 'success';
          return 'ok';
        };

        // Khoá theo TÊN FILE (không phải job_id:filename) — 1 file bị quét lại
        // ở nhiều job (vd re-scan folder không đổi nội dung) chỉ nên tính 1 lần,
        // không lặp lại thành nhiều dòng trong bảng Live Pipeline Stream. `jobs`
        // đã được backend sort mới nhất → cũ nhất (job_store.list_jobs():
        // `sort(reverse=True)` theo created_at), nên chỉ ghi khi CHƯA có —
        // occurrence đầu tiên gặp phải luôn là bản mới nhất.
        const backfilled: Record<string, PipelineEvent> = {};
        jobs.forEach((job, idx) => {
          const files: JobFile[] = perJobFiles[idx]?.files ?? [];
          const ts = new Date(job.created_at).getTime() / 1000;
          // Job đã kết thúc thì KHÔNG thể còn file đang chạy thật. Nếu job chết
          // giữa chừng, file của nó kẹt ở 'queued'/'processing' trong job_store
          // vĩnh viễn — backfill nguyên trạng sẽ làm bộ đếm "Processing" không
          // bao giờ về 0. Chỉ tin trạng thái dở dang khi job vẫn đang chạy.
          const jobRunning = job.status === 'running' || job.status === 'queued';
          files.forEach((f) => {
            if (backfilled[f.filename]) return; // đã có bản mới hơn từ job trước đó
            const st = mapStatus(f.status);
            const inFlight = st === 'processing' || st === 'queued';
            if (inFlight && !jobRunning) return; // tàn dư của job đã kết thúc
            backfilled[f.filename] = {
              file_path: f.filename,
              filename: f.filename.split('/').pop() || f.filename,
              status: st,
              step: st === 'processing' ? 'read_and_parse' : st === 'queued' ? 'queued' : 'completed',
              timestamp: ts,
            };
          });
        });

        // Chỉ điền vào chỗ TRỐNG — sự kiện WebSocket sống (mới hơn) luôn thắng,
        // tránh backfill đè lên trạng thái real-time đang cập nhật.
        setDocuments((prev) => ({ ...backfilled, ...prev }));
      } catch {
        /* best-effort — không có lịch sử thì card vẫn hiện 0, không chặn UI */
      }
    };
    backfillDocuments();
    return () => {
      alive = false;
    };
  }, []);

  // Mở/đóng 1 job để xem tên file bên trong. Chỉ fetch lần đầu rồi cache lại.
  const toggleJob = useCallback(
    async (jobId: string) => {
      if (openJob === jobId) {
        setOpenJob(null);
        return;
      }
      setOpenJob(jobId);
      if (jobFiles[jobId]) return; // đã có trong cache
      try {
        const res = await fetch(`${API_BASE}/jobs/${jobId}/files`);
        if (!res.ok) return;
        const data = await res.json();
        setJobFiles((prev) => ({ ...prev, [jobId]: data.files ?? [] }));
      } catch {
        /* im lặng — bấm lại sẽ thử lại */
      }
    },
    [openJob, jobFiles]
  );

  // Giữ hydrate trong ref để WebSocket effect gọi được mà KHÔNG cần đưa vào deps —
  // nếu đưa vào deps thì mỗi lần bấm "Xem tất cả" sẽ huỷ & tạo lại socket.
  const hydrateRef = useRef(hydrate);
  useEffect(() => {
    hydrateRef.current = hydrate;
  }, [hydrate]);

  useEffect(() => {
    let alive = true;
    const run = () => {
      if (alive) hydrate();
    };
    run();
    const id = setInterval(run, 15000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [hydrate]);

  // ── LocalStorage persistence & clear callbacks ──────────────────────────────
  useEffect(() => {
    const timer = setTimeout(() => {
      try {
        const savedSourceLogs = localStorage.getItem('hoibantron_source_logs');
        if (savedSourceLogs) {
          const parsed = JSON.parse(savedSourceLogs);
          if (parsed && typeof parsed === 'object') setSourceLogs(parsed);
        }
        const savedDocuments = localStorage.getItem('hoibantron_documents');
        if (savedDocuments) {
          const parsed = JSON.parse(savedDocuments);
          if (parsed && typeof parsed === 'object') {
            // Lọc lại lúc NẠP nữa (không chỉ lúc lưu) để cache cũ — ghi trước khi
            // có bộ lọc này — không làm kẹt bộ đếm ngay sau khi cập nhật.
            setDocuments((prev) => ({ ...keepTerminalDocuments(parsed), ...prev }));
          }
        }
        const savedRagTraces = localStorage.getItem('hoibantron_rag_traces');
        if (savedRagTraces) {
          const parsed = JSON.parse(savedRagTraces);
          if (Array.isArray(parsed) && parsed.length > 0) {
            setRagTraces((prev) => (prev.length === 0 ? parsed : prev));
          }
        }
      } catch {}
    }, 0);
    return () => clearTimeout(timer);
  }, []);

  useEffect(() => {
    try {
      localStorage.setItem('hoibantron_source_logs', JSON.stringify(sourceLogs));
    } catch {}
  }, [sourceLogs]);

  useEffect(() => {
    try {
      // Chỉ lưu document đã kết thúc — xem keepTerminalDocuments().
      const persistable = keepTerminalDocuments(documents);
      if (Object.keys(persistable).length > 0) {
        localStorage.setItem('hoibantron_documents', JSON.stringify(persistable));
      }
    } catch {}
  }, [documents]);

  useEffect(() => {
    try {
      if (ragTraces.length > 0) {
        localStorage.setItem('hoibantron_rag_traces', JSON.stringify(ragTraces));
      }
    } catch {}
  }, [ragTraces]);

  const clearIngestionLogs = useCallback(() => {
    setConfirmModal({
      isOpen: true,
      title: "Xác nhận xóa Logs & Cache Tab Data",
      message: "Bạn có chắc muốn xóa toàn bộ lịch sử log và cache tab Data Ingestion?",
      onConfirm: () => {
        try {
          localStorage.removeItem('hoibantron_source_logs');
          localStorage.removeItem('hoibantron_documents');
        } catch {}
        setSourceLogs({
          inbox: [],
          gdrive: [],
          s3: [],
          email: [],
          telegram: [],
          qdrant: [],
        });
        setDocuments({});
      },
    });
  }, []);

  const clearRagTraces = useCallback(() => {
    setConfirmModal({
      isOpen: true,
      title: "Xác nhận xóa Lịch sử RAG Logs",
      message: "Bạn có chắc muốn xóa toàn bộ lịch sử RAG Logs cả trên màn hình và trong CSDL?",
      onConfirm: async () => {
        try {
          await fetch(`${API_BASE}/rag/traces`, { method: 'DELETE' });
          localStorage.removeItem('hoibantron_rag_traces');
        } catch {}
        setRagTraces([]);
      },
    });
  }, []);

  useEffect(() => {
    shouldReconnect.current = true;

    const connect = () => {
      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const wsUrl = process.env.NODE_ENV === 'development'
        ? `ws://localhost:8000/ws/pipeline-status`
        : `${protocol}//${window.location.host}/ws/pipeline-status`;

      const socket = new WebSocket(wsUrl);
      ws.current = socket;

      socket.onopen = () => {
        setIsConnected(true);
        retryCount.current = 0;
        // Nạp lại ngay sau khi nối lại: mọi sự kiện phát ra trong lúc đứt kết nối
        // đã mất vĩnh viễn, không hydrate thì UI sẽ có "lỗ" dữ liệu âm thầm.
        hydrateRef.current();
      };

      // Tự kết nối lại với backoff luỹ thừa (1s → 2s → … trần 30s). Không có
      // đoạn này thì mỗi lần `docker compose restart api` là dashboard đứng
      // vĩnh viễn cho tới khi F5 tay.
      socket.onclose = () => {
        setIsConnected(false);
        if (!shouldReconnect.current) return;
        const delay = Math.min(1000 * 2 ** retryCount.current, 30000);
        retryCount.current += 1;
        reconnectTimer.current = setTimeout(connect, delay);
      };

      // onerror sẽ kéo theo onclose → để onclose lo việc hẹn kết nối lại.
      socket.onerror = () => socket.close();

      socket.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);

        // Check if event is RAG trace
        if (data && data.event_type === 'rag_trace') {
          setRagTraces(prev => [data, ...prev.slice(0, 19)]);
          return;
        }

        // Sức khỏe hạ tầng (edge-triggered): chỉ tới khi 1 dịch vụ up↔down.
        if (data && data.event_type === 'health_status') {
          setInfraServices(data.services || []);
          setHealthUpdate(data.timestamp || Date.now() / 1000);
          if (data.overall) setHealthOverall(data.overall);
          if (typeof data.corpus_version === 'number') setCorpusVersion(data.corpus_version);
          return;
        }

        // Sức khỏe connector (edge-triggered): tới khi 1 nguồn nạp up↔down.
        if (data && data.event_type === 'connector_status') {
          setConnectors(data.connectors || []);
          setHealthUpdate(data.timestamp || Date.now() / 1000);
          return;
        }

        // Log riêng cho thao tác Qdrant (upsert/delete vector) — CHỈ ghi vào
        // sourceLogs['qdrant'], KHÔNG đụng `documents`. Sự kiện file ingestion
        // thật (step=indexing) đã cập nhật `documents` rồi; nếu event này cũng
        // ghi vào đó sẽ đếm trùng document ở stats/PipelineFlow.
        if (data && data.event_type === 'qdrant_log') {
          const timeStr = new Date((data.timestamp || Date.now() / 1000) * 1000).toLocaleTimeString();
          const logItem: SourceLogEntry = {
            time: timeStr,
            filename: data.filename || (data.file_path ? data.file_path.split('/').pop() : 'Qdrant'),
            stage: data.stage || 'Qdrant',
            message: data.message || '',
            status: data.status || 'ok',
            filePath: data.file_path || '',
          };
          setSourceLogs(prev => ({
            ...prev,
            qdrant: [logItem, ...(prev.qdrant || []).slice(0, 29)]
          }));
          setActiveSource('qdrant');
          setTimeout(() => setActiveSource(null), 2500);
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
    };

    connect();

    return () => {
      // Chặn reconnect TRƯỚC khi close, nếu không onclose sẽ hẹn lại timer sau
      // khi component đã unmount (rò rỉ + cảnh báo setState trên node đã gỡ).
      shouldReconnect.current = false;
      if (reconnectTimer.current) clearTimeout(reconnectTimer.current);
      ws.current?.close();
    };
  }, []);

  const docList = Object.values(documents).sort((a, b) => b.timestamp - a.timestamp);

  const stats = {
    // Số file THẬT trong Qdrant (từ /metrics/basic), KHÔNG phải docList.length —
    // trước đây đếm từ lịch sử job nên bị lặp mỗi lần 1 file bị quét lại
    // (10 job re-scan cùng 8 file → hiện "80").
    total: metrics?.total_documents ?? 0,
    processing: docList.filter(d => d.status === 'processing' || d.status === 'queued').length,
    success: docList.filter(d => d.status === 'success' || d.status === 'ok').length,
    // Real-time từ docList (WebSocket + backfill job gần nhất) — tăng ngay khi
    // 1 file bị phát hiện trùng, KHÔNG làm total tăng theo (skip không tạo
    // point mới trong Qdrant).
    skipped: docList.filter(d => d.status === 'skipped').length,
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

        {/* Số liệu hệ thống từ GET /metrics/basic — luôn có dữ liệu ngay khi mở
            trang, kể cả lúc không có sự kiện WebSocket nào. */}
        {metrics && (
          <div className="flex flex-wrap items-center gap-x-6 gap-y-2 px-4 py-2.5 rounded-xl bg-white/80 border border-slate-200 shadow-sm backdrop-blur text-xs">
            <span className="font-bold text-slate-600 uppercase tracking-wider">System</span>
            <span className="text-slate-500">
              vectors <strong className="font-mono text-indigo-600">{metrics.vectors_count.toLocaleString()}</strong>
            </span>
            <span className="text-slate-500">
              uptime <strong className="font-mono text-slate-700">{Math.floor(metrics.uptime / 60)}m</strong>
            </span>
            <span className="text-slate-500">
              requests <strong className="font-mono text-slate-700">{metrics.total_requests}</strong>
            </span>
            <span className="text-slate-500">
              error rate{' '}
              <strong className={`font-mono ${metrics.error_rate > 0.05 ? 'text-red-600' : 'text-emerald-600'}`}>
                {(metrics.error_rate * 100).toFixed(2)}%
              </strong>
            </span>
            <span className="text-slate-500">
              last ingest{' '}
              <strong className="font-mono text-slate-700">{metrics.last_ingest_job_status ?? 'n/a'}</strong>
            </span>
          </div>
        )}

        {/* Tab Navigation */}
        <div className="flex flex-wrap gap-3 border-b border-slate-200 pb-2">
          <button
            onClick={() => setActiveTab('ingestion')}
            className={`px-5 py-2.5 text-sm font-bold rounded-xl transition flex items-center gap-2 ${
              activeTab === 'ingestion'
                ? 'bg-gradient-to-r from-cyan-600 to-blue-600 text-white shadow-md'
                : 'bg-white/70 text-slate-600 hover:bg-white hover:text-slate-900 border border-slate-200'
            }`}
          >
            <span>📥 Tab 1: Data Ingestion Pipeline</span>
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

          <button
            onClick={() => setActiveTab('files')}
            className={`px-5 py-2.5 text-sm font-bold rounded-xl transition flex items-center gap-2 ${
              activeTab === 'files'
                ? 'bg-gradient-to-r from-emerald-600 to-teal-600 text-white shadow-md'
                : 'bg-white/70 text-slate-600 hover:bg-white hover:text-slate-900 border border-slate-200'
            }`}
          >
            <span>🗃️ Tab 3: Quản Lý File Tải Lên & File Tạm</span>
          </button>

          <button
            onClick={() => setActiveTab('health')}
            className={`px-5 py-2.5 text-sm font-bold rounded-xl transition flex items-center gap-2 ${
              activeTab === 'health'
                ? 'bg-gradient-to-r from-rose-600 to-red-600 text-white shadow-md'
                : 'bg-white/70 text-slate-600 hover:bg-white hover:text-slate-900 border border-slate-200'
            }`}
          >
            <span>🩺 Tab 4: System Health & Monitoring</span>
            {/* Chấm cảnh báo đỏ khi có dịch vụ/connector đang lỗi */}
            {(infraServices.some((s) => !s.ok) ||
              connectors.some((c) => c.enabled && !c.ok)) && (
              <span className="w-2 h-2 rounded-full bg-red-400 animate-pulse" />
            )}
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
              <div className="flex flex-wrap items-center justify-between gap-4">
                <h2 className="text-xl font-bold text-slate-800 flex items-center gap-2">
                  <span>🌐 Giám Sát 5 Nguồn Thu Thập Dữ Liệu Real-time</span>
                </h2>
                <button
                  onClick={clearIngestionLogs}
                  className="px-3.5 py-1.5 text-xs font-bold bg-red-50 hover:bg-red-100 text-red-600 border border-red-200 rounded-lg transition shadow-sm flex items-center gap-1.5"
                >
                  <span>🗑️</span>
                  <span>Xóa Logs & Cache Tab Data</span>
                </button>
              </div>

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

            {/* Job ingest gần đây — lấy qua REST (GET /jobs), KHÔNG trộn vào
                `documents` của WebSocket vì 1 job xử lý nhiều file. Nhờ panel này
                mà mở trang lúc hệ thống rảnh vẫn thấy lịch sử, không trống trơn. */}
            <div className="bg-white/80 rounded-2xl border border-slate-200 shadow-sm p-5">
              <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
                <h2 className="text-base font-bold text-slate-800">
                  🗂️ Job Ingest Gần Đây
                  <span className="ml-2 text-[11px] font-normal text-slate-400">
                    nguồn: REST /jobs (lịch sử) — khác luồng WebSocket (real-time)
                  </span>
                </h2>

                {jobsTotal > JOBS_COLLAPSED && (
                  <button
                    onClick={() => setJobsExpanded((v) => !v)}
                    className="px-3 py-1.5 text-xs font-bold rounded-lg border border-slate-200 bg-white text-slate-700 hover:bg-slate-50 transition"
                  >
                    {jobsExpanded ? '▲ Thu gọn' : `▼ Xem tất cả (${jobsTotal})`}
                  </button>
                )}
              </div>

              {recentJobs.length === 0 ? (
                <p className="text-xs text-slate-400 italic py-3">
                  Chưa có job ingest nào.
                </p>
              ) : (
                <>
                  <div className="overflow-x-auto max-h-[420px] overflow-y-auto">
                    <table className="w-full text-xs">
                      <thead className="text-slate-500 border-b border-slate-200 sticky top-0 bg-white">
                        <tr>
                          <th className="text-left py-2 pr-3 font-semibold">Tài liệu</th>
                          <th className="text-left py-2 pr-3 font-semibold">Job</th>
                          <th className="text-left py-2 pr-3 font-semibold">Trạng thái</th>
                          <th className="text-left py-2 pr-3 font-semibold">Thời điểm</th>
                          <th className="text-right py-2 pr-3 font-semibold">Tổng</th>
                          <th className="text-right py-2 pr-3 font-semibold">Nạp</th>
                          <th className="text-right py-2 pr-3 font-semibold">Bỏ qua</th>
                          <th className="text-right py-2 pr-3 font-semibold">Lỗi</th>
                          <th className="text-right py-2 font-semibold">Thời gian</th>
                        </tr>
                      </thead>
                      <tbody>
                        {recentJobs.map((job) => {
                          const files = jobFiles[job.job_id];
                          const isOpen = openJob === job.job_id;
                          return (
                          <React.Fragment key={job.job_id}>
                          <tr
                            onClick={() => toggleJob(job.job_id)}
                            className="border-b border-slate-100 last:border-0 cursor-pointer hover:bg-slate-50"
                          >
                            {/* Tên tài liệu — thứ người dùng thực sự nhận ra, đặt
                                trước job_id. Danh sách file lấy khi bấm mở rộng. */}
                            <td className="py-2 pr-3 text-slate-700">
                              <span className="text-slate-400 mr-1">{isOpen ? '▾' : '▸'}</span>
                              {files && files.length > 0 ? (
                                <span title={files.map((f) => f.filename).join('\n')}>
                                  <strong>{files[0].filename.split('/').pop()}</strong>
                                  {files.length > 1 && (
                                    <span className="text-slate-400"> +{files.length - 1} file khác</span>
                                  )}
                                </span>
                              ) : (
                                <span className="text-slate-400">
                                  {job.docs_total} tài liệu — bấm để xem tên
                                </span>
                              )}
                            </td>
                            <td className="py-2 pr-3 font-mono text-slate-400">
                              {job.job_id.slice(0, 8)}
                            </td>
                            <td className="py-2 pr-3">
                              <span className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                                job.status === 'succeeded'
                                  ? 'bg-emerald-100 text-emerald-700'
                                  : job.status === 'failed'
                                    ? 'bg-red-100 text-red-700'
                                    : 'bg-amber-100 text-amber-700'
                              }`}>
                                {job.status}
                              </span>
                            </td>
                            <td className="py-2 pr-3 text-slate-500 font-mono">
                              {new Date(job.created_at).toLocaleString()}
                            </td>
                            <td className="py-2 pr-3 text-right font-mono text-slate-700">{job.docs_total}</td>
                            <td className="py-2 pr-3 text-right font-mono text-emerald-600">{job.docs_processed}</td>
                            <td className="py-2 pr-3 text-right font-mono text-slate-400">{job.docs_skipped}</td>
                            <td className="py-2 pr-3 text-right font-mono text-red-600">{job.docs_failed}</td>
                            <td className="py-2 text-right font-mono text-slate-500">
                              {job.duration_seconds != null ? `${job.duration_seconds}s` : '—'}
                            </td>
                          </tr>

                          {/* Hàng mở rộng: liệt kê ĐẦY ĐỦ tên file của job này */}
                          {isOpen && (
                            <tr className="bg-slate-50/70 border-b border-slate-100">
                              <td colSpan={9} className="py-2 px-6">
                                {!files ? (
                                  <span className="text-slate-400 italic">Đang tải danh sách file…</span>
                                ) : files.length === 0 ? (
                                  <span className="text-slate-400 italic">Job này không có file nào.</span>
                                ) : (
                                  <ul className="space-y-1">
                                    {files.map((f) => (
                                      <li key={f.filename} className="flex items-center gap-2">
                                        <span className={`px-1.5 py-0.5 rounded text-[10px] font-bold shrink-0 ${
                                          f.status === 'failed'
                                            ? 'bg-red-100 text-red-700'
                                            : f.status === 'skipped'
                                              ? 'bg-slate-200 text-slate-600'
                                              : f.status === 'processing'
                                                ? 'bg-amber-100 text-amber-700 animate-pulse'
                                                : f.status === 'queued'
                                                  ? 'bg-blue-100 text-blue-700'
                                                  : 'bg-emerald-100 text-emerald-700'
                                        }`}>
                                          {f.status}
                                        </span>
                                        {/* Tên ngắn dễ đọc, hover xem đường dẫn đầy đủ */}
                                        <span className="text-slate-700" title={f.filename}>
                                          {f.filename.split('/').pop()}
                                        </span>
                                        <span className="text-slate-400 text-[10px] truncate">
                                          {f.filename.includes('/') && f.filename.split('/').slice(0, -1).join('/')}
                                        </span>
                                      </li>
                                    ))}
                                  </ul>
                                )}
                              </td>
                            </tr>
                          )}
                          </React.Fragment>
                          );
                        })}
                      </tbody>
                    </table>
                  </div>

                  {/* Nói thật khi bị trần API chặn: endpoint /jobs chỉ cho tối đa
                      100 bản ghi nên "Xem tất cả" KHÔNG thể hiện hết nếu vượt mốc. */}
                  <p className="mt-2 text-[11px] text-slate-400">
                    {jobsExpanded && jobsTotal > JOBS_MAX
                      ? `Hiển thị ${recentJobs.length}/${jobsTotal} job mới nhất (API giới hạn ${JOBS_MAX}).`
                      : `Hiển thị ${recentJobs.length}/${jobsTotal} job.`}
                  </p>
                </>
              )}
            </div>

            {/* Dead-Letter Queue — file thất bại vĩnh viễn (reliability signal) */}
            <DlqPanel total={dlq.total} recent={dlq.recent} />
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

            {/* RAG Triad — chất lượng trả lời chấm ngầm định kỳ (#4) */}
            <RagTriadChart history={evalHistory} />

            {/* User Data Flow & Step Tracker Timeline */}
            <div className="space-y-4">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <h2 className="text-xl font-bold text-slate-800 flex items-center gap-2">
                  <span>🔄 Tiến Trình Xử Lý Data User Theo Các Bước Hệ Thống (Step Flow)</span>
                </h2>
                <div className="flex items-center gap-3">
                  <span className="text-xs font-normal text-slate-500">Live Tracing via WebSocket</span>
                  <button
                    onClick={clearRagTraces}
                    className="px-3.5 py-1.5 text-xs font-bold bg-red-50 hover:bg-red-100 text-red-600 border border-red-200 rounded-lg transition shadow-sm flex items-center gap-1.5"
                  >
                    <span>🗑️</span>
                    <span>Xóa Logs & Lịch Sử User Chat</span>
                  </button>
                </div>
              </div>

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

                    // Hiển thị đúng cấu hình THẬT của lượt chạy. Fallback về nhãn
                    // chung chung cho trace cũ (chưa có các field này) — tuyệt đối
                    // không hardcode tên model, tránh ghi "BGE" khi đang chạy Cohere.
                    const multiQueryUsed = trace.multi_query_used ?? true;
                    const hybridEnabled = trace.hybrid_enabled ?? true;
                    const rerankLabel =
                      trace.reranker_type === 'none'
                        ? 'No rerank'
                        : trace.reranker_model
                          ? `${trace.reranker_type} ${trace.reranker_model}`
                          : 'Rerank';

                    return (
                      <motion.div
                        // key ổn định: trace được CHÈN ĐẦU danh sách nên dùng idx
                        // sẽ khiến React map sai node và framer-motion chạy lại
                        // animation cho toàn bộ card mỗi lần có trace mới.
                        key={`${trace.timestamp}-${trace.user_prompt.slice(0, 24)}`}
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
                            2 {multiQueryUsed ? `Multi-Query (${subQueries.length || 1})` : 'Single Query'}
                          </span>
                          <span className="text-slate-300">›</span>
                          <span className="px-2 py-0.5 rounded bg-purple-50 text-purple-700 border border-purple-100">
                            3 {hybridEnabled ? 'Dense+BM25 RRF' : 'Dense only'}
                          </span>
                          <span className="text-slate-300">›</span>
                          <span className="px-2 py-0.5 rounded bg-indigo-50 text-indigo-700 border border-indigo-100">
                            4 {rerankLabel}
                          </span>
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

        {/* Tab 3: Quản Lý File Tải Lên & File Tạm */}
        {activeTab === 'files' && (
          <motion.div
            initial={{ opacity: 0, y: 15 }}
            animate={{ opacity: 1, y: 0 }}
            className="space-y-8"
          >
            <InboxFileManager apiBase={API_BASE} />
          </motion.div>
        )}

        {/* Tab 4: System Health & Monitoring (#1 hạ tầng + #2 connector + #5 hiệu năng) */}
        {activeTab === 'health' && (
          <SystemHealthPanel
            services={infraServices}
            connectors={connectors}
            wsConnected={isConnected}
            lastUpdate={healthUpdate}
            traces={ragTraces}
            overall={healthOverall}
            corpusVersion={corpusVersion}
            config={effectiveConfig}
            semanticCache={semanticCache}
          />
        )}

        {/* Custom Confirmation Modal */}
        {confirmModal?.isOpen && (
          <div className="fixed inset-0 bg-slate-900/60 backdrop-blur-sm z-50 flex items-center justify-center p-4 animate-fadeIn">
            <div className="bg-white rounded-2xl shadow-2xl max-w-md w-full p-6 border border-slate-200 space-y-5">
              <div className="flex items-center justify-between border-b border-slate-100 pb-3">
                <h3 className="text-base font-bold text-slate-800 flex items-center gap-2">
                  <span>⚠️</span>
                  <span>{confirmModal.title}</span>
                </h3>
                <button
                  onClick={() => setConfirmModal(null)}
                  className="text-slate-400 hover:text-slate-600 font-bold"
                >
                  ✕
                </button>
              </div>

              <div className="text-xs text-slate-600 space-y-2">
                <p className="font-semibold text-slate-700 text-sm">
                  {confirmModal.message}
                </p>
                <p className="text-slate-500">
                  Hành động này sẽ xóa vĩnh viễn dữ liệu khỏi bộ nhớ cục bộ và cơ sở dữ liệu. Không thể hoàn tác sau khi thực hiện.
                </p>
              </div>

              <div className="flex items-center justify-end gap-2.5 pt-2">
                <button
                  onClick={() => setConfirmModal(null)}
                  className="px-4 py-2 text-xs font-bold bg-slate-100 hover:bg-slate-200 text-slate-700 rounded-xl transition"
                >
                  Hủy bỏ
                </button>
                <button
                  onClick={() => {
                    confirmModal.onConfirm();
                    setConfirmModal(null);
                  }}
                  className="px-4 py-2 text-xs font-bold bg-red-600 hover:bg-red-700 text-white rounded-xl shadow-md transition flex items-center gap-1.5"
                >
                  <span>🗑️</span>
                  <span>Xác nhận xóa</span>
                </button>
              </div>
            </div>
          </div>
        )}

      </main>
    </>
  );
}
