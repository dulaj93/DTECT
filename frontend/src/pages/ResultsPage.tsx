import { useEffect, useState } from "react";
import { CheckCircle2, ClipboardList, Download, Printer, Search, XCircle } from "lucide-react";
import { api, reportError } from "../api";
import { Empty, fmtV, Modal } from "../components/ui";
import type { ResultSummary, RunStep } from "../types";

interface FullResult extends ResultSummary {
  transformer_name: string;
  station: string;
  message: string;
  notes: string[];
  supply_level: number;
  finished_at: string;
  simulated: boolean;
  steps: (RunStep & { phase: string })[];
}

export default function ResultsPage() {
  const [days, setDays] = useState<string[]>([]);
  const [day, setDay] = useState<string>("");
  const [query, setQuery] = useState("");
  const [rows, setRows] = useState<ResultSummary[] | null>(null);
  const [open, setOpen] = useState<FullResult | null>(null);

  useEffect(() => {
    api.get<string[]>("/api/results/days").then((d) => { setDays(d); setDay(d[0] ?? ""); if (!d.length) setRows([]); }).catch(reportError);
  }, []);
  useEffect(() => {
    if (!day) return;
    const t = setTimeout(() => {
      api.get<ResultSummary[]>(`/api/results?day=${day}&q=${encodeURIComponent(query)}`).then(setRows).catch(reportError);
    }, 200);
    return () => clearTimeout(t);
  }, [day, query]);

  const show = (id: string) => api.get<FullResult>(`/api/results/${id}`).then(setOpen).catch(reportError);
  const pass = rows?.filter((r) => r.verdict === "PASS").length ?? 0;

  return (
    <div className="p-5 max-w-6xl mx-auto">
      <div className="flex items-center gap-3 mb-4">
        <h1 className="text-2xl font-bold flex-1">Results</h1>
        <div className="relative w-72">
          <Search size={18} className="absolute left-3 top-3.5 text-slate-400" />
          <input className="input pl-10" placeholder="Serial, transformer, operator" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        {day && <a className="btn" href={`/api/results/${day}/summary.csv`}><Download size={18} /> Day summary (CSV)</a>}
      </div>

      <div className="flex gap-2 mb-4 overflow-x-auto pb-1">
        {days.map((d) => (
          <button key={d} className={`tab whitespace-nowrap ${d === day ? "tab-active" : "bg-white"}`} onClick={() => setDay(d)}>
            {new Date(d + "T00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}
          </button>
        ))}
      </div>

      {rows && !rows.length ? (
        <Empty icon={<ClipboardList size={56} />} title="No results yet">Finished tests appear here, one row per unit.</Empty>
      ) : (
        <>
          {rows && (
            <div className="flex gap-3 mb-3">
              <span className="chip bg-slate-200 text-slate-700 h-8">{rows.length} units</span>
              <span className="chip bg-pass-100 text-pass-700 h-8">{pass} pass</span>
              <span className="chip bg-fail-100 text-fail-700 h-8">{rows.length - pass} fail</span>
            </div>
          )}
          <div className="card overflow-hidden">
            <table className="grid-table">
              <thead><tr><th>Time</th><th>Serial</th><th>Transformer</th><th>Operator</th><th>Steps</th><th>Result</th></tr></thead>
              <tbody>
                {rows?.map((r) => (
                  <tr key={r.result_id} className="hover:bg-slate-50 cursor-pointer" onClick={() => show(r.result_id)}>
                    <td className="tabular-nums">{r.started_at?.slice(11, 16)}</td>
                    <td className="font-mono font-bold">{r.serial}</td>
                    <td>{r.transformer}</td>
                    <td>{r.operator}</td>
                    <td className="tabular-nums">{r.passed_steps}/{r.total_steps}</td>
                    <td><Verdict v={r.verdict} /></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}

      {open && <ResultDetail r={open} onClose={() => setOpen(null)} />}
    </div>
  );
}

function Verdict({ v }: { v: string }) {
  return v === "PASS"
    ? <span className="chip bg-pass-100 text-pass-700"><CheckCircle2 size={14} /> PASS</span>
    : <span className="chip bg-fail-100 text-fail-700"><XCircle size={14} /> {v}</span>;
}

function ResultDetail({ r, onClose }: { r: FullResult; onClose: () => void }) {
  return (
    <Modal wide onClose={onClose} title={<span className="flex items-center gap-3">{r.serial} <Verdict v={r.verdict} /></span>}>
      <div className="grid grid-cols-4 gap-3 text-sm mb-4">
        <Info k="Transformer" v={r.transformer_name} />
        <Info k="Operator" v={r.operator || "—"} />
        <Info k="Tested" v={`${r.started_at?.replace("T", " ")}`} />
        <Info k="Input" v={`${r.applied_voltage ?? "—"} V (set ${r.supply_level} V)`} />
      </div>
      {r.simulated && <p className="text-amber-700 text-sm mb-2 font-semibold">Simulator run — not a real measurement.</p>}
      {r.notes?.map((n, i) => <p key={i} className="text-amber-700 text-sm">⚠ {n}</p>)}
      <table className="grid-table mb-4">
        <thead><tr><th>#</th><th>Measurement</th><th className="text-right">Expected</th><th className="text-right">Measured</th><th className="text-right">Dev.</th><th>Phase</th><th>Result</th></tr></thead>
        <tbody>
          {r.steps.map((s, i) => (
            <tr key={i} className={s.passed ? "" : "bg-fail-50"}>
              <td>{i + 1}</td>
              <td>
                <div className="font-semibold">{s.label}</div>
                {s.error && <div className="text-xs text-fail-600">{s.error}</div>}
              </td>
              <td className="text-right tabular-nums">{fmtV(s.expected ?? null)}</td>
              <td className="text-right tabular-nums font-bold">{fmtV(s.measured ?? null)}</td>
              <td className="text-right tabular-nums">{s.deviation_percent != null ? `${s.deviation_percent.toFixed(1)}%` : "—"}</td>
              <td>
                {s.phase || "—"}
                {s.phase_percent != null && <span className="text-xs text-slate-400 ml-1">{s.phase_percent.toFixed(0)}%</span>}
              </td>
              <td>
                <Verdict v={s.passed ? "PASS" : s.status === "skipped" ? "SKIPPED" : "FAIL"} />
                {s.checks && <div className="text-xs text-slate-400 tabular-nums">checks {s.checks}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
      <div className="flex gap-3 no-print">
        <a className="btn" href={`/api/results/${r.result_id}/csv`}><Download size={18} /> Download CSV</a>
        <button className="btn" onClick={() => window.print()}><Printer size={18} /> Print</button>
      </div>
    </Modal>
  );
}

function Info({ k, v }: { k: string; v: string }) {
  return <div className="bg-slate-50 rounded-xl p-3"><div className="label">{k}</div><div className="font-semibold">{v}</div></div>;
}
