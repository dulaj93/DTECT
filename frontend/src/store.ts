import { create } from "zustand";
import type { BenchStatus, Meta, RunSnapshot, User } from "./types";

export interface Toast {
  id: number;
  text: string;
  kind: "info" | "error" | "success";
}

interface AppState {
  connected: boolean;          // WebSocket to the backend
  run: RunSnapshot | null;
  bench: BenchStatus | null;
  meta: Meta | null;
  user: User | null;
  toasts: Toast[];
  setUser: (user: User | null) => void;
  toast: (text: string, kind?: Toast["kind"]) => void;
  dismiss: (id: number) => void;
}

let toastId = 0;

export const useStore = create<AppState>((set) => ({
  connected: false,
  run: null,
  bench: null,
  meta: null,
  user: null,
  toasts: [],
  setUser: (user) => set({ user, run: null, bench: null, connected: false }),
  toast: (text, kind = "info") => {
    const id = ++toastId;
    set((s) => ({ toasts: [...s.toasts, { id, text, kind }] }));
    setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), kind === "error" ? 7000 : 3500);
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}));

/** Open live data only while signed in at the bench. */
export function startLiveConnection() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  let ws: WebSocket | undefined;
  let timeout: ReturnType<typeof setTimeout>;
  let closed = false;
  let retry = 500;
  const open = () => {
    if (closed) return;
    ws = new WebSocket(`${proto}://${location.host}/ws`);
    ws.onopen = () => {
      retry = 500;
      useStore.setState({ connected: true });
    };
    ws.onmessage = (ev) => {
      if (closed) return;
      const msg = JSON.parse(ev.data);
      if (msg.type === "run") useStore.setState({ run: msg.data });
      else if (msg.type === "bench") useStore.setState({ bench: msg.data });
    };
    ws.onclose = () => {
      if (closed) return;
      useStore.setState({ connected: false });
      fetch("/api/session").then((r) => r.json()).then((user) => {
        if (!closed && !user) useStore.getState().setUser(null);
      }).catch(() => {});
      timeout = setTimeout(open, retry);
      retry = Math.min(retry * 2, 5000);
    };
  };
  open();
  return () => {
    closed = true;
    clearTimeout(timeout);
    ws?.close();
  };
}
