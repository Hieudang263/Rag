"use client";

import React, { useMemo } from "react";
import {
  LineChart,
  Line,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
  Legend,
} from "recharts";

export interface TriadPoint {
  evaluated_at: number;
  sampled?: number;
  context_relevance: number | null;
  groundedness: number | null;
  answer_relevance: number | null;
  overall: number | null;
}

interface Props {
  history: TriadPoint[]; // cũ → mới
}

const LINES = [
  { key: "context_relevance", name: "Context Relevance", color: "#0891b2" },
  { key: "groundedness", name: "Groundedness", color: "#9333ea" },
  { key: "answer_relevance", name: "Answer Relevance", color: "#059669" },
  { key: "overall", name: "Overall", color: "#4f46e5" },
] as const;

export function RagTriadChart({ history }: Props) {
  const data = useMemo(
    () =>
      history
        .filter((p) => p.overall != null)
        .map((p) => ({
          time: new Date(p.evaluated_at * 1000).toLocaleTimeString([], {
            hour: "2-digit",
            minute: "2-digit",
          }),
          context_relevance: p.context_relevance,
          groundedness: p.groundedness,
          answer_relevance: p.answer_relevance,
          overall: p.overall,
        })),
    [history]
  );

  const latest = data.length ? data[data.length - 1] : null;

  return (
    <div className="bg-white/80 rounded-2xl border border-slate-200 shadow-sm p-5 space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-base font-bold text-slate-800 flex items-center gap-2">
          📊 RAG Triad — Chất Lượng Trả Lời (LLM-judge)
          <span className="text-[11px] font-normal text-slate-400">
            chấm ngầm định kỳ, 0–1 càng cao càng tốt
          </span>
        </h2>
      </div>

      {/* Điểm mới nhất dạng thẻ */}
      {latest ? (
        <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
          {LINES.map((l) => {
            const v = latest[l.key as keyof typeof latest] as number | null;
            return (
              <div
                key={l.key}
                className="p-3 rounded-xl border border-slate-200 bg-slate-50"
              >
                <p className="text-[11px] font-semibold text-slate-500">
                  {l.name}
                </p>
                <p
                  className="text-xl font-extrabold font-mono mt-0.5"
                  style={{ color: l.color }}
                >
                  {v != null ? v.toFixed(3) : "—"}
                </p>
              </div>
            );
          })}
        </div>
      ) : (
        <div className="p-8 text-center">
          <span className="text-3xl">📉</span>
          <p className="text-sm text-slate-500 mt-2">
            Chưa có dữ liệu chấm điểm. Cần vài lượt chat RAG rồi chờ chu kỳ eval
            (hoặc bấm chạy: <code>POST /eval/rag-triad/run</code>).
          </p>
        </div>
      )}

      {/* Chart xu hướng */}
      {data.length >= 2 && (
        <div className="h-[280px] w-full">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} margin={{ top: 10, right: 20, left: -10, bottom: 0 }}>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(0,0,0,0.05)" vertical={false} />
              <XAxis
                dataKey="time"
                stroke="#64748b"
                tick={{ fill: "#64748b", fontSize: 11 }}
                tickLine={false}
                axisLine={false}
              />
              <YAxis
                domain={[0, 1]}
                stroke="#64748b"
                tick={{ fill: "#64748b", fontSize: 11 }}
                tickLine={false}
                axisLine={false}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: "rgba(255,255,255,0.95)",
                  borderColor: "rgba(0,0,0,0.1)",
                  borderRadius: "8px",
                  fontSize: "12px",
                  boxShadow: "0 4px 20px rgba(0,0,0,0.1)",
                }}
              />
              <Legend wrapperStyle={{ fontSize: "11px" }} />
              {LINES.map((l) => (
                <Line
                  key={l.key}
                  type="monotone"
                  dataKey={l.key}
                  name={l.name}
                  stroke={l.color}
                  strokeWidth={l.key === "overall" ? 3 : 2}
                  dot={false}
                  connectNulls
                />
              ))}
            </LineChart>
          </ResponsiveContainer>
        </div>
      )}
    </div>
  );
}
