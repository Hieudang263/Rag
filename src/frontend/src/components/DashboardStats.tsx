"use client";

import { motion, Variants } from "framer-motion";
import { GlassCard } from "./ui/GlassCard";
import { FileText, RefreshCw, CheckCircle, AlertTriangle } from "lucide-react";

interface StatsProps {
  stats: {
    total: number;
    processing: number;
    success: number;
    failed: number;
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
    { label: "Total Documents", value: stats.total, color: "text-ink", icon: <FileText className="w-5 h-5 text-ink-soft" /> },
    { label: "Processing", value: stats.processing, color: "text-mark-amber", icon: <RefreshCw className="w-5 h-5 text-mark-amber" /> },
    { label: "Indexed Successfully", value: stats.success, color: "text-mark-green", icon: <CheckCircle className="w-5 h-5 text-mark-green" /> },
    { label: "Failed", value: stats.failed, color: "text-mark-red", icon: <AlertTriangle className="w-5 h-5 text-mark-red" /> },
  ];

  return (
    <motion.div
      variants={containerVariants}
      initial="hidden"
      animate="show"
      className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-4 gap-4"
    >
      {statItems.map((item, index) => (
        <motion.div key={index} variants={itemVariants}>
          <GlassCard className="flex flex-col gap-3">
            <div className="flex items-center justify-between">
              <span className="text-[11px] uppercase tracking-[0.12em] text-ink-soft font-mono font-medium">
                {item.label}
              </span>
              {item.icon}
            </div>
            <span className={`text-4xl font-mono font-semibold ${item.color}`}>
              {item.value}
            </span>
          </GlassCard>
        </motion.div>
      ))}
    </motion.div>
  );
}
