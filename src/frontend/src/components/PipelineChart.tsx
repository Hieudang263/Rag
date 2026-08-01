"use client";

import { motion } from "framer-motion";
import { GlassCard } from "./ui/GlassCard";
import {
  AreaChart,
  Area,
  XAxis,
  YAxis,
  CartesianGrid,
  Tooltip,
  ResponsiveContainer,
} from "recharts";
import { useMemo } from "react";

interface PipelineChartProps {
  events: { timestamp: number; status: string }[];
}

export function PipelineChart({ events }: PipelineChartProps) {
  // Aggregate data by minute for the chart
  const data = useMemo(() => {
    const timeMap: Record<string, number> = {};

    // Default empty data if no events
    if (events.length === 0) {
      const now = new Date();
      return Array.from({ length: 10 }).map((_, i) => {
        const t = new Date(now.getTime() - (9 - i) * 60000);
        return {
          time: t.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }),
          count: 0
        };
      });
    }

    // Sort by timestamp
    const sorted = [...events].sort((a, b) => a.timestamp - b.timestamp);

    sorted.forEach((ev) => {
      const date = new Date(ev.timestamp * 1000);
      const timeStr = date.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
      timeMap[timeStr] = (timeMap[timeStr] || 0) + 1;
    });

    return Object.entries(timeMap).map(([time, count]) => ({
      time,
      count,
    }));
  }, [events]);

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ type: "spring", stiffness: 300, damping: 30, delay: 0.2 }}
    >
      <GlassCard className="h-[400px] flex flex-col">
        <h3 className="text-sm font-mono font-semibold uppercase tracking-wider text-ink mb-4">
          Pipeline Activity — Files/Min
        </h3>
        <div className="flex-1 w-full h-full min-h-0">
          <ResponsiveContainer width="100%" height="100%">
            <AreaChart
              data={data}
              margin={{ top: 10, right: 20, left: 0, bottom: 0 }}
            >
              <defs>
                <linearGradient id="colorCount" x1="0" y1="0" x2="0" y2="1">
                  <stop offset="5%" stopColor="#e2932e" stopOpacity={0.35} />
                  <stop offset="95%" stopColor="#e2932e" stopOpacity={0} />
                </linearGradient>
              </defs>
              <CartesianGrid strokeDasharray="3 3" stroke="rgba(28,36,48,0.08)" vertical={false} />
              <XAxis
                dataKey="time"
                stroke="#5b6472"
                tick={{ fill: '#5b6472', fontSize: 11, fontFamily: 'IBM Plex Mono, monospace' }}
                tickLine={false}
                axisLine={false}
              />
              <YAxis
                stroke="#5b6472"
                tick={{ fill: '#5b6472', fontSize: 11, fontFamily: 'IBM Plex Mono, monospace' }}
                tickLine={false}
                axisLine={false}
                allowDecimals={false}
              />
              <Tooltip
                contentStyle={{
                  backgroundColor: '#ffffff',
                  borderColor: '#d7dde6',
                  borderRadius: '6px',
                  color: '#1c2430',
                  fontFamily: 'IBM Plex Mono, monospace',
                  fontSize: '12px',
                  boxShadow: '0 4px 16px rgba(28,36,48,0.1)',
                }}
                itemStyle={{ color: '#e2932e' }}
              />
              <Area
                type="monotone"
                dataKey="count"
                stroke="#e2932e"
                strokeWidth={2}
                fillOpacity={1}
                fill="url(#colorCount)"
                activeDot={{ r: 5, fill: '#e2932e', stroke: '#ffffff', strokeWidth: 2 }}
              />
            </AreaChart>
          </ResponsiveContainer>
        </div>
      </GlassCard>
    </motion.div>
  );
}
