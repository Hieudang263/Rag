import { useEffect, useState, useRef } from 'react';

export type PipelineJob = {
  file_path: string;
  status: 'processing' | 'ok' | 'failed' | 'skipped';
  step: string;
  details?: Record<string, any>;
  updated_at: number;
};

export function usePipelineStream() {
  const [jobs, setJobs] = useState<Record<string, PipelineJob>>({});
  const [isConnected, setIsConnected] = useState(false);
  const wsRef = useRef<WebSocket | null>(null);

  useEffect(() => {
    // Connect to FastAPI websocket
    // In development, assume FastAPI runs on port 8000
    const wsUrl = process.env.NODE_ENV === 'development'
      ? 'ws://localhost:8000/ws/pipeline-status'
      : `ws://${window.location.host}/ws/pipeline-status`;

    const ws = new WebSocket(wsUrl);
    wsRef.current = ws;

    ws.onopen = () => {
      setIsConnected(true);
      console.log('Connected to pipeline stream');
    };

    ws.onmessage = (event) => {
      try {
        const data = JSON.parse(event.data);

        setJobs(prev => {
          const newJobs = { ...prev };
          const filePath = data.file_path;

          if (!newJobs[filePath]) {
            newJobs[filePath] = {
              file_path: filePath,
              status: data.status,
              step: data.step,
              details: data.details,
              updated_at: Date.now()
            };
          } else {
            newJobs[filePath] = {
              ...newJobs[filePath],
              status: data.status,
              step: data.step,
              details: data.details,
              updated_at: Date.now()
            };
          }
          return newJobs;
        });
      } catch (e) {
        console.error('Error parsing websocket message', e);
      }
    };

    ws.onclose = () => {
      setIsConnected(false);
      console.log('Disconnected from pipeline stream');
      // Simple reconnect logic could be added here
    };

    return () => {
      ws.close();
    };
  }, []);

  return {
    jobs: Object.values(jobs).sort((a, b) => b.updated_at - a.updated_at), // most recent first
    isConnected
  };
}
