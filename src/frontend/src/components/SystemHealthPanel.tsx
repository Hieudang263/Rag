"use client";

import React, { useMemo } from "react";
import { motion } from "framer-motion";
import { GlassCard } from "./ui/GlassCard";

// ── Kiểu dữ liệu (khớp backend health_monitor / connector_status) ─────────────
export interface InfraService {
  id: string;
  name: string;
  icon: string;
  ok: boolean;
  message: string;
  latency_ms: number;
}

export interface ConnectorHealth {
  id: string;
  name: string;
  icon: string;
  ok: boolean;
  enabled: boolean;
  message: string;
  ts: number;
}

/** Khớp `GET /metrics/semantic-cache`. */
export interface SemanticCacheStats {
  enabled: boolean;
  threshold: number;
  ttl_seconds: number;
  hits: number;
  misses: number;
  hit_rate: number;
}

/** Khớp `GET /config/effective` — dict phẳng, field-cho-field với `Settings`
 *  backend (`src/app/core/config.py`), secret đã bị che thành chuỗi. */
export type EffectiveConfig = Record<string, string | number | boolean | string[]>;

/** 1 lượt RAG (chỉ dùng field cần cho panel Performance). */
interface TraceLite {
  latency_ms: number;
  top_score: number;
  guardrail_blocked: boolean;
}

interface Props {
  services: InfraService[];
  connectors: ConnectorHealth[];
  wsConnected: boolean;
  lastUpdate: number | null;
  traces: TraceLite[];
  /** "ok" | "degraded" từ backend (health_monitor.py) — nguồn sự thật thay vì
   *  UI tự suy. Optional để không vỡ nếu backend cũ chưa gửi field này. */
  overall?: "ok" | "degraded" | null;
  /** Bộ đếm corpus (tăng mỗi lần Qdrant ghi/xoá vector) — cùng snapshot với `services`. */
  corpusVersion?: number | null;
  /** Từ `GET /config/effective`. */
  config?: EffectiveConfig | null;
  /** Từ `GET /metrics/semantic-cache`. */
  semanticCache?: SemanticCacheStats | null;
}

// ── Nhóm hiển thị config theo đúng các mục comment trong config.py ───────────
// Presentation-layer thuần — backend trả dict PHẲNG (đúng nghĩa đen đề bài
// "GET /config/effective"), việc nhóm để dễ đọc là chuyện của UI.
const CONFIG_GROUPS: { label: string; icon: string; keys: string[] }[] = [
  {
    label: "Hạ Tầng & Model",
    icon: "🧠",
    keys: [
      "qdrant_url", "ollama_url", "redis_url", "ollama_llm_model",
      "ollama_embed_model", "ollama_generate_timeout", "collection_name", "vector_size",
    ],
  },
  {
    label: "Chunking",
    icon: "📄",
    keys: ["chunk_size", "chunk_overlap", "chunk_strategy", "header_keywords_path"],
  },
  {
    label: "Retrieval & Hybrid Search",
    icon: "🔍",
    keys: [
      "top_k", "rag_min_score", "rag_min_rerank_score", "hybrid_enabled",
      "hybrid_prefetch_limit", "rrf_k", "bm25_k1", "bm25_b", "bm25_avgdl",
    ],
  },
  {
    label: "Reranker",
    icon: "🎯",
    keys: ["reranker_type", "rerank_top_n", "onnx_reranker_model", "cohere_api_key", "cohere_reranker_model"],
  },
  {
    label: "Semantic Cache",
    icon: "🧊",
    keys: ["semantic_cache_enabled", "semantic_cache_threshold", "semantic_cache_ttl_seconds", "semantic_cache_embed_timeout"],
  },
  {
    label: "Đánh Giá RAG Triad (Eval)",
    icon: "🧪",
    keys: ["eval_enabled", "eval_sample_size", "eval_interval_seconds", "eval_buffer_maxlen"],
  },
  {
    label: "Ingestion / Local Inbox",
    icon: "📥",
    keys: [
      "data_dir", "ingest_folder", "watch_folder", "watch_debounce_seconds",
      "ingest_temp_dir", "claim_check_threshold_bytes", "ingest_max_retries",
      "ingest_max_concurrency", "embed_batch_size",
    ],
  },
  {
    label: "Google Drive",
    icon: "☁️",
    keys: [
      "gdrive_enabled", "gdrive_folder_id", "gdrive_credentials_path",
      "gdrive_service_account_json", "gdrive_sync_interval_minutes",
      "gdrive_sync_interval_seconds", "gdrive_stream_mode", "gdrive_webhook_enabled",
      "gdrive_poll_fallback_seconds", "gdrive_webhook_base_url", "gdrive_webhook_token",
      "gdrive_channel_renew_hours", "gdrive_archive_dir", "cloudflared_metrics_addr",
      "tunnel_registrar_poll_seconds",
    ],
  },
  {
    label: "S3 / LocalStack",
    icon: "🪣",
    keys: [
      "s3_enabled", "s3_endpoint_url", "s3_region", "s3_bucket_name", "s3_queue_name",
      "s3_access_key_id", "s3_secret_access_key", "s3_sqs_wait_seconds", "s3_archive_dir",
    ],
  },
  {
    label: "Telegram Bot",
    icon: "✈️",
    keys: ["telegram_webhook_enabled", "telegram_bot_token", "telegram_webhook_secret", "telegram_archive_dir"],
  },
  {
    label: "Email IMAP",
    icon: "✉️",
    keys: [
      "email_enabled", "email_imap_host", "email_imap_port", "email_imap_username",
      "email_imap_app_password", "email_folder", "email_archive_dir",
      "email_subject_marker", "email_delete_keyword", "email_dedup_ttl_seconds",
    ],
  },
  {
    label: "OCR",
    icon: "🔠",
    keys: ["ocr_enabled", "ocr_languages", "ocr_dpi", "ocr_preprocess", "ocr_binarize", "ocr_psm", "ocr_oem"],
  },
  {
    label: "API Server & Kafka/Streaming",
    icon: "🔀",
    keys: [
      "api_host", "api_port", "kafka_bootstrap_servers", "kafka_topic_ingestion",
      "kafka_topic_dlq", "kafka_consumer_group", "kafka_topic_file_events",
      "kafka_topic_file_dlq", "ingest_consumer_group",
    ],
  },
  {
    label: "Conversational RAG",
    icon: "💬",
    keys: ["multi_query_word_threshold", "chat_session_ttl", "chat_max_turns", "chat_window_size"],
  },
  {
    label: "API / Bảo Mật",
    icon: "🔐",
    keys: ["openai_compat_api_key", "cors_origins", "admin_password"],
  },
];

/** "ollama_llm_model" → "Ollama Llm Model" (fallback khi field mới chưa kịp
 *  đặt nhãn tay ở trên) — không rớt field nào dù config.py có thêm cột mới. */
function humanizeKey(key: string): string {
  return key
    .split("_")
    .map((w) => w.charAt(0).toUpperCase() + w.slice(1))
    .join(" ");
}

function isRedacted(value: unknown): boolean {
  return typeof value === "string" && (value.includes("••••") || value === "(chưa đặt)");
}

function formatConfigValue(value: unknown): string {
  if (value === "" || value === null || value === undefined) return "—";
  if (Array.isArray(value)) return value.length ? value.join(", ") : "—";
  if (typeof value === "boolean") return value ? "bật" : "tắt";
  return String(value);
}

function timeAgo(unixSeconds: number): string {
  const diff = Math.max(0, Date.now() / 1000 - unixSeconds);
  if (diff < 5) return "vừa xong";
  if (diff < 60) return `${Math.floor(diff)}s trước`;
  if (diff < 3600) return `${Math.floor(diff / 60)}p trước`;
  if (diff < 86400) return `${Math.floor(diff / 3600)}h trước`;
  return `${Math.floor(diff / 86400)}ng trước`;
}

/** Message check "model" LUÔN có dạng "LLM: .. | Embed: .." (health_monitor.py
 *  và health_controller.py đồng bộ format) — tách thành 2 dòng thay vì 1
 *  chuỗi dài dễ bị `truncate` cắt mất phần Embed. */
function splitModelMessage(message: string): { llm: string; embed: string } | null {
  const match = message.match(/^LLM:\s*(.*?)\s*\|\s*Embed:\s*(.*)$/);
  if (!match) return null;
  return { llm: match[1], embed: match[2] };
}

function percentile(sorted: number[], p: number): number {
  if (sorted.length === 0) return 0;
  const idx = Math.min(sorted.length - 1, Math.floor((p / 100) * sorted.length));
  return sorted[idx];
}

function Dot({ ok, dim }: { ok: boolean; dim?: boolean }) {
  return (
    <span
      className={`inline-block w-2.5 h-2.5 rounded-full shrink-0 ${
        dim
          ? "bg-slate-300"
          : ok
            ? "bg-emerald-500 animate-pulse"
            : "bg-red-500 animate-pulse"
      }`}
    />
  );
}

export function SystemHealthPanel({
  services,
  connectors,
  wsConnected,
  lastUpdate,
  traces,
  overall,
  corpusVersion,
  config,
  semanticCache,
}: Props) {
  // Hàng "API Server" suy từ trạng thái WebSocket: nếu browser mất WS thì cũng
  // KHÔNG thể nhận health event → coi API là điểm mù, và các dịch vụ nền hiển
  // thị mờ (stale) vì dữ liệu không còn tươi.
  const stale = !wsConnected;

  const perf = useMemo(() => {
    const lat = traces
      .map((t) => t.latency_ms)
      .filter((n) => typeof n === "number" && n > 0)
      .sort((a, b) => a - b);
    const blocked = traces.filter((t) => t.guardrail_blocked).length;
    const avgScore =
      traces.length > 0
        ? traces.reduce((s, t) => s + (t.top_score || 0), 0) / traces.length
        : 0;
    return {
      n: traces.length,
      p50: percentile(lat, 50),
      p95: percentile(lat, 95),
      max: lat.length ? lat[lat.length - 1] : 0,
      blockRate: traces.length ? (blocked / traces.length) * 100 : 0,
      avgScore,
    };
  }, [traces]);

  const infraDown = services.filter((s) => !s.ok).length;
  const connEnabled = connectors.filter((c) => c.enabled);
  const connDown = connEnabled.filter((c) => !c.ok).length;
  // Ưu tiên "overall" backend gửi kèm (health_monitor.py tự tính, luôn khớp
  // với những gì Swagger /health/services trả) — chỉ tự suy khi backend cũ
  // chưa có field này hoặc mất kết nối WS (auto-suy stale = không good).
  const allGood = stale ? false : overall ? overall === "ok" : infraDown === 0 && connDown === 0;

  // Gom field config theo nhóm tĩnh ở trên; field lạ (config.py thêm mới mà
  // chưa kịp xếp nhóm) rơi vào "Khác" — không bao giờ rớt mất field nào.
  const configGroups = useMemo(() => {
    if (!config) return [];
    const seen = new Set<string>();
    const groups: { label: string; icon: string; fields: { key: string; value: EffectiveConfig[string] }[] }[] =
      CONFIG_GROUPS.map((g) => {
        const fields = g.keys
          .filter((k) => k in config)
          .map((k) => {
            seen.add(k);
            return { key: k, value: config[k] };
          });
        return { label: g.label, icon: g.icon, fields };
      }).filter((g) => g.fields.length > 0);

    const rest = Object.keys(config).filter((k) => !seen.has(k));
    if (rest.length > 0) {
      groups.push({
        label: "Khác",
        icon: "🔧",
        fields: rest.map((k) => ({ key: k, value: config[k] })),
      });
    }
    return groups;
  }, [config]);

  return (
    <motion.div
      initial={{ opacity: 0, y: 15 }}
      animate={{ opacity: 1, y: 0 }}
      className="space-y-6"
    >
      {/* Banner tổng quan */}
      <div
        className={`flex flex-wrap items-center justify-between gap-3 px-5 py-3.5 rounded-2xl border shadow-sm ${
          allGood
            ? "bg-emerald-50 border-emerald-200"
            : "bg-amber-50 border-amber-200"
        }`}
      >
        <div className="flex items-center gap-3">
          <span className="text-2xl">{allGood ? "✅" : "⚠️"}</span>
          <div>
            <h2 className="text-base font-extrabold text-slate-800">
              {allGood
                ? "Tất cả dịch vụ đang khỏe mạnh"
                : stale
                  ? "Mất kết nối realtime — trạng thái có thể cũ"
                  : `Phát hiện ${infraDown + connDown} vấn đề`}
            </h2>
            <p className="text-xs text-slate-500">
              Cập nhật edge-triggered qua WebSocket — chỉ báo khi trạng thái đổi.
            </p>
          </div>
        </div>
        <div className="flex items-center gap-2 text-xs text-slate-500">
          {typeof corpusVersion === "number" && (
            <span className="px-2 py-1 rounded-full bg-white/70 border border-slate-200 font-mono text-slate-600" title="Tăng mỗi khi Qdrant ghi/xoá vector — dùng để vô hiệu Semantic Cache">
              🗂️ Corpus v{corpusVersion}
            </span>
          )}
          <Dot ok={wsConnected} dim={false} />
          <span className="font-semibold">
            {wsConnected ? "LIVE" : "RECONNECTING"}
          </span>
          {lastUpdate && (
            <span className="font-mono text-slate-400">
              · {timeAgo(lastUpdate)} ({new Date(lastUpdate * 1000).toLocaleTimeString()})
            </span>
          )}
        </div>
      </div>

      {/* #1 — Hạ tầng lõi (Qdrant/Ollama/Model/Redis/Kafka) */}
      <section className="space-y-3">
        <h3 className="text-sm font-bold text-slate-700 uppercase tracking-wider flex items-center gap-2">
          🩺 Hạ Tầng Lõi
          <span className="text-[11px] font-normal text-slate-400 normal-case">
            probe server-side 5s/lần
          </span>
        </h3>
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-6 gap-3">
          {/* API Server (suy từ WebSocket) */}
          <GlassCard className="p-4 flex flex-col gap-0">
            <div className="flex items-center justify-between mb-1.5">
              <span className="text-xl">🌐</span>
              <Dot ok={wsConnected} />
            </div>
            <p className="font-bold text-sm text-slate-800">API Server</p>
            <p
              className={`text-[11px] font-mono ${
                wsConnected ? "text-emerald-600" : "text-red-600"
              }`}
            >
              {wsConnected ? "WebSocket LIVE" : "mất kết nối"}
            </p>
          </GlassCard>

          {services.map((s) => {
            const modelParts = s.id === "model" ? splitModelMessage(s.message) : null;
            return (
              <GlassCard
                key={s.id}
                className={`p-4 flex flex-col gap-0 ${
                  stale ? "opacity-60" : !s.ok ? "!bg-red-50/80 !border-red-200" : ""
                }`}
              >
                <div className="flex items-center justify-between mb-1.5">
                  <span className="text-xl">{s.icon}</span>
                  <Dot ok={s.ok} dim={stale} />
                </div>
                <p className="font-bold text-sm text-slate-800">{s.name}</p>
                {modelParts ? (
                  <div className="text-[11px] font-mono leading-tight">
                    <p className={modelParts.llm === "ok" ? "text-slate-500" : "text-red-600"}>
                      LLM: {modelParts.llm}
                    </p>
                    <p className={modelParts.embed === "ok" ? "text-slate-500" : "text-red-600"}>
                      Embed: {modelParts.embed}
                    </p>
                  </div>
                ) : (
                  <p
                    className={`text-[11px] font-mono truncate ${
                      s.ok ? "text-slate-500" : "text-red-600"
                    }`}
                    title={s.message}
                  >
                    {s.ok ? `${s.latency_ms.toFixed(0)} ms` : s.message}
                  </p>
                )}
              </GlassCard>
            );
          })}
        </div>
      </section>

      {/* #2 — Nguồn nạp (connectors) */}
      <section className="space-y-3">
        <h3 className="text-sm font-bold text-slate-700 uppercase tracking-wider flex items-center gap-2">
          🔌 Sức Khỏe Nguồn Nạp
          <span className="text-[11px] font-normal text-slate-400 normal-case">
            báo cáo từ scheduler / file-watcher
          </span>
        </h3>
        <div className="flex flex-col gap-2">
          {connectors.map((c) => {
            const disabled = !c.enabled;
            return (
              <GlassCard
                key={c.id}
                className={`flex items-center gap-3 !p-3.5 ${
                  disabled ? "opacity-70" : !c.ok ? "!bg-red-50/80 !border-red-200" : ""
                }`}
              >
                <span className="text-xl shrink-0">{c.icon}</span>
                <div className="min-w-0 flex-1">
                  <div className="flex items-center gap-2">
                    <span className="font-bold text-sm text-slate-800">
                      {c.name}
                    </span>
                    {disabled ? (
                      <span className="px-2 py-0.5 rounded-full text-[10px] font-bold bg-slate-200 text-slate-500">
                        đã tắt
                      </span>
                    ) : (
                      <span
                        className={`px-2 py-0.5 rounded-full text-[10px] font-bold ${
                          c.ok
                            ? "bg-emerald-100 text-emerald-700"
                            : "bg-red-100 text-red-700"
                        }`}
                      >
                        {c.ok ? "kết nối" : "lỗi"}
                      </span>
                    )}
                  </div>
                  <p
                    className="text-[11px] text-slate-500 font-mono truncate"
                    title={c.message}
                  >
                    {c.message || "—"}
                  </p>
                </div>
                {!disabled && <Dot ok={c.ok} />}
                {c.ts > 0 && (
                  <span className="text-[10px] text-slate-400 font-mono shrink-0 hidden sm:block text-right">
                    {timeAgo(c.ts)}
                    <br />
                    {new Date(c.ts * 1000).toLocaleTimeString()}
                  </span>
                )}
              </GlassCard>
            );
          })}
        </div>
      </section>

      {/* #3 — Semantic Cache */}
      {semanticCache && (
        <section className="space-y-3">
          <h3 className="text-sm font-bold text-slate-700 uppercase tracking-wider flex items-center gap-2">
            🧠 Semantic Cache
            <span
              className={`text-[10px] font-bold px-2 py-0.5 rounded-full normal-case ${
                semanticCache.enabled ? "bg-emerald-100 text-emerald-700" : "bg-slate-200 text-slate-500"
              }`}
            >
              {semanticCache.enabled ? "bật" : "tắt"}
            </span>
          </h3>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <PerfCard label="Hit Rate" value={`${(semanticCache.hit_rate * 100).toFixed(0)}%`} tone="emerald" />
            <PerfCard label="Hits / Misses" value={`${semanticCache.hits} / ${semanticCache.misses}`} tone="cyan" />
            <PerfCard label="Ngưỡng Cosine" value={semanticCache.threshold.toFixed(2)} tone="indigo" />
            <PerfCard label="TTL" value={`${Math.round(semanticCache.ttl_seconds / 3600)}h`} tone="purple" />
          </div>
        </section>
      )}

      {/* #4 — Hiệu năng RAG (suy từ trace, không cần backend riêng) */}
      <section className="space-y-3">
        <h3 className="text-sm font-bold text-slate-700 uppercase tracking-wider flex items-center gap-2">
          ⚡ Hiệu Năng Truy Vấn RAG
          <span className="text-[11px] font-normal text-slate-400 normal-case">
            {perf.n} lượt gần nhất
          </span>
        </h3>
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          <PerfCard
            label="Latency p50"
            value={perf.p50 ? `${perf.p50.toFixed(0)} ms` : "—"}
            tone="indigo"
          />
          <PerfCard
            label="Latency p95"
            value={perf.p95 ? `${perf.p95.toFixed(0)} ms` : "—"}
            tone={perf.p95 > 8000 ? "red" : "purple"}
          />
          <PerfCard
            label="Guardrail chặn"
            value={perf.n ? `${perf.blockRate.toFixed(0)}%` : "—"}
            tone={perf.blockRate > 40 ? "amber" : "emerald"}
          />
          <PerfCard
            label="Điểm retrieval TB"
            value={perf.n ? perf.avgScore.toFixed(3) : "—"}
            tone="cyan"
          />
        </div>
        <p className="text-[11px] text-slate-400">
          * Tính trực tiếp từ luồng trace RAG (Tab 2). GPU utilization không có
          trong phạm vi (Ollama không expose — cần nvidia-smi exporter riêng).
        </p>
      </section>

      {/* #5 — Cấu hình hệ thống (GET /config/effective) */}
      {configGroups.length > 0 && (
        <section className="space-y-3">
          <h3 className="text-sm font-bold text-slate-700 uppercase tracking-wider flex items-center gap-2">
            ⚙️ Cấu Hình Hệ Thống
            <span className="text-[11px] font-normal text-slate-400 normal-case">
              /config/effective · 🔒 = đã che secret
            </span>
          </h3>
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {configGroups.map((g) => (
              <GlassCard key={g.label} className="!p-0 overflow-hidden">
                <details className="group">
                  <summary className="cursor-pointer select-none px-4 py-3 flex items-center justify-between hover:bg-slate-50/60">
                    <span className="font-bold text-sm text-slate-800 flex items-center gap-2">
                      <span>{g.icon}</span> {g.label}
                    </span>
                    <span className="text-[11px] text-slate-400 font-mono">
                      {g.fields.length} field
                    </span>
                  </summary>
                  <div className="border-t border-slate-200 divide-y divide-slate-100">
                    {g.fields.map(({ key, value }) => (
                      <div key={key} className="px-4 py-2 flex items-center justify-between gap-3">
                        <span className="text-[11px] text-slate-500">{humanizeKey(key)}</span>
                        <span
                          className={`text-[11px] font-mono text-right truncate max-w-[55%] ${
                            isRedacted(value) ? "text-amber-600" : "text-slate-700"
                          }`}
                          title={String(value)}
                        >
                          {isRedacted(value) && "🔒 "}
                          {formatConfigValue(value)}
                        </span>
                      </div>
                    ))}
                  </div>
                </details>
              </GlassCard>
            ))}
          </div>
        </section>
      )}
    </motion.div>
  );
}

function PerfCard({
  label,
  value,
  tone,
}: {
  label: string;
  value: string;
  tone: "indigo" | "purple" | "amber" | "emerald" | "cyan" | "red";
}) {
  const toneMap: Record<string, string> = {
    indigo: "text-indigo-600",
    purple: "text-purple-600",
    amber: "text-amber-600",
    emerald: "text-emerald-600",
    cyan: "text-cyan-600",
    red: "text-red-600",
  };
  return (
    <GlassCard className="p-4">
      <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
        {label}
      </p>
      <p className={`text-2xl font-extrabold font-mono mt-1 ${toneMap[tone]}`}>
        {value}
      </p>
    </GlassCard>
  );
}
