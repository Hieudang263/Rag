"use client";

import { motion } from "framer-motion";
import { GlassCard } from "./ui/GlassCard";
import { Folder, FileSearch, Scissors, Brain, Database, ArrowRight } from "lucide-react";
import { PipelineEvent } from "./RealtimeTable";
import { useMemo } from "react";

interface PipelineFlowProps {
  documents: PipelineEvent[];
}

export function PipelineFlow({ documents }: PipelineFlowProps) {
  // Aggregate counts of documents currently in each step
  const activeCounts = useMemo(() => {
    const counts = {
      queued: 0,
      read_and_parse: 0,
      chunking: 0,
      embedding: 0,
      indexing: 0,
    };

    documents.forEach((doc) => {
      if (doc.status === 'processing' || doc.status === 'queued') {
        if (doc.step in counts) {
          counts[doc.step as keyof typeof counts]++;
        }
      }
    });

    return counts;
  }, [documents]);

  const nodes = [
    { id: 'queued', label: 'Inbox', icon: <Folder className="w-6 h-6" />, count: activeCounts.queued },
    { id: 'read_and_parse', label: 'Parser', icon: <FileSearch className="w-6 h-6" />, count: activeCounts.read_and_parse },
    { id: 'chunking', label: 'Chunker', icon: <Scissors className="w-6 h-6" />, count: activeCounts.chunking },
    { id: 'embedding', label: 'Embedder', icon: <Brain className="w-6 h-6" />, count: activeCounts.embedding },
    { id: 'indexing', label: 'Qdrant DB', icon: <Database className="w-6 h-6" />, count: activeCounts.indexing },
  ];

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ type: "spring", stiffness: 300, damping: 30, delay: 0.15 }}
    >
      <GlassCard className="mb-8">
        <h3 className="text-lg font-semibold text-slate-900 mb-6">Real-time Architecture Flow</h3>

        <div className="flex flex-col md:flex-row items-center justify-between w-full px-4 md:px-12 py-4 overflow-x-auto gap-4 md:gap-0">
          {nodes.map((node, index) => {
            const isActive = node.count > 0;
            // Dùng duration-200 cho sáng lên nhanh, duration-1000 cho tắt dần từ từ
            const transitionClass = isActive ? "duration-200" : "duration-1000";

            return (
              <div key={node.id} className="flex items-center">

                {/* Node Box */}
                <div className="flex flex-col items-center gap-3">
                  <div
                    className={`
                      relative flex items-center justify-center w-16 h-16 rounded-2xl border-2 transition-all ${transitionClass}
                      ${isActive
                        ? 'border-cyan-400 bg-cyan-100/50 text-cyan-600 shadow-[0_0_20px_rgba(34,211,238,0.6)] scale-110'
                        : 'border-slate-200 bg-slate-50 text-slate-400 shadow-sm scale-100'
                      }
                    `}
                  >
                    {node.icon}

                    {/* Floating badge for active files */}
                    {isActive && (
                      <span className="absolute -top-3 -right-3 flex items-center justify-center min-w-[24px] h-6 px-1.5 rounded-full bg-purple-600 text-white text-xs font-bold shadow-lg animate-bounce">
                        {node.count}
                      </span>
                    )}
                  </div>
                  <span className={`text-sm font-medium transition-colors ${transitionClass} ${isActive ? 'text-cyan-700' : 'text-slate-500'}`}>
                    {node.label}
                  </span>
                </div>

                {/* Arrow Connector */}
                {index < nodes.length - 1 && (
                  <div className="hidden md:flex flex-col items-center mx-4 lg:mx-8">
                    <ArrowRight
                      className={`w-6 h-6 transition-colors ${transitionClass} ${isActive ? 'text-cyan-400' : 'text-slate-300'}`}
                    />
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
