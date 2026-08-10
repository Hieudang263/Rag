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
        <h3 className="text-lg font-semibold text-slate-900 mb-6">Live Pipeline Stream</h3>

        {documents.length === 0 ? (
          <div className="py-12 text-center text-slate-500">
            Waiting for document events from Kafka...
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left border-collapse">
              <thead>
                <tr>
                  <th className="pb-4 pt-2 px-4 text-xs font-medium text-slate-500 uppercase tracking-wider border-b border-[rgba(0,0,0,0.05)]">Document</th>
                  <th className="pb-4 pt-2 px-4 text-xs font-medium text-slate-500 uppercase tracking-wider border-b border-[rgba(0,0,0,0.05)]">Status</th>
                  <th className="pb-4 pt-2 px-4 text-xs font-medium text-slate-500 uppercase tracking-wider border-b border-[rgba(0,0,0,0.05)]">Progress</th>
                  <th className="pb-4 pt-2 px-4 text-xs font-medium text-slate-500 uppercase tracking-wider border-b border-[rgba(0,0,0,0.05)] text-right">Time</th>
                </tr>
              </thead>
              <tbody>
                <AnimatePresence>
                  {documents.map((doc) => (
                    <motion.tr
                      key={doc.file_path}
                      initial={{ opacity: 0, backgroundColor: 'rgba(8,145,178,0.1)' }}
                      animate={{ opacity: 1, backgroundColor: 'transparent' }}
                      exit={{ opacity: 0 }}
                      transition={{ duration: 0.5 }}
                      className="border-b border-[rgba(0,0,0,0.02)] hover:bg-[rgba(0,0,0,0.02)] transition-colors"
                    >
                      <td className="py-4 px-4">
                        <div className="font-medium text-slate-900">
                          {doc.filename || (doc.file_path ? doc.file_path.split('/').pop() : 'Document')}
                        </div>
                        <div className="text-xs text-slate-500 truncate max-w-[250px]" title={doc.file_path || ''}>
                          {doc.file_path || 'unknown'}
                        </div>
                      </td>
                      <td className="py-4 px-4">
                        <StatusBadge status={doc.status || 'processing'} />
                      </td>
                      <td className="py-4 px-4">
                        <PipelineStepper currentStep={doc.step || 'read_and_parse'} status={doc.status || 'processing'} />
                      </td>
                      <td className="py-4 px-4 text-right text-xs text-slate-500 whitespace-nowrap">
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
    queued: "bg-orange-500/20 text-orange-600 border-orange-500/30",
    processing: "bg-cyan-500/20 text-cyan-600 border-cyan-500/30",
    success: "bg-emerald-500/20 text-emerald-600 border-emerald-500/30",
    ok: "bg-emerald-500/20 text-emerald-600 border-emerald-500/30",
    failed: "bg-red-500/20 text-red-600 border-red-500/30",
    skipped: "bg-slate-500/20 text-slate-600 border-slate-500/30",
  };
  const badgeStyle = styles[safeStatus] || styles.processing;

  return (
    <span className={`inline-flex items-center px-2.5 py-1 rounded-full text-xs font-semibold border ${badgeStyle}`}>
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

        let dotClass = "w-2.5 h-2.5 rounded-full transition-all duration-300 ";

        if (isError) {
          dotClass += "bg-red-500 shadow-[0_0_8px_rgba(239,68,68,0.8)]";
        } else if (isActive) {
          dotClass += "bg-cyan-400 shadow-[0_0_8px_rgba(6,182,212,0.8)] animate-pulse scale-125";
        } else if (isCompleted) {
          dotClass += "bg-emerald-400";
        } else {
          dotClass += "bg-slate-700";
        }

        return (
          <div key={step} className="flex items-center group relative" title={step.replace(/_/g, ' ')}>
            <div className={dotClass} />
            {idx < STEPS.length - 1 && (
              <div className={`h-[2px] w-3 mx-1 transition-colors ${idx < currentIndex ? 'bg-emerald-400' : 'bg-slate-700'}`} />
            )}
          </div>
        );
      })}
    </div>
  );
}
