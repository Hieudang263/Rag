"use client";

import { motion } from "framer-motion";
import React from "react";

export interface SourceLogEntry {
  time: string;
  filename: string;
  stage: string;
  message: string;
  status: string;
  filePath: string;
}

export interface SourceMeta {
  id: string;
  name: string;
  desc: string;
  /** Lucide icon element, e.g. <Folder className="w-5 h-5" /> */
  icon: React.ReactNode;
}

/** Màu dòng log theo status do backend gửi (`_publish_pipeline_update`). */
function statusStyle(status: string): { row: string; badge: string } {
  switch (status) {
    case "failed":
      return { row: "text-mark-red bg-mark-red/5", badge: "bg-mark-red/10 text-mark-red border-mark-red/30" };
    case "success":
    case "ok":
      return { row: "text-ink", badge: "bg-mark-green/10 text-mark-green border-mark-green/30" };
    case "processing":
    case "queued":
      return { row: "text-ink", badge: "bg-mark-amber/10 text-mark-amber border-mark-amber/30" };
    default:
      return { row: "text-ink-soft", badge: "bg-line/40 text-ink-soft border-line" };
  }
}

interface SourceLogRowProps {
  source: SourceMeta;
  logs: SourceLogEntry[];
  isActive: boolean;
}

/**
 * Một nguồn thu thập = một HÀNG NGANG full-width: khối nhận dạng cố định bên
 * trái, dòng log cuộn bên phải. Bố cục này cho log cả chiều rộng trang thay vì
 * một cột 1/5 khiến mọi dòng bị xuống hàng.
 */
export function SourceLogRow({ source, logs, isActive }: SourceLogRowProps) {
  return (
    <motion.div
      layout
      animate={{ scale: isActive ? 1.004 : 1 }}
      transition={{ duration: 0.2 }}
      className={`blueprint-panel glass-toggle-target flex flex-col md:flex-row rounded-lg border overflow-hidden transition-colors duration-300 ${
        isActive
          ? "bg-panel border-mark-amber shadow-[0_0_0_1px_var(--color-mark-amber)]"
          : "bg-panel border-line"
      }`}
    >
      {/* Khối nhận dạng nguồn — bề rộng cố định để 5 hàng thẳng cột với nhau */}
      <div className="w-full md:w-60 shrink-0 p-4 md:border-r border-line bg-paper/60 glass-toggle-inner flex md:flex-col md:justify-center items-center md:items-start gap-3 md:gap-1.5">
        <div className="flex items-center gap-2">
          <span className="flex items-center justify-center w-8 h-8 rounded border border-line bg-panel text-ink-soft">
            {source.icon}
          </span>
          <span className="text-[10px] uppercase font-mono font-bold tracking-wider px-2 py-0.5 rounded border border-line text-ink-soft">
            {source.id}
          </span>
          {isActive && <span className="w-1.5 h-1.5 rounded-full bg-mark-amber animate-pulse" />}
        </div>

        <div className="min-w-0">
          <h3 className="font-semibold text-ink text-sm truncate">{source.name}</h3>
          <p className="text-[11px] text-ink-soft truncate" title={source.desc}>
            {source.desc}
          </p>
        </div>

        <span className="text-[10px] font-mono text-ink-soft md:mt-1 whitespace-nowrap">
          {logs.length} log{logs.length === 1 ? "" : "s"}
        </span>
      </div>

      {/* Log — mỗi bản ghi một dòng ngang, tận dụng hết chiều rộng còn lại */}
      <div className="flex-1 min-w-0 max-h-32 overflow-y-auto p-2 font-mono text-[11px]">
        {logs.length === 0 ? (
          <div className="h-full flex items-center px-2 py-3 text-ink-soft italic">
            Sẵn sàng chờ sự thay đổi...
          </div>
        ) : (
          <div className="divide-y divide-line">
            {logs.map((log, idx) => {
              const style = statusStyle(log.status);
              return (
                <div
                  key={`${log.filePath}-${log.time}-${idx}`}
                  className={`flex items-center gap-3 px-2 py-1 rounded ${style.row}`}
                  title={log.filePath}
                >
                  <span className="text-ink-soft font-semibold shrink-0">[{log.time}]</span>

                  <span className="shrink-0 max-w-[220px] truncate font-semibold text-ink">
                    {log.filename}
                  </span>

                  <span
                    className={`shrink-0 px-1.5 py-px rounded border text-[10px] font-bold uppercase ${style.badge}`}
                  >
                    {log.stage}
                  </span>

                  <span className="flex-1 min-w-0 truncate text-ink-soft" title={log.message}>
                    {log.message}
                  </span>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </motion.div>
  );
}
