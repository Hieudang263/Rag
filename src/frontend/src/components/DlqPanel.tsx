"use client";

import React from "react";

export interface DlqItem {
  source: string;
  error: string;
  ts: number;
}

interface Props {
  total: number;
  recent: DlqItem[];
}

/** Dead-Letter Queue: file "chết hẳn" sau khi retry hết lượt / parse hỏng.
 *  Đây là tín hiệu reliability quan trọng — job stats gộp chung, còn đây chỉ
 *  ra đúng file cần con người can thiệp (sửa/replay). */
export function DlqPanel({ total, recent }: Props) {
  const empty = total === 0;
  return (
    <div className="bg-white/80 rounded-2xl border border-slate-200 shadow-sm p-5">
      <div className="flex flex-wrap items-center justify-between gap-3 mb-3">
        <h2 className="text-base font-bold text-slate-800 flex items-center gap-2">
          🪦 Dead-Letter Queue
          <span className="text-[11px] font-normal text-slate-400">
            file thất bại vĩnh viễn (đã đẩy <code>document-file-dlq</code>)
          </span>
        </h2>
        <span
          className={`px-3 py-1 rounded-full text-xs font-bold ${
            empty
              ? "bg-emerald-100 text-emerald-700"
              : "bg-red-100 text-red-700"
          }`}
        >
          {empty ? "0 — sạch" : `${total} file`}
        </span>
      </div>

      {empty ? (
        <p className="text-xs text-slate-400 italic py-2">
          Chưa có file nào rơi vào DLQ. 👍
        </p>
      ) : (
        <div className="overflow-x-auto max-h-[280px] overflow-y-auto">
          <table className="w-full text-xs">
            <thead className="text-slate-500 border-b border-slate-200 sticky top-0 bg-white">
              <tr>
                <th className="text-left py-2 pr-3 font-semibold">Tài liệu</th>
                <th className="text-left py-2 pr-3 font-semibold">Lỗi</th>
                <th className="text-right py-2 font-semibold">Thời điểm</th>
              </tr>
            </thead>
            <tbody>
              {recent.map((it, idx) => (
                <tr
                  key={`${it.source}-${it.ts}-${idx}`}
                  className="border-b border-slate-100 last:border-0"
                >
                  <td className="py-2 pr-3 text-slate-700 font-medium">
                    <span title={it.source}>
                      {it.source.split("/").pop() || it.source}
                    </span>
                  </td>
                  <td
                    className="py-2 pr-3 text-red-600 font-mono max-w-[320px] truncate"
                    title={it.error}
                  >
                    {it.error}
                  </td>
                  <td className="py-2 text-right text-slate-400 font-mono whitespace-nowrap">
                    {it.ts ? new Date(it.ts * 1000).toLocaleTimeString() : "—"}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
