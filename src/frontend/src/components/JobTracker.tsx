"use client";

import React from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { CheckCircle2, CircleDashed, FileIcon, AlertCircle, XCircle } from 'lucide-react';

export type PipelineJob = {
  file_path: string;
  status: 'queued' | 'processing' | 'ok' | 'success' | 'failed' | 'skipped';
  step: string;
  timestamp?: number;
  updated_at?: number;
  details?: Record<string, any>;
};

const StatusIcon = ({ status }: { status: string; step: string }) => {
  if (status === 'processing') return <CircleDashed className="w-5 h-5 text-mark-amber animate-spin" />;
  if (status === 'ok') return <CheckCircle2 className="w-5 h-5 text-mark-green" />;
  if (status === 'failed') return <XCircle className="w-5 h-5 text-mark-red" />;
  if (status === 'skipped') return <AlertCircle className="w-5 h-5 text-ink-soft" />;
  return <CircleDashed className="w-5 h-5 text-ink-soft" />;
};

const PipelineSteps = ['read_and_parse', 'chunking', 'embedding', 'indexing'];

const StepIndicator = ({ currentStep, status }: { currentStep: string; status: string }) => {
  const currentIndex = PipelineSteps.indexOf(currentStep);

  return (
    <div className="flex items-center space-x-2 mt-4">
      {PipelineSteps.map((step, index) => {
        const isCompleted = index < currentIndex || (index === currentIndex && status === 'ok');
        const isCurrent = index === currentIndex && status === 'processing';

        return (
          <div key={step} className="flex items-center">
            <div className={`relative flex items-center justify-center w-8 h-8 rounded border-2
              ${isCompleted ? 'border-mark-green bg-mark-green/5 text-mark-green' :
                isCurrent ? 'border-mark-amber bg-mark-amber/5 text-mark-amber' :
                'border-line text-ink-soft bg-paper'}`}>

              {isCurrent && (
                <span className="absolute inset-0 rounded border border-mark-amber/50 animate-pulse" />
              )}
              <span className="text-xs font-mono font-semibold">{index + 1}</span>
            </div>
            {index < PipelineSteps.length - 1 && (
              <div className={`h-px w-8 mx-1 ${isCompleted ? 'bg-mark-green' : 'bg-line'}`} />
            )}
          </div>
        );
      })}
    </div>
  );
};

export const JobTracker = ({ jobs, isConnected }: { jobs: PipelineJob[], isConnected: boolean }) => {

  return (
    <div className="w-full max-w-5xl mx-auto p-6 space-y-8">
      <div className="blueprint-panel flex items-center justify-between bg-panel p-6 rounded-lg border border-line">
        <div>
          <h2 className="text-2xl font-mono font-semibold text-ink">
            Pipeline Live Monitor
          </h2>
          <p className="text-ink-soft mt-1 text-sm">Mirror's Edge OS - Data Ingestion Protocol</p>
        </div>
        <div className="flex items-center space-x-4">
          <div className="flex items-center space-x-3 px-4 py-2 bg-paper rounded border border-line">
            <div className={`w-2 h-2 rounded-full ${isConnected ? 'bg-mark-green' : 'bg-mark-red'}`} />
            <span className="text-xs font-mono font-medium text-ink">{isConnected ? 'System Online' : 'Disconnected'}</span>
          </div>
        </div>
      </div>

      <div className="grid gap-6">
        <AnimatePresence>
          {jobs.length === 0 ? (
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              className="text-center p-12 bg-panel rounded-lg border border-dashed border-line"
            >
              <FileIcon className="w-10 h-10 text-ink-soft mx-auto mb-4" />
              <p className="text-ink text-base font-medium">No active jobs detected.</p>
              <p className="text-sm text-ink-soft mt-1">Drop a file into the inbox to initiate sequence.</p>
            </motion.div>
          ) : (
            jobs.map((job) => (
              <motion.div
                key={job.file_path}
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.95 }}
                className="blueprint-panel border-beam-container relative bg-panel p-6 rounded-lg border border-line overflow-hidden"
              >
                <div className="border-beam" />
                <div className="flex items-start justify-between relative z-10">
                  <div className="flex items-center space-x-4">
                    <div className="p-3 bg-paper rounded border border-line">
                      <FileIcon className="w-5 h-5 text-ink-soft" />
                    </div>
                    <div>
                      <h3 className="text-base font-semibold text-ink truncate max-w-md">
                        {(job.file_path || '').split('/').pop() || 'Document'}
                      </h3>
                      <div className="flex items-center space-x-2 mt-1">
                        <StatusIcon status={job.status || 'processing'} step={job.step || 'read_and_parse'} />
                        <span className="text-sm font-mono text-ink-soft capitalize">
                          {job.status === 'processing' ? `Processing: ${(job.step || 'read_and_parse').replace('_', ' ')}` :
                           job.status === 'failed' ? `Failed at: ${(job.step || 'read_and_parse').replace('_', ' ')}` :
                           (job.status || 'processing')}
                        </span>
                      </div>
                    </div>
                  </div>

                  <div className="text-right">
                    <span className="text-xs font-mono text-ink-soft block mb-1">
                      {new Date(job.updated_at || job.timestamp || Date.now()).toLocaleTimeString()}
                    </span>
                    {job.details && job.details.error && (
                      <span className="text-xs text-mark-red font-medium max-w-xs truncate block">
                        {job.details.error}
                      </span>
                    )}
                  </div>
                </div>

                <StepIndicator currentStep={job.step} status={job.status} />
              </motion.div>
            ))
          )}
        </AnimatePresence>
      </div>
    </div>
  );
};
