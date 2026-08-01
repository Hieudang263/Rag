"use client";

import { HTMLMotionProps, motion } from "framer-motion";
import { cn } from "@/lib/utils";
import React from "react";

interface GlassCardProps extends HTMLMotionProps<"div"> {
  className?: string;
  children: React.ReactNode;
}

/**
 * Vellum panel: crisp white surface sitting on the blueprint paper background,
 * with drafting-style registration ticks in two corners (.blueprint-panel)
 * and a single amber sweep on hover (.border-beam-container). Replaces the
 * previous frosted-glass/blur treatment — flat and precise instead of glowy.
 */
export function GlassCard({ className, children, ...props }: GlassCardProps) {
  return (
    <motion.div
      whileHover={{ y: -2 }}
      transition={{ type: "spring", stiffness: 300, damping: 30 }}
      className={cn(
        "blueprint-panel border-beam-container relative rounded-lg p-6 overflow-hidden",
        "bg-panel border border-line",
        "shadow-[0_1px_2px_rgba(28,36,48,0.06)] hover:shadow-[0_6px_20px_rgba(28,36,48,0.08)]",
        "transition-shadow duration-300",
        className
      )}
      {...props}
    >
      <div className="border-beam" />
      <div className="relative z-10">{children}</div>
    </motion.div>
  );
}
