import { useEffect, useState } from 'react';
import { getAccessToken } from '../../auth/config';

export type LiveStatus = 'connecting' | 'live' | 'offline';

export function queueEventsUrl(apiBase: string): string {
  const url = new URL(`${apiBase.replace(/\/$/, '')}/queue/events`);
  url.protocol = url.protocol === 'https:' ? 'wss:' : 'ws:';
  return url.toString();
}

/**
 * Subscribe to "queue changed" signals and call `onChange` for each.
 * The token is sent as the first message (never in the URL); the connection retries with backoff.
 */
export function useQueueEvents(onChange: () => void): LiveStatus {
  const [status, setStatus] = useState<LiveStatus>('connecting');
  useEffect(() => {
    let socket: WebSocket | undefined;
    let retry: ReturnType<typeof setTimeout> | undefined;
    let attempts = 0;
    let stopped = false;
    const base = import.meta.env.VITE_API_BASE_URL ?? 'http://127.0.0.1:8000/api/v1';

    const connect = () => {
      const token = getAccessToken();
      if (!token) {
        setStatus('offline');
        return;
      }
      setStatus('connecting');
      socket = new WebSocket(queueEventsUrl(base));
      socket.onopen = () => socket?.send(JSON.stringify({ type: 'auth', token }));
      socket.onmessage = (event) => {
        const message = JSON.parse(String(event.data)) as { type?: string };
        if (message.type === 'ready') {
          attempts = 0;
          setStatus('live');
        } else if (message.type === 'queue.changed') {
          onChange();
        }
      };
      socket.onclose = (event) => {
        setStatus('offline');
        if (stopped || event.code === 4403) return; // not allowed: do not retry
        attempts += 1;
        retry = setTimeout(connect, Math.min(30_000, 1000 * 2 ** attempts));
      };
    };

    connect();
    return () => {
      stopped = true;
      clearTimeout(retry);
      socket?.close();
    };
  }, [onChange]);
  return status;
}
