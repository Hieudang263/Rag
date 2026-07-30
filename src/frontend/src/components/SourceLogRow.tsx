"use client";

import { motion } from "framer-motion";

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
  icon: string;
  color: string;
}

/** Màu dòng log theo status do backend gửi (`_publish_pipeline_update`). */
function statusStyle(status: string): { row: string; badge: string } {
  switch (status) {
    case "failed":
      return { row: "text-red-700 bg-red-50/70", badge: "bg-red-100 text-red-700 border-red-200" };
    case "success":
    case "ok":
      return { row: "text-slate-700", badge: "bg-emerald-100 text-emerald-700 border-emerald-200" };
    case "processing":
    case "queued":
      return { row: "text-slate-700", badge: "bg-amber-100 text-amber-700 border-amber-200" };
    default:
      return { row: "text-slate-600", badge: "bg-slate-100 text-slate-600 border-slate-200" };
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
      animate={{ scale: isActive ? 1.005 : 1 }}
      transition={{ duration: 0.2 }}
      className={`flex flex-col md:flex-row rounded-2xl border overflow-hidden backdrop-blur transition-all duration-300 ${
        isActive
          ? "bg-white border-cyan-500 shadow-lg ring-2 ring-cyan-400/30"
          : "bg-white/90 border-slate-200 shadow-sm hover:shadow-md"
      }`}
    >
      {/* Khối nhận dạng nguồn — bề rộng cố định để 5 hàng thẳng cột với nhau */}
      <div className="w-full md:w-60 shrink-0 p-4 md:border-r border-slate-200 bg-slate-50/60 flex md:flex-col md:justify-center items-center md:items-start gap-3 md:gap-1.5">
        <div className="flex items-center gap-2">
          <span className="text-2xl leading-none">{source.icon}</span>
          <span
            className={`text-[10px] uppercase font-extrabold px-2 py-0.5 rounded-full text-white bg-gradient-to-r ${source.color}`}
          >
            {source.id}
          </span>
          {isActive && <span className="w-2 h-2 rounded-full bg-cyan-500 animate-pulse" />}
        </div>

        <div className="min-w-0">
          <h3 className="font-bold text-slate-900 text-sm truncate">{source.name}</h3>
          <p className="text-[11px] text-slate-500 truncate" title={source.desc}>
            {source.desc}
          </p>
        </div>

        <span className="text-[10px] font-mono text-slate-500 md:mt-1 whitespace-nowrap">
          {logs.length} log{logs.length === 1 ? "" : "s"}
        </span>
      </div>

      {/* Log — mỗi bản ghi một dòng ngang, tận dụng hết chiều rộng còn lại */}
      <div className="flex-1 min-w-0 max-h-32 overflow-y-auto p-2 font-mono text-[11px]">
        {logs.length === 0 ? (
          <div className="h-full flex items-center px-2 py-3 text-slate-400 italic">
            Sẵn sàng chờ sự thay đổi...
          </div>
        ) : (
          <div className="divide-y divide-slate-100">
            {logs.map((log, idx) => {
              const style = statusStyle(log.status);
              return (
                <div
                  key={`${log.filePath}-${log.time}-${idx}`}
                  className={`flex items-center gap-3 px-2 py-1 rounded ${style.row}`}
                  title={log.filePath}
                >
                  <span className="text-indigo-600 font-bold shrink-0">[{log.time}]</span>

                  <span className="shrink-0 max-w-[220px] truncate font-semibold text-slate-900">
                    {log.filename}
                  </span>

                  <span
                    className={`shrink-0 px-1.5 py-px rounded border text-[10px] font-bold uppercase ${style.badge}`}
                  >
                    {log.stage}
                  </span>

                  <span className="flex-1 min-w-0 truncate" title={log.message}>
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
