import { useEffect, useState } from "react";
import { API_BASE } from "../api/client";

// Shared server-synchronized clock. The browser clock may be wrong by hours or
// days, so contest logic never reads Date.now() directly. Elapsed time between
// syncs comes from performance.now(), which is monotonic and not affected by
// wall-clock changes or the client timezone.

const SYNC_INTERVAL_MS = 60_000;
const TICK_MS = 1000;
const RETRY_MS = 5_000;

type Listener = () => void;

let synced = false;
let anchorServerMs = 0;
let anchorPerfMs = 0;
let started = false;
let inFlight: Promise<void> | null = null;
const listeners = new Set<Listener>();

function monotonicNow() {
  return typeof performance !== "undefined" && typeof performance.now === "function" ? performance.now() : Date.now();
}

export function serverNow(): number {
  if (!synced) return Date.now();
  return anchorServerMs + (monotonicNow() - anchorPerfMs);
}

export function isServerClockSynced() {
  return synced;
}

function notify() {
  listeners.forEach((listener) => listener());
}

export function syncServerClock(): Promise<void> {
  if (inFlight) return inFlight;
  inFlight = (async () => {
    try {
      const perfBefore = monotonicNow();
      const response = await fetch(`${API_BASE}/api/time`, { cache: "no-store" });
      if (!response.ok) throw new Error(response.statusText);
      const body = (await response.json()) as { server_time_ms?: number };
      const perfAfter = monotonicNow();
      if (typeof body.server_time_ms !== "number" || !Number.isFinite(body.server_time_ms)) {
        throw new Error("Invalid server time");
      }
      // The server produced the timestamp somewhere during the round trip;
      // assume it was in the middle.
      anchorServerMs = body.server_time_ms + (perfAfter - perfBefore) / 2;
      anchorPerfMs = perfAfter;
      synced = true;
      notify();
    } catch {
      // Keep the last good offset; retry sooner than the normal interval.
      window.setTimeout(() => {
        void syncServerClock();
      }, RETRY_MS);
    } finally {
      inFlight = null;
    }
  })();
  return inFlight;
}

export function startServerClock() {
  if (started || typeof window === "undefined") return;
  started = true;
  void syncServerClock();
  window.setInterval(() => {
    void syncServerClock();
  }, SYNC_INTERVAL_MS);
  const resync = () => {
    if (document.visibilityState === "visible") void syncServerClock();
  };
  document.addEventListener("visibilitychange", resync);
  window.addEventListener("focus", resync);
  window.addEventListener("online", resync);
}

export function subscribeServerClock(listener: Listener) {
  listeners.add(listener);
  return () => {
    listeners.delete(listener);
  };
}

/** Current server time in epoch ms, re-rendered every second and on each sync. */
export function useServerNow(tickMs = TICK_MS): number {
  const [now, setNow] = useState(() => serverNow());
  useEffect(() => {
    startServerClock();
    const update = () => setNow(serverNow());
    update();
    const interval = window.setInterval(update, tickMs);
    const unsubscribe = subscribeServerClock(update);
    return () => {
      window.clearInterval(interval);
      unsubscribe();
    };
  }, [tickMs]);
  return now;
}

/** True once the first server time sample has arrived. */
export function useServerClockReady(): boolean {
  const [ready, setReady] = useState(() => synced);
  useEffect(() => {
    startServerClock();
    if (synced) setReady(true);
    return subscribeServerClock(() => setReady(synced));
  }, []);
  return ready;
}
