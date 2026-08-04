"use client";

import { Droplet, Square } from "lucide-react";
import { useEffect, useState } from "react";

export function GlassModeToggle() {
  const [isGlass, setIsGlass] = useState(false);
  const [mounted, setMounted] = useState(false);

  useEffect(() => {
    const saved = localStorage.getItem("glassMode");
    const shouldBeGlass = saved === "true";
    setIsGlass(shouldBeGlass);
    document.documentElement.classList.toggle("glass-mode", shouldBeGlass);
    setMounted(true);
  }, []);

  const toggle = () => {
    const next = !isGlass;
    setIsGlass(next);
    document.documentElement.classList.toggle("glass-mode", next);
    localStorage.setItem("glassMode", String(next));
  };

  if (!mounted) return <div className="w-9 h-9" />;

  return (
    <button
      onClick={toggle}
      className="flex items-center justify-center w-9 h-9 rounded border border-line bg-paper text-ink-soft hover:text-ink transition-colors"
      aria-label="Toggle transparent cards"
      title={isGlass ? "Tắt chế độ trong suốt" : "Bật chế độ trong suốt"}
    >
      {isGlass ? <Square className="w-4 h-4" /> : <Droplet className="w-4 h-4" />}
    </button>
  );
}