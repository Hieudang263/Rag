"use client";

import { motion, Variants } from "framer-motion";
import { GlassCard } from "./ui/GlassCard";
import { FileText, RefreshCw, CheckCircle, AlertTriangle, CopyX } from "lucide-react";

interface StatsProps {
  stats: {
    total: number;
    processing: number;
    success: number;
    failed: number;
    skipped: number;
  };
}

const containerVariants: Variants = {
  hidden: { opacity: 0 },
  show: {
    opacity: 1,
    transition: {
      staggerChildren: 0.05,
    },
  },
};

const itemVariants: Variants = {
  hidden: { opacity: 0, y: 20 },
  show: { opacity: 1, y: 0, transition: { type: "spring", stiffness: 300, damping: 30 } },
};

export function DashboardStats({ stats }: StatsProps) {
  const statItems = [
    { label: "Total Documents", value: stats.total, color: "text-slate-900", icon: <FileText className="w-5 h-5 text-slate-500" /> },
    { label: "Processing", value: stats.processing, color: "text-[#0891b2]", icon: <RefreshCw className="w-5 h-5 text-[#0891b2]" /> },
    { label: "Indexed Successfully", value: stats.success, color: "text-[#10b981]", icon: <CheckCircle className="w-5 h-5 text-[#10b981]" /> },
    { label: "Skipped (Duplicate)", value: stats.skipped, color: "text-amber-500", icon: <CopyX className="w-5 h-5 text-amber-500" /> },
    { label: "Failed", value: stats.failed, color: "text-[#ef4444]", icon: <AlertTriangle className="w-5 h-5 text-[#ef4444]" /> },
  ];

  return (
    <motion.div
      variants={containerVariants}
      initial="hidden"
      animate="show"
      className="grid grid-cols-1 md:grid-cols-3 lg:grid-cols-5 gap-6"
    >
      {statItems.map((item, index) => (
        <motion.div key={index} variants={itemVariants}>
          <GlassCard className="flex flex-col gap-3">
            <div className="flex items-center justify-between">
              <span className="text-sm uppercase tracking-wider text-slate-500 font-medium">
                {item.label}
              </span>
              {item.icon}
            </div>
            <span className={`text-4xl font-bold ${item.color}`}>
              {item.value}
            </span>
          </GlassCard>
        </motion.div>
      ))}
    </motion.div>
  );
}
