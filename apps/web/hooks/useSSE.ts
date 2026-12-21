"use client";

import { useCallback, useEffect, useRef, useState } from "react";

export type SSEEvent = {
  id: string;
  event: string;
  data: Record<string, unknown>;
  timestamp?: string;
};

type UseSSEOptions = {
  url: string;
  enabled?: boolean;
  reconnectDelayMs?: number;
  maxReconnectDelayMs?: number;
};

/**
 * SSE (Server-Sent Events) hook with Last-Event-ID auto-reconnect.
 * Consumes /v1/events from the unified event bus.
 */
export function useSSE({ url, enabled = true, reconnectDelayMs = 1000, maxReconnectDelayMs = 10000 }: UseSSEOptions) {
  const [isConnected, setIsConnected] = useState(false);
  const [lastEvent, setLastEvent] = useState<SSEEvent | null>(null);
  const [eventHistory, setEventHistory] = useState<SSEEvent[]>([]);
  const esRef = useRef<EventSource | null>(null);
  const lastEventIdRef = useRef<string>("0");
  const reconnectDelayRef = useRef(reconnectDelayMs);
  const reconnectTimerRef = useRef<ReturnType<typeof setTimeout> | null>(null);

  const clearReconnectTimer = useCallback(() => {
    if (reconnectTimerRef.current) {
      clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
  }, []);

  const connect = useCallback(() => {
    clearReconnectTimer();
    try {
      esRef.current?.close();
    } catch {
      // ignore
    }

    // Build URL with Last-Event-ID for replay
    const sseUrl = new URL(url, window.location.origin);
    // EventSource doesn't support custom headers, so pass Last-Event-ID as query param
    if (lastEventIdRef.current && lastEventIdRef.current !== "0") {
      sseUrl.searchParams.set("last_event_id", lastEventIdRef.current);
    }

    const es = new EventSource(sseUrl.toString(), { withCredentials: false });
    esRef.current = es;

    es.onopen = () => {
      setIsConnected(true);
      reconnectDelayRef.current = reconnectDelayMs;
    };

    es.onerror = () => {
      setIsConnected(false);
      es.close();
      clearReconnectTimer();
      reconnectTimerRef.current = setTimeout(() => {
        reconnectDelayRef.current = Math.min(reconnectDelayRef.current * 1.5, maxReconnectDelayMs);
        connect();
      }, reconnectDelayRef.current);
    };

    es.onmessage = (msg) => {
      try {
        const data = JSON.parse(msg.data) as SSEEvent;
        if (data.id) {
          lastEventIdRef.current = data.id;
        }
        setLastEvent(data);
        setEventHistory((prev) => [data, ...prev].slice(0, 100));
      } catch {
        // ignore invalid JSON
      }
    };

    // Listen for specific named events
    const eventTypes = [
      "ingest.started", "ingest.progress", "ingest.completed",
      "draft.created", "validation.failed", "validation.passed",
      "review.approved", "review.rejected",
      "rulepack.activated", "rulepack.rolled_back",
      "regulation_change", "hitl_escalation", "compliance_update",
      "llm.fallback_used",
    ];
    for (const type of eventTypes) {
      es.addEventListener(type, (e: MessageEvent) => {
        try {
          const data = JSON.parse(e.data) as SSEEvent;
          if (data.id) {
            lastEventIdRef.current = data.id;
          }
          setLastEvent(data);
          setEventHistory((prev) => [data, ...prev].slice(0, 100));
        } catch {
          // ignore
        }
      });
    }
  }, [url, clearReconnectTimer, reconnectDelayMs, maxReconnectDelayMs]);

  useEffect(() => {
    if (!enabled) return;
    connect();
    return () => {
      clearReconnectTimer();
      esRef.current?.close();
    };
  }, [enabled, connect, clearReconnectTimer]);

  return {
    lastEvent,
    isConnected,
    eventHistory,
    lastEventId: lastEventIdRef.current,
  };
}
