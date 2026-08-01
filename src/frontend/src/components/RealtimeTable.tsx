"use client";

import { motion, AnimatePresence } from "framer-motion";
import { GlassCard } from "./ui/GlassCard";

type PipelineStep = 'queued' | 'read_and_parse' | 'chunking' | 'embedding' | 'indexing' | 'completed';
type PipelineStatus = 'queued' | 'processing' | 'ok' | 'success' | 'failed' | 'skipped';

export interface PipelineEvent {
  file_path: string;
  filename: string;
  status: PipelineStatus;
  step: PipelineStep;
  timestamp: number;
  details?: Record<string, any>;
}

const STEPS: PipelineStep[] = ['queued', 'read_and_parse', 'chunking', 'embedding', 'indexing', 'completed'];

export function RealtimeTable({ documents }: { documents: PipelineEvent[] }) {
  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ type: "spring", stiffness: 300, damping: 30, delay: 0.3 }}
    >
      <GlassCard className="overflow-hidden">
        <h3 className="text-sm font-mono font-semibold uppercase tracking-wider text-ink mb-6">
          Live Pipeline Stream
        </h3>

        {documents.length === 0 ? (
          <div className="py-12 text-center text-ink-soft text-sm">
            Đang chờ sự kiện tài liệu...
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr>
                  <th className="pb-4 pt-2 px-4 text-[11px] font-mono font-medium text-ink-soft uppercase tracking-wider border-b border-line">Document</th>
                  <th className="pb-4 pt-2 px-4 text-[11px] font-mono font-medium text-ink-soft uppercase tracking-wider border-b border-line">Status</th>
                  <th className="pb-4 pt-2 px-4 text-[11px] font-mono font-medium text-ink-soft uppercase tracking-wider border-b border-line">Progress</th>
                  <th className="pb-4 pt-2 px-4 text-[11px] font-mono font-medium text-ink-soft uppercase tracking-wider border-b border-line text-right">Time</th>
                </tr>
              </thead>
              <tbody>
                <AnimatePresence>
                  {documents.map((doc) => (
                    <motion.tr
                      key={doc.file_path}
                      initial={{ opacity: 0, backgroundColor: 'rgba(226,147,46,0.08)' }}
                      animate={{ opacity: 1, backgroundColor: 'transparent' }}
                      exit={{ opacity: 0 }}
                      transition={{ duration: 0.5 }}
                      className="border-b border-line hover:bg-paper/60 transition-colors"
                    >
                      <td className="py-4 px-4">
                        <div className="font-medium text-ink text-sm">
                          {doc.filename || (doc.file_path ? doc.file_path.split('/').pop() : 'Document')}
                        </div>
                        <div className="text-xs text-ink-soft truncate max-w-[250px]" title={doc.file_path || ''}>
                          {doc.file_path || 'unknown'}
                        </div>
                      </td>
                      <td className="py-4 px-4">
                        <StatusBadge status={doc.status || 'processing'} />
                      </td>
                      <td className="py-4 px-4">
                        <PipelineStepper currentStep={doc.step || 'read_and_parse'} status={doc.status || 'processing'} />
                      </td>
                      <td className="py-4 px-4 text-right text-xs font-mono text-ink-soft whitespace-nowrap">
                        {new Date((doc.timestamp || Date.now() / 1000) * 1000).toLocaleTimeString()}
                      </td>
                    </motion.tr>
                  ))}
                </AnimatePresence>
              </tbody>
            </table>
          </div>
        )}
      </GlassCard>
    </motion.div>
  );
}

function StatusBadge({ status }: { status: PipelineStatus }) {
  const safeStatus = (status || 'processing').toLowerCase() as PipelineStatus;
  const styles: Record<string, string> = {
    queued: "bg-mark-amber/10 text-mark-amber border-mark-amber/30",
    processing: "bg-mark-amber/10 text-mark-amber border-mark-amber/30",
    success: "bg-mark-green/10 text-mark-green border-mark-green/30",
    ok: "bg-mark-green/10 text-mark-green border-mark-green/30",
    failed: "bg-mark-red/10 text-mark-red border-mark-red/30",
    skipped: "bg-line/40 text-ink-soft border-line",
  };
  const badgeStyle = styles[safeStatus] || styles.processing;

  return (
    <span className={`inline-flex items-center px-2.5 py-1 rounded border font-mono text-[10px] font-bold ${badgeStyle}`}>
      {safeStatus.toUpperCase()}
    </span>
  );
}

function PipelineStepper({ currentStep, status }: { currentStep: PipelineStep, status: PipelineStatus }) {
  const currentIndex = STEPS.indexOf(currentStep);

  return (
    <div className="flex items-center gap-1">
      {STEPS.map((step, idx) => {
        const isCompleted = idx < currentIndex || (idx === STEPS.length - 1 && (status === 'success' || status === 'ok'));
        const isActive = idx === currentIndex && (status === 'processing' || status === 'queued');
        const isError = idx === currentIndex && status === 'failed';

        let dotClass = "w-2 h-2 rounded-sm transition-all duration-300 ";

        if (isError) {
          dotClass += "bg-mark-red";
        } else if (isActive) {
          dotClass += "bg-mark-amber animate-pulse scale-125";
        } else if (isCompleted) {
          dotClass += "bg-mark-green";
        } else {
          dotClass += "bg-line";
        }

        return (
          <div key={step} className="flex items-center group relative" title={step.replace(/_/g, ' ')}>
            <div className={dotClass} />
            {idx < STEPS.length - 1 && (
              <div className={`h-px w-3 mx-1 transition-colors ${idx < currentIndex ? 'bg-mark-green' : 'bg-line'}`} />
            )}
          </div>
        );
      })}
    </div>
  );
}
