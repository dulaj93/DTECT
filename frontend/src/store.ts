import { create } from "zustand";
import type { BenchStatus, Meta, RunSnapshot } from "./types";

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
  servicePin: string;          // kept in memory only; cleared on reload
  toasts: Toast[];
  setPin: (pin: string) => void;
  toast: (text: string, kind?: Toast["kind"]) => void;
  dismiss: (id: number) => void;
}

let toastId = 0;

export const useStore = create<AppState>((set) => ({
  connected: false,
  run: null,
  bench: null,
  meta: null,
  servicePin: "",
  toasts: [],
  setPin: (pin) => set({ servicePin: pin }),
  toast: (text, kind = "info") => {
    const id = ++toastId;
    set((s) => ({ toasts: [...s.toasts, { id, text, kind }] }));
    setTimeout(() => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })), kind === "error" ? 7000 : 3500);
  },
  dismiss: (id) => set((s) => ({ toasts: s.toasts.filter((t) => t.id !== id) })),
}));

/** One WebSocket for live run + bench data; reconnects forever. */
export function startLiveConnection() {
  const proto = location.protocol === "https:" ? "wss" : "ws";
  let retry = 500;
  const open = () => {
    const ws = new WebSocket(`${proto}://${location.host}/ws`);
    ws.onopen = () => {
      retry = 500;
      useStore.setState({ connected: true });
    };
    ws.onmessage = (ev) => {
      const msg = JSON.parse(ev.data);
      if (msg.type === "run") useStore.setState({ run: msg.data });
      else if (msg.type === "bench") useStore.setState({ bench: msg.data });
    };
    ws.onclose = () => {
      useStore.setState({ connected: false });
      setTimeout(open, retry);
      retry = Math.min(retry * 2, 5000);
    };
  };
  open();
}
