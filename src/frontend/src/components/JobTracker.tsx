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

const StatusIcon = ({ status, step }: { status: string; step: string }) => {
  if (status === 'processing') return <CircleDashed className="w-5 h-5 text-cyan-500 animate-spin" />;
  if (status === 'ok') return <CheckCircle2 className="w-5 h-5 text-green-500" />;
  if (status === 'failed') return <XCircle className="w-5 h-5 text-red-500" />;
  if (status === 'skipped') return <AlertCircle className="w-5 h-5 text-yellow-500" />;
  return <CircleDashed className="w-5 h-5 text-gray-400" />;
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
            <div className={`relative flex items-center justify-center w-8 h-8 rounded-full border-2
              ${isCompleted ? 'border-cyan-500 bg-cyan-500/10 text-cyan-500' :
                isCurrent ? 'border-purple-500 bg-purple-500/10 text-purple-500' :
                'border-gray-200 text-gray-400 bg-white/50'}`}>

              {isCurrent && (
                <span className="absolute inline-flex h-full w-full rounded-full bg-purple-400 opacity-75 animate-ping" />
              )}
              <span className="text-xs font-semibold">{index + 1}</span>
            </div>
            {index < PipelineSteps.length - 1 && (
              <div className={`h-1 w-8 mx-1 rounded-full ${isCompleted ? 'bg-cyan-500' : 'bg-gray-200'}`} />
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
      <div className="flex items-center justify-between backdrop-blur-xl bg-white/60 p-6 rounded-2xl border border-gray-200 shadow-sm relative overflow-hidden">
        {/* Subtle background glow for the header */}
        <div className="absolute top-0 left-1/4 w-1/2 h-full bg-gradient-to-r from-transparent via-cyan-400/10 to-transparent pointer-events-none" />

        <div>
          <h2 className="text-3xl font-bold bg-clip-text text-transparent bg-gradient-to-r from-cyan-600 to-purple-600">
            Pipeline Live Monitor
          </h2>
          <p className="text-gray-500 mt-1">Mirror's Edge OS - Data Ingestion Protocol</p>
        </div>
        <div className="flex items-center space-x-4">
          <div className="flex items-center space-x-3 px-4 py-2 bg-white/50 rounded-full border border-gray-200 shadow-inner">
            <div className={`w-3 h-3 rounded-full ${isConnected ? 'bg-cyan-500 shadow-[0_0_10px_rgba(8,145,178,0.6)]' : 'bg-red-500'}`} />
            <span className="text-sm font-medium text-gray-700">{isConnected ? 'System Online' : 'Disconnected'}</span>
          </div>
        </div>
      </div>

      <div className="grid gap-6">
        <AnimatePresence>
          {jobs.length === 0 ? (
            <motion.div
              initial={{ opacity: 0 }}
              animate={{ opacity: 1 }}
              className="text-center p-12 backdrop-blur-md bg-white/40 rounded-2xl border border-gray-200 border-dashed"
            >
              <FileIcon className="w-12 h-12 text-gray-300 mx-auto mb-4" />
              <p className="text-gray-500 text-lg">No active jobs detected.</p>
              <p className="text-sm text-gray-400">Drop a file into the inbox to initiate sequence.</p>
            </motion.div>
          ) : (
            jobs.map((job) => (
              <motion.div
                key={job.file_path}
                initial={{ opacity: 0, y: 20 }}
                animate={{ opacity: 1, y: 0 }}
                exit={{ opacity: 0, scale: 0.95 }}
                whileHover={{ scale: 1.01 }}
                className="group relative backdrop-blur-xl bg-white/70 p-6 rounded-2xl border border-gray-100 shadow-sm transition-all overflow-hidden"
              >
                {/* Border Beam Effect */}
                <div className="absolute inset-0 border-2 border-transparent group-hover:border-cyan-400/30 rounded-2xl transition-colors duration-500 pointer-events-none" />
                <div className="absolute inset-x-0 top-0 h-px bg-gradient-to-r from-transparent via-cyan-400 to-transparent opacity-0 group-hover:opacity-100 transition-opacity duration-1000" />

                <div className="flex items-start justify-between relative z-10">
                  <div className="flex items-center space-x-4">
                    <div className="p-3 bg-white rounded-xl shadow-sm border border-gray-100">
                      <FileIcon className="w-6 h-6 text-cyan-600" />
                    </div>
                    <div>
                      <h3 className="text-lg font-semibold text-gray-800 truncate max-w-md">
                        {(job.file_path || '').split('/').pop() || 'Document'}
                      </h3>
                      <div className="flex items-center space-x-2 mt-1">
                        <StatusIcon status={job.status || 'processing'} step={job.step || 'read_and_parse'} />
                        <span className="text-sm font-medium text-gray-500 capitalize">
                          {job.status === 'processing' ? `Processing: ${(job.step || 'read_and_parse').replace('_', ' ')}` :
                           job.status === 'failed' ? `Failed at: ${(job.step || 'read_and_parse').replace('_', ' ')}` :
                           (job.status || 'processing')}
                        </span>
                      </div>
                    </div>
                  </div>

                  <div className="text-right">
                    <span className="text-xs text-gray-400 block mb-1">
                      {new Date(job.updated_at || job.timestamp || Date.now()).toLocaleTimeString()}
                    </span>
                    {job.details && job.details.error && (
                      <span className="text-xs text-red-500 font-medium max-w-xs truncate block">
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
