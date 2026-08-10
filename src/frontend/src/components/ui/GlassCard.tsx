"use client";

import { HTMLMotionProps, motion } from "framer-motion";
import { cn } from "@/lib/utils";
import React from "react";

interface GlassCardProps extends HTMLMotionProps<"div"> {
  className?: string;
  children: React.ReactNode;
}

export function GlassCard({ className, children, ...props }: GlassCardProps) {
  return (
    <motion.div
      whileHover={{ scale: 1.02 }}
      transition={{ type: "spring", stiffness: 300, damping: 30 }}
      className={cn(
        "relative rounded-2xl p-6 backdrop-blur-md shadow-2xl overflow-hidden",
        "bg-[var(--color-cyber-card)] border border-[var(--color-cyber-border)]",
        "border-beam-container hover:shadow-[0_0_20px_rgba(8,145,178,0.15)]",
        className
      )}
      {...props}
    >
      <div className="border-beam" />
      <div className="relative z-10">{children}</div>
    </motion.div>
  );
}
