import { useEffect, useState } from "react";
import { Cpu, Gauge, OctagonX, PlugZap, WifiOff } from "lucide-react";
import { useStore } from "../store";
import { api, reportError } from "../api";
import { fmtV } from "./ui";
import type { MeterStatus } from "../types";

function Chip({ ok, warn, icon, label, value }: { ok: boolean; warn?: boolean; icon: React.ReactNode; label: string; value: string }) {
  const tone = ok ? (warn ? "bg-amber-500/15 text-amber-300" : "bg-pass-500/15 text-pass-500") : "bg-fail-500/20 text-fail-500";
  return (
    <div className={`flex items-center gap-2 h-10 px-3 rounded-xl ${tone}`}>
      {icon}
      <div className="leading-tight">
        <div className="text-[10px] uppercase tracking-wider opacity-80 font-semibold">{label}</div>
        <div className="text-sm font-bold text-white tabular-nums">{value}</div>
      </div>
    </div>
  );
}

export default function StatusBar() {
  const { connected, bench, run } = useStore();
  const [now, setNow] = useState(new Date());
  useEffect(() => {
    const t = setInterval(() => setNow(new Date()), 1000);
    return () => clearInterval(t);
  }, []);

  const stop = () => api.post("/api/run/estop").catch(reportError);
  const live = run?.state === "running" || bench?.route != null || bench?.supply.level != null;

  const meter = (m: MeterStatus | null | undefined, name: string) => {
    if (!m) return <Chip ok={false} icon={<Gauge size={18} />} label={name} value="—" />;
    const value = !m.connected ? "No meter" : m.overload ? "OL" : m.voltage_mode === false ? (m.mode ?? "?") : fmtV(m.value);
    return <Chip ok={m.connected} warn={m.voltage_mode === false} icon={<Gauge size={18} />} label={name} value={value} />;
  };

  return (
    <header className="no-print relative z-50 h-16 shrink-0 bg-slate-950 text-white flex items-center gap-3 px-4">
      <div className="flex items-center gap-3 w-[230px]">
        <div className="w-10 h-10 rounded-xl bg-brand-500 flex items-center justify-center font-black text-lg">D</div>
        <div className="leading-tight">
          <div className="font-bold">D-TECT</div>
          <div className="text-xs text-slate-400">{bench?.simulated ? "SIMULATOR" : "Transformer Evaluation & Check"}</div>
        </div>
      </div>

      {!connected ? (
        <Chip ok={false} icon={<WifiOff size={18} />} label="Backend" value="Reconnecting…" />
      ) : (
        <>
          <Chip ok={!!bench?.board.connected && !bench.shutdown_failed} icon={<Cpu size={18} />} label="Controller"
                value={bench?.board.connected ? bench.shutdown_failed ? "Check outputs" : bench.board.port ?? "OK" : "Not connected"} />
          {meter(bench?.v1, "V1 Input")}
          {meter(bench?.v2, "V2 Measure")}
          <Chip ok warn={bench?.supply.level != null} icon={<PlugZap size={18} />}
                label={bench?.supply.mode === "auto" ? "Supply" : "Supply (manual)"}
                value={bench?.supply.level == null ? (bench?.supply.mode === "auto" ? "Off" : "Operator")
                  : bench.supply.mode === "auto" ? `${bench.supply.level} V ON` : `set ${bench.supply.level} V`} />
        </>
      )}

      <div className="flex-1" />
      <div className="text-right leading-tight mr-2 tabular-nums">
        <div className="text-lg font-bold">{now.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</div>
        <div className="text-xs text-slate-400">{now.toLocaleDateString()}</div>
      </div>
      <button
        onClick={stop}
        className={`h-12 px-6 rounded-xl font-black text-lg tracking-wide flex items-center gap-2 bg-fail-600 hover:bg-fail-700 active:scale-95 transition ${live ? "ring-4 ring-fail-500/40 animate-pulse" : ""}`}
      >
        <OctagonX size={24} /> STOP
      </button>
    </header>
  );
}
