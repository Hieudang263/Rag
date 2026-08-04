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
 * Backend phát step THẬT theo tiến độ pipeline: `queued` → `read_and_parse` →
 * `chunking` → `embedding` → `indexing` → `completed` (xóa vector). Mỗi step
 * in-flight sáng đúng node tương ứng — không còn giả lập "nhảy cóc" từ Parser
 * thẳng lên Qdrant. Tách in-flight khỏi cumulative để luồng không tắt ngóm khi
 * ingest xong (done vẫn giữ lịch sử đã đi qua).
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
        else if (doc.step === "chunking") inFlight.chunker++;
        else if (doc.step === "embedding") inFlight.embedder++;
        else if (doc.step === "indexing") inFlight.qdrant++;
        else inFlight.parser++; // read_and_parse (mặc định lúc mới bắt đầu)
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
    { id: "inbox" as const, label: "Inbox", icon: <Folder className="w-6 h-6" /> },
    { id: "parser" as const, label: "Parser", icon: <FileSearch className="w-6 h-6" /> },
    {
      id: "chunker" as const,
      label: "Chunker",
      icon: <Scissors className="w-6 h-6" />,
      note: totalChunks > 0 ? `${totalChunks} chunks` : undefined,
    },
    { id: "embedder" as const, label: "Embedder", icon: <Brain className="w-6 h-6" /> },
    { id: "qdrant" as const, label: "Qdrant DB", icon: <Database className="w-6 h-6" /> },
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
          <h3 className="text-lg font-semibold text-slate-900">
            Luồng Document Qua Hệ Thống
          </h3>
          <span className="text-xs font-mono text-slate-500">
            {anyInFlight ? "⚡ đang xử lý" : "○ nhàn rỗi"} · {done.inbox} tài liệu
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
                      relative flex items-center justify-center w-16 h-16 rounded-2xl border-2 transition-all ${transitionClass}
                      ${isActive
                        ? "border-cyan-400 bg-cyan-100/50 text-cyan-600 shadow-[0_0_20px_rgba(34,211,238,0.6)] scale-110"
                        : passed > 0
                          ? "border-emerald-300 bg-emerald-50 text-emerald-600 shadow-sm scale-100"
                          : "border-slate-200 bg-slate-50 text-slate-400 shadow-sm scale-100"
                      }
                    `}
                  >
                    {node.icon}

                    {/* Badge in-flight: số document ĐANG ở bước này */}
                    {isActive && (
                      <span className="absolute -top-3 -right-3 flex items-center justify-center min-w-[24px] h-6 px-1.5 rounded-full bg-purple-600 text-white text-xs font-bold shadow-lg animate-bounce">
                        {running}
                      </span>
                    )}
                  </div>

                  <span
                    className={`text-sm font-medium transition-colors ${transitionClass} ${
                      isActive ? "text-cyan-700" : passed > 0 ? "text-emerald-700" : "text-slate-500"
                    }`}
                  >
                    {node.label}
                  </span>

                  {/* Cumulative: tổng đã đi qua — giữ luồng "có dấu vết" khi rảnh */}
                  <span className="text-[10px] font-mono text-slate-400 h-3">
                    {node.note ?? (passed > 0 ? `${passed} đã qua` : "")}
                  </span>
                </div>

                {/* Cạnh nối: hạt chạy khi có document in-flight, tĩnh khi rảnh */}
                {index < nodes.length - 1 && (
                  <div className="hidden md:flex items-center mx-3 lg:mx-6">
                    <div className="relative w-16 h-0.5 rounded-full bg-slate-200 overflow-visible">
                      <div
                        className={`absolute inset-0 rounded-full transition-colors ${transitionClass} ${
                          isActive ? "bg-cyan-400" : passed > 0 ? "bg-emerald-200" : "bg-slate-200"
                        }`}
                      />
                      {isActive && (
                        <motion.span
                          className="absolute top-1/2 -translate-y-1/2 w-2 h-2 rounded-full bg-cyan-500 shadow-[0_0_8px_rgba(34,211,238,0.9)]"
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
