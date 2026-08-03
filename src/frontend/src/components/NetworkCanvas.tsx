"use client";

import { useEffect, useRef } from "react";

const COLORS = ["#3B82F6", "#10B981", "#F59E0B", "#06B6D4"];
const PARTICLE_COUNT = 70;
const CONNECT_DIST = 160;
const PACKET_INTERVAL = 900;

interface P { x: number; y: number; vx: number; vy: number; r: number; color: string; isNode: boolean; pulse: number; }
interface Packet { x: number; y: number; fromX: number; fromY: number; toX: number; toY: number; progress: number; color: string; trail: { x: number; y: number }[]; }

export default function NetworkCanvas() {
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    let width = (canvas.width = window.innerWidth);
    let height = (canvas.height = window.innerHeight);

    const particles: P[] = Array.from({ length: PARTICLE_COUNT }, (_, i) => {
      const isNode = i % 8 === 0;
      return {
        x: Math.random() * width,
        y: Math.random() * height,
        vx: (Math.random() - 0.5) * 0.15,
        vy: (Math.random() - 0.5) * 0.15,
        r: isNode ? 3 + Math.random() * 2 : 1 + Math.random() * 1.5,
        color: COLORS[Math.floor(Math.random() * COLORS.length)],
        isNode,
        pulse: Math.random() * Math.PI * 2,
      };
    });

    let packets: Packet[] = [];
    let lastPacketTime = 0;

    const resize = () => { width = canvas.width = window.innerWidth; height = canvas.height = window.innerHeight; };
    window.addEventListener("resize", resize);

    let raf: number;
    let lastTime = performance.now();

    const spawnPacket = () => {
      const nodes = particles.filter((p) => p.isNode);
      if (nodes.length < 2) return;
      const from = nodes[Math.floor(Math.random() * nodes.length)];
      const to = nodes.filter((n) => n !== from)[Math.floor(Math.random() * (nodes.length - 1))];
      packets.push({ x: from.x, y: from.y, fromX: from.x, fromY: from.y, toX: to.x, toY: to.y, progress: 0, color: from.color, trail: [] });
    };

    const animate = (time: number) => {
      const dt = time - lastTime;
      lastTime = time;
      ctx.clearRect(0, 0, width, height);

      particles.forEach((p) => {
        p.x += p.vx * dt * 0.06;
        p.y += p.vy * dt * 0.06;
        if (p.x < 0) p.x = width; if (p.x > width) p.x = 0;
        if (p.y < 0) p.y = height; if (p.y > height) p.y = 0;
        p.pulse += 0.02;
      });

      for (let i = 0; i < particles.length; i++) {
        for (let j = i + 1; j < particles.length; j++) {
          const a = particles[i], b = particles[j];
          const dist = Math.hypot(a.x - b.x, a.y - b.y);
          if (dist < CONNECT_DIST) {
            ctx.strokeStyle = `rgba(59,130,246,${(1 - dist / CONNECT_DIST) * 0.15})`;
            ctx.lineWidth = 1;
            ctx.beginPath();
            ctx.moveTo(a.x, a.y);
            ctx.lineTo(b.x, b.y);
            ctx.stroke();
          }
        }
      }

      particles.forEach((p) => {
        const glow = p.isNode ? 0.5 + Math.sin(p.pulse) * 0.3 : 0.25;
        ctx.beginPath();
        ctx.fillStyle = p.color;
        ctx.globalAlpha = glow;
        ctx.arc(p.x, p.y, p.isNode ? p.r + Math.sin(p.pulse) : p.r, 0, Math.PI * 2);
        ctx.fill();
        ctx.globalAlpha = 1;
      });

      if (time - lastPacketTime > PACKET_INTERVAL) { spawnPacket(); lastPacketTime = time; }

      packets.forEach((pk) => {
        pk.progress += dt * 0.0004;
        pk.x = pk.fromX + (pk.toX - pk.fromX) * pk.progress;
        pk.y = pk.fromY + (pk.toY - pk.fromY) * pk.progress;
        pk.trail.push({ x: pk.x, y: pk.y });
        if (pk.trail.length > 12) pk.trail.shift();
      });
      packets = packets.filter((pk) => pk.progress < 1);

      packets.forEach((pk) => {
        pk.trail.forEach((t, idx) => {
          ctx.beginPath();
          ctx.fillStyle = pk.color;
          ctx.globalAlpha = (idx / pk.trail.length) * 0.5;
          ctx.arc(t.x, t.y, 2, 0, Math.PI * 2);
          ctx.fill();
          ctx.globalAlpha = 1;
        });
        ctx.beginPath();
        ctx.fillStyle = pk.color;
        ctx.shadowColor = pk.color;
        ctx.shadowBlur = 8;
        ctx.arc(pk.x, pk.y, 3, 0, Math.PI * 2);
        ctx.fill();
        ctx.shadowBlur = 0;
      });

      raf = requestAnimationFrame(animate);
    };

    raf = requestAnimationFrame(animate);
    return () => { cancelAnimationFrame(raf); window.removeEventListener("resize", resize); };
  }, []);

  return <canvas ref={canvasRef} className="absolute inset-0 w-full h-full pointer-events-none" />;
}