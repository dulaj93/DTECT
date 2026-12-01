import { useEffect, useRef, useState } from "react";
import { Activity, Gauge, LockOpen, PlugZap, Power, SquareTerminal, Terminal, ToggleRight, Zap } from "lucide-react";
import { api, reportError } from "../api";
import { useStore } from "../store";
import ServiceLock from "../components/ServiceLock";
import { fmtV } from "../components/ui";
import type { BenchStatus, MeterStatus } from "../types";

const TABS = ["Relays", "Input supply", "Meters", "Console"] as const;

export default function ServicePage() {
  return <ServiceLock title="Service"><Service /></ServiceLock>;
}

function Service() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Relays");
  const setPin = useStore((s) => s.setPin);
  const kioskExit = useStore((s) => s.meta?.kiosk_exit);
  const toast = useStore((s) => s.toast);
  const exitToTerminal = () => {
    if (!window.confirm("Leave the kiosk and show the Raspberry Pi login prompt?\n\nRestart the Pi (or type: dtect kiosk) to come back.")) return;
    api.post("/api/service/terminal").then(() => toast("Leaving the kiosk…")).catch(reportError);
  };
  return (
    <div className="p-5 max-w-6xl mx-auto">
      <div className="flex items-center gap-3 mb-5">
        <h1 className="text-2xl font-bold">Service</h1>
        <div className="flex gap-1 ml-6">
          {TABS.map((t) => <button key={t} className={`tab ${tab === t ? "tab-active" : ""}`} onClick={() => setTab(t)}>{t}</button>)}
        </div>
        <div className="flex-1" />
        {kioskExit && <button className="btn btn-sm" onClick={exitToTerminal}><SquareTerminal size={16} /> Exit to terminal</button>}
        <button className="btn btn-sm" onClick={() => setPin("")}><LockOpen size={16} /> Lock</button>
      </div>
      {tab === "Relays" && <Relays />}
      {tab === "Input supply" && <Supply />}
      {tab === "Meters" && <Meters />}
      {tab === "Console" && <Console />}
    </div>
  );
}

/* ── relays ─────────────────────────────────────────────────────────────── */

function Relays() {
  const bench = useStore((s) => s.bench);
  const [a1, setA1] = useState<number | null>(null);
  const [a2, setA2] = useState<number | null>(null);
  const [b, setB] = useState<number | null>(null);
  const [phase, setPhase] = useState<string>("");
  const on = new Set(bench?.route?.relays ?? []);

  const apply = (body: object) => api.post<BenchStatus>("/api/bench/route", body).catch(reportError);
  const open = () => api.post("/api/bench/open").catch(reportError);
  const readPhase = () => api.get<{ phase: boolean | null; percent: number | null; readings: number[]; threshold: number }>("/api/bench/phase")
    .then((r) => setPhase(r.phase == null ? "no answer"
      : `${r.phase ? "IN phase" : "OUT of phase"} — ${r.percent}% HIGH (need ≥ ${r.threshold}%; readings ${r.readings.join(", ")})`))
    .catch(reportError);

  const Group = ({ title, from, to, pick, setPick, gate = false }: { title: string; from: number; to: number; pick?: number | null; setPick?: (n: number) => void; gate?: boolean }) => (
    <div className="card p-4">
      <div className="label mb-2">{title}</div>
      <div className="grid grid-cols-8 gap-2">
        {Array.from({ length: to - from + 1 }, (_, k) => from + k).map((n) => (
          <button key={n} disabled={gate} onClick={() => setPick?.(n)}
                  className={`h-12 rounded-xl font-bold text-lg border-2 transition ${on.has(n) ? "bg-pass-500 border-pass-600 text-white shadow-[0_0_12px_rgba(16,185,129,.6)]"
                    : pick === n ? "border-brand-500 bg-brand-50 text-brand-700" : "border-slate-200 bg-white text-slate-600"} ${gate ? "cursor-default" : ""}`}>
            {n}
          </button>
        ))}
      </div>
    </div>
  );

  return (
    <div className="space-y-4">
      <p className="text-slate-500">Pick one start and one end/tap relay, then <b>Close route</b>. The controller adds the gate relays itself and never closes more than one route.</p>
      <div className="grid grid-cols-2 gap-4">
        <Group title="A1 · Start (+ bus)" from={1} to={16} pick={a1} setPick={setA1} />
        <Group title="A2 · End / tap (− bus)" from={17} to={32} pick={a2} setPick={setA2} />
        <Group title="Gates (automatic)" from={33} to={36} gate />
        <Group title="B · Primary taps" from={37} to={40} pick={b} setPick={setB} />
      </div>
      <div className="card p-4 flex flex-wrap items-center gap-3">
        <button className="btn btn-primary btn-lg" disabled={a1 == null || a2 == null} onClick={() => apply({ kind: "A", a1, a2 })}>
          <ToggleRight /> Close route A {a1 ?? "?"} + {a2 ?? "?"}
        </button>
        <button className="btn btn-primary btn-lg" disabled={b == null} onClick={() => apply({ kind: "B", b })}>
          <ToggleRight /> Close route B {b ?? "?"}
        </button>
        <button className="btn btn-danger btn-lg" onClick={open}><Power /> Open all</button>
        <div className="flex-1" />
        <button className="btn btn-lg" onClick={readPhase}><Activity /> Read phase</button>
        {phase && <span className="font-bold">{phase}</span>}
      </div>
    </div>
  );
}

/* ── supply ─────────────────────────────────────────────────────────────── */

function Supply() {
  const bench = useStore((s) => s.bench);
  const levels = useStore((s) => s.meta?.supply_levels) ?? [115, 230, 300, 400, 500, 600];
  const set = (level: number | null) => api.post("/api/bench/supply", { level }).catch(reportError);
  const manual = bench?.supply.mode !== "auto";
  return (
    <div className="space-y-4">
      <div className={`card p-4 ${manual ? "bg-amber-50 border-amber-200" : ""}`}>
        <p className="font-semibold flex items-center gap-2"><PlugZap /> Supply mode: {manual ? "MANUAL" : "AUTOMATIC (8-channel module)"}</p>
        <p className="text-sm text-slate-600 mt-1">
          {manual ? "The operator sets the input tap by hand; buttons here only record the level (and drive the simulator). Switch to automatic in Settings once the relay module commands are configured in the firmware."
            : "Buttons switch the input relay module. Only one level can be on at a time."}
        </p>
      </div>
      <div className="grid grid-cols-3 gap-3">
        {levels.map((l) => (
          <button key={l} onClick={() => set(l)} className={`btn btn-xl ${bench?.supply.level === l ? "btn-pass" : ""}`}><Zap /> {l} V</button>
        ))}
      </div>
      <button className="btn btn-danger btn-xl w-full" onClick={() => set(null)}><Power /> Supply OFF</button>
      <div className="card p-4"><div className="label">V1 now</div><div className="text-4xl font-black tabular-nums">{fmtV(bench?.v1?.value)}</div></div>
    </div>
  );
}

/* ── meters ─────────────────────────────────────────────────────────────── */

function Meters() {
  const bench = useStore((s) => s.bench);
  return (
    <div className="grid grid-cols-2 gap-4">
      <MeterCard title="V1 · Input (energizing)" m={bench?.v1} />
      <MeterCard title="V2 · Measurement" m={bench?.v2} />
      <p className="col-span-2 text-sm text-slate-500">
        To check which meter is which: put a voltage on one meter only and see which card changes. Assign serials in Settings.
      </p>
    </div>
  );
}

function MeterCard({ title, m }: { title: string; m?: MeterStatus | null }) {
  return (
    <div className="card p-6">
      <div className="flex items-center gap-2 label"><Gauge size={16} /> {title}</div>
      <div className={`text-6xl font-black tabular-nums my-3 ${m?.connected ? "" : "text-slate-300"}`}>
        {m?.connected ? (m.overload ? "OL" : fmtV(m.value)) : "—"}
      </div>
      <dl className="grid grid-cols-2 gap-1 text-sm">
        <dt className="text-slate-500">Serial</dt><dd className="font-mono">{m?.serial || "—"}</dd>
        <dt className="text-slate-500">Mode</dt><dd className={m?.voltage_mode === false ? "text-fail-600 font-bold" : ""}>{m?.mode ?? "—"}{m?.voltage_mode === false && " (set to AC V!)"}</dd>
        <dt className="text-slate-500">Status</dt><dd>{m?.connected ? "Reading" : m?.error ?? "Not connected"}</dd>
      </dl>
    </div>
  );
}

/* ── console ────────────────────────────────────────────────────────────── */

interface Line { seq: number; t: number; dir: string; text: string }

function Console() {
  const [lines, setLines] = useState<Line[]>([]);
  const seq = useRef(0);
  const box = useRef<HTMLDivElement>(null);
  useEffect(() => {
    let alive = true;
    const poll = async () => {
      try {
        const add = await api.get<Line[]>(`/api/bench/console?since=${seq.current}`);
        if (alive && add.length) {
          seq.current = add[add.length - 1].seq;
          setLines((l) => [...l, ...add].slice(-500));
          setTimeout(() => box.current?.scrollTo({ top: box.current.scrollHeight }), 0);
        }
      } catch { /* backend restarting */ }
    };
    poll();
    const t = setInterval(poll, 1000);
    return () => { alive = false; clearInterval(t); };
  }, []);
  return (
    <div className="card bg-slate-950 text-slate-200 font-mono text-sm p-3 h-[60vh] overflow-auto" ref={box}>
      <div className="flex items-center gap-2 text-slate-400 mb-2"><Terminal size={16} /> Controller traffic (heartbeat PINGs hidden)</div>
      {lines.map((l) => (
        <div key={l.seq} className={l.dir === "tx" ? "text-sky-300" : l.dir === "rx" ? (l.text.startsWith("ERR") ? "text-red-400" : "text-emerald-300") : "text-slate-500"}>
          <span className="text-slate-600">{new Date(l.t * 1000).toLocaleTimeString()} </span>
          {l.dir === "tx" ? "→ " : l.dir === "rx" ? "← " : "· "}{l.text}
        </div>
      ))}
    </div>
  );
}
