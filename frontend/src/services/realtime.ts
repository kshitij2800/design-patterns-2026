// Phase 12: the dashboard WebSocket (WS /api/ws). It carries bus events from the backend:
// reading.created, alert.created, actuator.state_changed. Browsers only; devices never connect here.
//
// One shared socket for the whole page. It opens when the first component subscribes and
// closes when the last one leaves. If it drops, it reconnects with a small backoff.
// While it is "connected", screens stop their polls; while "connecting"/"down", they poll again.

import { useEffect, useState } from "react";
import { API_BASE } from "./api";

export type RealtimeEvent = { type: string; payload: unknown };
export type ConnectionStatus = "connected" | "connecting" | "down";

export interface ReadingCreatedPayload {
  device_id: string;
  location_id: string | null;
  zone_id: string | null;
  value: number;
  unit: string;
  source: string;
  recorded_at: string;
}

export interface AlertCreatedPayload {
  id: string;
  device_id: string | null;
  location_id: string | null;
  zone_id: string | null;
  severity: "info" | "warning" | "critical";
  message: string;
  event_type: string;
  created_at: string;
}

// http://host:8000 -> ws://host:8000/api/ws ; https -> wss
const WS_URL = `${API_BASE.replace(/^http/, "ws").replace(/\/$/, "")}/api/ws`;

const MAX_BACKOFF_MS = 10_000;

const eventListeners = new Set<(e: RealtimeEvent) => void>();
const statusListeners = new Set<(s: ConnectionStatus) => void>();

let socket: WebSocket | null = null;
let status: ConnectionStatus = "down";
let backoffMs = 1000;
let retryTimer: number | undefined;

function setStatus(next: ConnectionStatus) {
  if (next === status) return;
  status = next;
  statusListeners.forEach((l) => l(status));
}

function wanted() {
  return eventListeners.size > 0 || statusListeners.size > 0;
}

function connect() {
  if (socket || !wanted()) return;
  setStatus("connecting");
  const ws = new WebSocket(WS_URL);
  socket = ws;

  ws.onopen = () => {
    backoffMs = 1000;
    setStatus("connected");
  };

  ws.onmessage = (msg) => {
    try {
      const event = JSON.parse(msg.data) as RealtimeEvent;
      if (typeof event?.type === "string") eventListeners.forEach((l) => l(event));
    } catch {
      // not JSON: ignore
    }
  };

  ws.onclose = () => {
    socket = null;
    setStatus("down");
    if (!wanted()) return;
    retryTimer = window.setTimeout(connect, backoffMs);
    backoffMs = Math.min(backoffMs * 2, MAX_BACKOFF_MS);
  };
  // onerror is always followed by onclose, which handles the retry.
}

function maybeDisconnect() {
  if (wanted()) return;
  window.clearTimeout(retryTimer);
  socket?.close();
  socket = null;
  setStatus("down");
}

/** Receive every dashboard event. Returns an unsubscribe function. */
export function subscribeRealtime(onEvent: (e: RealtimeEvent) => void): () => void {
  eventListeners.add(onEvent);
  connect();
  return () => {
    eventListeners.delete(onEvent);
    maybeDisconnect();
  };
}

/** Get the socket status now and on every change. Returns an unsubscribe function. */
export function subscribeConnectionStatus(onStatus: (s: ConnectionStatus) => void): () => void {
  statusListeners.add(onStatus);
  onStatus(status);
  connect();
  return () => {
    statusListeners.delete(onStatus);
    maybeDisconnect();
  };
}

/** React helper: the current socket status, re-rendering on change. */
export function useConnectionStatus(): ConnectionStatus {
  const [current, setCurrent] = useState<ConnectionStatus>(status);
  useEffect(() => subscribeConnectionStatus(setCurrent), []);
  return current;
}
