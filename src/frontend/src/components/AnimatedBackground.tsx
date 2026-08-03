"use client";

import NetworkCanvas from "@/components/NetworkCanvas";
import PipelineFlowBackground from "@/components/PipelineFlowBackground";
export default function AnimatedBackground() {
  return (
    <div className="fixed inset-0 -z-10 overflow-hidden pointer-events-none">
      {/* Background gradient */}
      <div
        className="
          absolute inset-0
          bg-[radial-gradient(circle_at_top_left,#eef8ff_0%,#ffffff_45%,#ffffff_100%)]
          dark:bg-[radial-gradient(circle_at_top_left,#0b1220_0%,#111827_45%,#0f172a_100%)]
        "
      />

      {/* Glow blobs */}
      <div className="glow-blob glow-blob-a" />
      <div className="glow-blob glow-blob-b" />
      <div className="glow-blob glow-blob-c" />

      {/* Network / pipeline - canvas động, node tự trôi + tự nối + packet chạy ngẫu nhiên */}
      <NetworkCanvas />
      <PipelineFlowBackground />
      <style>{`
        .glow-blob {
          position: absolute;
          width: 480px;
          height: 480px;
          border-radius: 9999px;
          filter: blur(120px);
          opacity: 0.25;
        }
        .glow-blob-a {
          top: -10%;
          left: 5%;
          background: #3b82f6;
          animation: drift-a 22s ease-in-out infinite;
        }
        .glow-blob-b {
          bottom: -15%;
          right: 5%;
          background: #10b981;
          animation: drift-b 26s ease-in-out infinite;
        }
        .glow-blob-c {
          top: 40%;
          left: 45%;
          width: 420px;
          height: 420px;
          background: #F59E0B;
          opacity: 0.12;
          animation: drift-c 30s ease-in-out infinite;
        }
        @keyframes drift-a {
          0%, 100% { transform: translate(0, 0); }
          50% { transform: translate(60px, 40px); }
        }
        @keyframes drift-b {
          0%, 100% { transform: translate(0, 0); }
          50% { transform: translate(-50px, -30px); }
        }
        @keyframes drift-c {
          0%, 100% { transform: translate(0, 0); }
          50% { transform: translate(-70px, 50px); }
        }
      `}</style>
    </div>
  );
}
