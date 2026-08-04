"use client";

import {
  FileText,
  FolderInput,
  Scissors,
  Cpu,
  Database,
  Search,
  MessageSquareText,
  LucideIcon,
} from "lucide-react";

interface Stage {
  label: string;
  icon: LucideIcon;
  x: number;
  y: number;
}

const STAGES: Stage[] = [
  { label: "Sources", icon: FileText, x: 6, y: 42 },
  { label: "Ingest", icon: FolderInput, x: 20, y: 58 },
  { label: "Chunk", icon: Scissors, x: 34, y: 38 },
  { label: "Embed", icon: Cpu, x: 50, y: 55 },
  { label: "Index", icon: Database, x: 66, y: 38 },
  { label: "Retrieve", icon: Search, x: 80, y: 58 },
  { label: "Answer", icon: MessageSquareText, x: 94, y: 42 },
];

function tubePath(a: Stage, b: Stage) {
  const midX = (a.x + b.x) / 2;
  return `M ${a.x} ${a.y} C ${midX} ${a.y}, ${midX} ${b.y}, ${b.x} ${b.y}`;
}

export default function PipelineFlowBackground() {
  return (
    <div className="absolute inset-0">
      <svg
        className="absolute inset-0 w-full h-full"
        viewBox="0 0 100 100"
        preserveAspectRatio="none"
      >
        <defs>
          <linearGradient id="tubeGrad" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="#3B82F6" />
            <stop offset="100%" stopColor="#06B6D4" />
          </linearGradient>
          <filter id="packetGlow" x="-300%" y="-300%" width="700%" height="700%">
            <feGaussianBlur stdDeviation="1.2" result="b" />
            <feMerge>
              <feMergeNode in="b" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {STAGES.slice(0, -1).map((a, i) => {
          const b = STAGES[i + 1];
          const d = tubePath(a, b);
          return (
            <g key={i}>
              {/* Outer tube shell */}
              <path
                d={d}
                fill="none"
                stroke="rgba(148,163,184,0.15)"
                strokeWidth="1.6"
                vectorEffect="non-scaling-stroke"
              />
              {/* Inner glow line */}
              <path
                d={d}
                fill="none"
                stroke="url(#tubeGrad)"
                strokeWidth="0.4"
                opacity="0.5"
                vectorEffect="non-scaling-stroke"
              />

              {/* Flowing packets */}
              {[0, 1, 2].map((p) => (
                <circle key={p} r="0.6" fill="#06B6D4" filter="url(#packetGlow)">
                  <animateMotion
                    dur={`${4 + i * 0.4}s`}
                    begin={`${p * 1.4}s`}
                    repeatCount="indefinite"
                    path={d}
                  />
                </circle>
              ))}
            </g>
          );
        })}
      </svg>

      {/* Stage icon boxes */}
      {STAGES.map((s, i) => {
        const Icon = s.icon;
        return (
          <div
            key={i}
            className="absolute flex flex-col items-center gap-1.5 -translate-x-1/2 -translate-y-1/2"
            style={{ left: `${s.x}%`, top: `${s.y}%` }}
          >
            <div className="w-11 h-11 rounded-lg border border-white/10 bg-slate-900/60 backdrop-blur-sm flex items-center justify-center shadow-[0_0_20px_rgba(59,130,246,0.15)]">
              <Icon className="w-5 h-5 text-cyan-300/80" strokeWidth={1.5} />
            </div>
            <span className="text-[9px] uppercase tracking-wider font-mono text-slate-400/70">
              {s.label}
            </span>
          </div>
        );
      })}
    </div>
  );
}
