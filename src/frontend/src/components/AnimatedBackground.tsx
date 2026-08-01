"use client";

export default function AnimatedBackground() {
  return (
    <div className="fixed inset-0 -z-10 overflow-hidden pointer-events-none">

      {/* Background Gradient */}
      <div
        className="
          absolute inset-0
          bg-[radial-gradient(circle_at_top_left,#eef8ff_0%,#ffffff_45%,#ffffff_100%)]
          dark:bg-[radial-gradient(circle_at_top_left,#0b1220_0%,#111827_45%,#0f172a_100%)]
        "
      />

      {/* Grid */}
      <div className="absolute inset-0 bg-grid opacity-40 dark:opacity-15" />

      {/* Glow */}
      <div className="glow glow1" />
      <div className="glow glow2" />

      {/* SVG Pipeline */}
      <svg
        className="absolute inset-0 w-full h-full"
        viewBox="0 0 1920 1080"
        preserveAspectRatio="none"
      >
        <defs>
          <linearGradient id="pipeline" x1="0%" y1="0%" x2="100%" y2="0%">
            <stop offset="0%" stopColor="#3B82F6" />
            <stop offset="100%" stopColor="#10B981" />
          </linearGradient>

          <filter id="softGlow">
            <feGaussianBlur stdDeviation="2" result="coloredBlur" />
            <feMerge>
              <feMergeNode in="coloredBlur" />
              <feMergeNode in="SourceGraphic" />
            </feMerge>
          </filter>
        </defs>

        {/* Left Nodes */}
        <circle cx="170" cy="180" r="5" fill="#3B82F6" opacity=".4" />
        <circle cx="170" cy="350" r="5" fill="#3B82F6" opacity=".4" />
        <circle cx="170" cy="520" r="5" fill="#3B82F6" opacity=".4" />
        <circle cx="170" cy="690" r="5" fill="#3B82F6" opacity=".4" />
        <circle cx="170" cy="860" r="5" fill="#3B82F6" opacity=".4" />

        {/* Main Nodes */}
        <circle cx="720" cy="520" r="7" fill="#10B981" opacity=".6" />
        <circle cx="1050" cy="520" r="7" fill="#10B981" opacity=".6" />
        <circle cx="1400" cy="520" r="7" fill="#10B981" opacity=".6" />
        <circle cx="1720" cy="520" r="7" fill="#3B82F6" opacity=".6" />

        {/* Lines */}
        <g
          stroke="url(#pipeline)"
          strokeWidth="2"
          fill="none"
          opacity=".08"
        >
          <path d="M170 180 L420 180 L720 520" />
          <path d="M170 350 L420 350 L720 520" />
          <path d="M170 520 L720 520" />
          <path d="M170 690 L420 690 L720 520" />
          <path d="M170 860 L420 860 L720 520" />

          <path d="M720 520 L1050 520" />
          <path d="M1050 520 L1400 520" />
          <path d="M1400 520 L1720 520" />
        </g>

        {/* Moving Packet 1 */}
        <circle r="4" fill="#06B6D4" filter="url(#softGlow)">
          <animateMotion
            dur="12s"
            repeatCount="indefinite"
            path="M170 180 L420 180 L720 520 L1050 520 L1400 520 L1720 520"
          />
        </circle>

        {/* Moving Packet 2 */}
        <circle r="4" fill="#10B981" filter="url(#softGlow)">
          <animateMotion
            dur="14s"
            begin="3s"
            repeatCount="indefinite"
            path="M170 690 L420 690 L720 520 L1050 520 L1400 520 L1720 520"
          />
        </circle>

        {/* Moving Packet 3 */}
        <circle r="4" fill="#3B82F6" filter="url(#softGlow)">
          <animateMotion
            dur="10s"
            begin="6s"
            repeatCount="indefinite"
            path="M170 350 L420 350 L720 520 L1050 520 L1400 520 L1720 520"
          />
        </circle>
      </svg>

    </div>
  );
}