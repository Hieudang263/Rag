"use client";

import { motion } from "framer-motion";
import { GlassCard } from "./ui/GlassCard";
import { Folder, FileSearch, Scissors, Brain, Database } from "lucide-react";
import { PipelineEvent } from "./RealtimeTable";
import { useMemo } from "react";

interface PipelineFlowProps {
  documents: PipelineEvent[];
}

type NodeId = "inbox" | "parser" | "chunker" | "embedder" | "qdrant";

/**
 * Backend chỉ phát 3 giá trị `step`: `read_and_parse` (đang đọc), `indexing`
 * (đã nạp xong Qdrant) và `completed` (đã xóa vector). Không có event riêng cho
 * chunking/embedding — chúng nằm gọn bên trong bước `indexing`. Vì vậy:
 *   - đang ở `read_and_parse` → in-flight tại Parser;
 *   - đã `indexing`/`completed` → đã ĐI QUA cả 5 node (cumulative).
 * Nhờ tách in-flight khỏi cumulative, luồng không tắt ngóm khi ingest xong.
 */
function useFlowCounts(documents: PipelineEvent[]) {
  return useMemo(() => {
    const inFlight: Record<NodeId, number> = {
      inbox: 0, parser: 0, chunker: 0, embedder: 0, qdrant: 0,
    };
    const done: Record<NodeId, number> = {
      inbox: 0, parser: 0, chunker: 0, embedder: 0, qdrant: 0,
    };
    let totalChunks = 0;

    documents.forEach((doc) => {
      const isRunning = doc.status === "processing" || doc.status === "queued";
      const isDone = doc.status === "success" || doc.status === "ok";

      // Mọi document đã từng xuất hiện đều đã đi qua Inbox.
      done.inbox++;

      if (isRunning) {
        if (doc.step === "queued") inFlight.inbox++;
        else inFlight.parser++;
        return;
      }

      if (!isDone) return; // failed / skipped: không tính là đã đi qua

      done.parser++;
      if (doc.step === "indexing" || doc.step === "completed") {
        done.chunker++;
        done.embedder++;
        done.qdrant++;
        totalChunks += Number(doc.details?.chunks_count ?? 0) || 0;
      }
    });

    return { inFlight, done, totalChunks };
  }, [documents]);
}

export function PipelineFlow({ documents }: PipelineFlowProps) {
  const { inFlight, done, totalChunks } = useFlowCounts(documents);

  const nodes = [
    { id: "inbox" as const, label: "Inbox", icon: <Folder className="w-5 h-5" /> },
    { id: "parser" as const, label: "Parser", icon: <FileSearch className="w-5 h-5" /> },
    {
      id: "chunker" as const,
      label: "Chunker",
      icon: <Scissors className="w-5 h-5" />,
      note: totalChunks > 0 ? `${totalChunks} chunks` : undefined,
    },
    { id: "embedder" as const, label: "Embedder", icon: <Brain className="w-5 h-5" /> },
    { id: "qdrant" as const, label: "Qdrant DB", icon: <Database className="w-5 h-5" /> },
  ];

  const anyInFlight = Object.values(inFlight).some((n) => n > 0);

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ type: "spring", stiffness: 300, damping: 30, delay: 0.15 }}
    >
      <GlassCard className="mb-8">
        <div className="flex items-center justify-between mb-6">
          <h3 className="text-sm font-mono font-semibold uppercase tracking-wider text-ink">
            Luồng Document Qua Hệ Thống
          </h3>
          <span className="text-[11px] font-mono text-ink-soft">
            {anyInFlight ? "● đang xử lý" : "○ nhàn rỗi"} · {done.inbox} tài liệu
          </span>
        </div>

        <div className="flex flex-col md:flex-row items-center justify-between w-full px-2 md:px-6 py-4 overflow-x-auto gap-4 md:gap-0">
          {nodes.map((node, index) => {
            const running = inFlight[node.id];
            const passed = done[node.id];
            const isActive = running > 0;
            const transitionClass = isActive ? "duration-200" : "duration-1000";

            return (
              <div key={node.id} className="flex items-center">
                <div className="flex flex-col items-center gap-2">
                  <div
                    className={`
                      relative flex items-center justify-center w-14 h-14 rounded border-2 transition-all ${transitionClass}
                      ${isActive
                        ? "border-mark-amber bg-mark-amber/5 text-mark-amber"
                        : passed > 0
                          ? "border-mark-green bg-mark-green/5 text-mark-green"
                          : "border-line bg-paper text-ink-soft"
                      }
                    `}
                  >
                    {isActive && (
                      <span className="absolute -inset-1 rounded border border-mark-amber/50 animate-ping" />
                    )}
                    {node.icon}

                    {/* Badge in-flight: số document ĐANG ở bước này */}
                    {isActive && (
                      <span className="absolute -top-2.5 -right-2.5 flex items-center justify-center min-w-[20px] h-5 px-1 rounded-full bg-mark-amber text-white text-[10px] font-mono font-bold">
                        {running}
                      </span>
                    )}
                  </div>

                  <span
                    className={`text-xs font-mono font-medium transition-colors ${transitionClass} ${
                      isActive ? "text-mark-amber" : passed > 0 ? "text-mark-green" : "text-ink-soft"
                    }`}
                  >
                    {node.label}
                  </span>

                  {/* Cumulative: tổng đã đi qua — giữ luồng "có dấu vết" khi rảnh */}
                  <span className="text-[10px] font-mono text-ink-soft h-3">
                    {node.note ?? (passed > 0 ? `${passed} đã qua` : "")}
                  </span>
                </div>

                {/* Cạnh nối: hạt chạy khi có document in-flight, tĩnh khi rảnh */}
                {index < nodes.length - 1 && (
                  <div className="hidden md:flex items-center mx-3 lg:mx-6">
                    <div className="relative w-16 h-px bg-line overflow-visible">
                      <div
                        className={`absolute inset-0 transition-colors ${transitionClass} ${
                          isActive ? "bg-mark-amber" : passed > 0 ? "bg-mark-green/60" : "bg-line"
                        }`}
                      />
                      {isActive && (
                        <motion.span
                          className="absolute top-1/2 -translate-y-1/2 w-1.5 h-1.5 rounded-full bg-mark-amber"
                          animate={{ left: ["0%", "100%"], opacity: [0, 1, 1, 0] }}
                          transition={{ duration: 1.1, repeat: Infinity, ease: "linear" }}
                        />
                      )}
                    </div>
                  </div>
                )}
              </div>
            );
          })}
        </div>
      </GlassCard>
    </motion.div>
  );
}
