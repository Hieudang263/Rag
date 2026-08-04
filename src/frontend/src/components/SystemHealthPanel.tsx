"use client";

import React, { useMemo } from "react";
import { motion } from "framer-motion";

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
  const allGood = !stale && infraDown === 0 && connDown === 0;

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
          <Dot ok={wsConnected} dim={false} />
          <span className="font-semibold">
            {wsConnected ? "LIVE" : "RECONNECTING"}
          </span>
          {lastUpdate && (
            <span className="font-mono text-slate-400">
              · {new Date(lastUpdate * 1000).toLocaleTimeString()}
            </span>
          )}
        </div>
      </div>

      {/* #1 — Hạ tầng lõi */}
      <section className="space-y-3">
        <h3 className="text-sm font-bold text-slate-700 uppercase tracking-wider flex items-center gap-2">
          🩺 Hạ Tầng Lõi
          <span className="text-[11px] font-normal text-slate-400 normal-case">
            probe server-side 5s/lần
          </span>
        </h3>
        <div className="grid grid-cols-2 md:grid-cols-3 lg:grid-cols-5 gap-3">
          {/* API Server (suy từ WebSocket) */}
          <div className="p-4 rounded-2xl bg-white/80 border border-slate-200 shadow-sm">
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
          </div>

          {services.map((s) => (
            <div
              key={s.id}
              className={`p-4 rounded-2xl border shadow-sm ${
                stale
                  ? "bg-slate-50 border-slate-200 opacity-60"
                  : s.ok
                    ? "bg-white/80 border-slate-200"
                    : "bg-red-50 border-red-200"
              }`}
            >
              <div className="flex items-center justify-between mb-1.5">
                <span className="text-xl">{s.icon}</span>
                <Dot ok={s.ok} dim={stale} />
              </div>
              <p className="font-bold text-sm text-slate-800">{s.name}</p>
              <p
                className={`text-[11px] font-mono truncate ${
                  s.ok ? "text-slate-500" : "text-red-600"
                }`}
                title={s.message}
              >
                {s.ok ? `${s.latency_ms.toFixed(0)} ms` : s.message}
              </p>
            </div>
          ))}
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
              <div
                key={c.id}
                className={`flex items-center gap-3 px-4 py-3 rounded-xl border shadow-sm ${
                  disabled
                    ? "bg-slate-50 border-slate-200"
                    : c.ok
                      ? "bg-white/80 border-slate-200"
                      : "bg-red-50 border-red-200"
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
                  <span className="text-[10px] text-slate-400 font-mono shrink-0 hidden sm:block">
                    {new Date(c.ts * 1000).toLocaleTimeString()}
                  </span>
                )}
              </div>
            );
          })}
        </div>
      </section>

      {/* #5 — Hiệu năng RAG (suy từ trace, không cần backend riêng) */}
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
    <div className="p-4 rounded-2xl bg-white/80 border border-slate-200 shadow-sm">
      <p className="text-[11px] font-semibold text-slate-500 uppercase tracking-wider">
        {label}
      </p>
      <p className={`text-2xl font-extrabold font-mono mt-1 ${toneMap[tone]}`}>
        {value}
      </p>
    </div>
  );
}
