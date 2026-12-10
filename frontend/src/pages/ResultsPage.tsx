import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { CheckCircle2, ClipboardList, Download, Printer, Search, XCircle } from "lucide-react";
import { api, reportError } from "../api";
import { Empty, fmtV, Modal } from "../components/ui";
import OrderControls from "../components/OrderControls";
import TouchInput, { keepTouchInputFocus } from "../components/TouchInput";
import { useStore } from "../store";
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
  const run = useStore((s) => s.run);
  const superadmin = useStore((s) => s.user?.role === "superadmin");
  const [params, setParams] = useSearchParams();
  const order = params.get("order_ref")?.trim() ?? "";
  const [orderDraft, setOrderDraft] = useState(order);
  const [days, setDays] = useState<string[]>([]);
  const [day, setDay] = useState<string>("");
  const [query, setQuery] = useState("");
  const [data, setData] = useState<{ filter: string; rows: ResultSummary[] }>();
  const [open, setOpen] = useState<FullResult | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [refresh, setRefresh] = useState(0);
  const filter = order ? `order=${order}` : `day=${day}`;
  const rows = data?.filter === filter ? data.rows : null;
  const currentOrder = run?.order_ref === order && run.order_id && (run.state === "idle" || run.state === "done");

  useEffect(() => {
    if (order) return;
    let current = true;
    api.get<string[]>("/api/results/days").then((d) => {
      if (!current) return;
      setDays(d);
      setDay((selected) => d.includes(selected) ? selected : d[0] ?? "");
      if (!d.length) setData({ filter: "day=", rows: [] });
    }).catch(reportError);
    return () => { current = false; };
  }, [order, run?.result_id, refresh]);
  useEffect(() => { setOrderDraft(order); setOpen(null); }, [order]);
  useEffect(() => {
    if (!order && !day) return;
    let current = true;
    const t = setTimeout(() => {
      const search = new URLSearchParams(order ? { order_ref: order, q: query } : { day, q: query });
      api.get<ResultSummary[]>(`/api/results?${search}`)
        .then((results) => { if (current) setData({ filter, rows: results }); })
        .catch((e) => { if (current) reportError(e); });
    }, query ? 200 : 0);
    return () => { current = false; clearTimeout(t); };
  }, [day, order, filter, query, run?.result_id, refresh]);

  const show = (id: string) => api.get<FullResult>(`/api/results/${id}`).then(setOpen).catch(reportError);
  const remove = async (result: FullResult) => {
    if (!window.confirm(`Permanently delete this test result for ${result.serial}?`)) return;
    setDeleting(true);
    try {
      await api.del(`/api/results/${result.result_id}`);
      setOpen(null);
      setRefresh((value) => value + 1);
    } catch (e) { reportError(e); } finally { setDeleting(false); }
  };
  const count = (verdict: string) => rows?.filter((r) => r.verdict === verdict).length ?? 0;

  return (
    <div className="p-5 max-w-6xl mx-auto">
      <div className="mb-4">
        <h1 className="text-2xl font-bold flex-1">Results</h1>
        {order && <p className="mt-1 break-words font-semibold">Order {order}</p>}
      </div>
      {currentOrder && !open && <div className="mb-4">
        <OrderControls key={`${run.order_id}/${run.result_id ?? ""}`} run={run} onResults />
      </div>}
      <div className="mb-4 flex flex-wrap items-end gap-3">
        <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => {
          event.preventDefault();
          setQuery("");
          setParams({ order_ref: orderDraft.trim() });
        }}>
          <div>
            <label htmlFor="results-order" className="label">Order reference</label>
            <TouchInput id="results-order" keyboardLabel="Order reference keyboard" className="input font-mono"
              value={orderDraft} onValueChange={setOrderDraft} maxLength={120} required />
          </div>
          <button className="btn" disabled={!orderDraft.trim()} onPointerDown={keepTouchInputFocus}>Find order</button>
        </form>
        {order && <button className="btn" onClick={() => { setQuery(""); setParams({}); }}>Browse by date</button>}
        <div className="relative w-72">
          <Search size={18} className="absolute left-3 top-3.5 text-slate-400" />
          <TouchInput className="input pl-10" aria-label="Filter results" keyboardLabel="Results filter keyboard"
            placeholder="Serial, transformer, operator" value={query} onValueChange={setQuery} />
        </div>
        {!order && day &&
          <a className="btn" href={`/api/results/${day}/summary.csv`}><Download size={18} /> Day summary (CSV)</a>}
      </div>

      {!order && <div className="flex gap-2 mb-4 overflow-x-auto pb-1">
        {days.map((d) => (
          <button key={d} className={`tab whitespace-nowrap ${d === day ? "tab-active" : "bg-white"}`} onClick={() => setDay(d)}>
            {new Date(d + "T00:00").toLocaleDateString(undefined, { weekday: "short", day: "numeric", month: "short" })}
          </button>
        ))}
      </div>}

      {rows && !rows.length ? (
        <Empty icon={<ClipboardList size={56} />} title={query ? "No matching results" : "No results yet"}>
          {!query && "Finished tests appear here, one row per test attempt."}
        </Empty>
      ) : (
        <>
          {rows && (
            <div className="flex gap-3 mb-3">
              <span className="chip bg-slate-200 text-slate-700 h-8">{rows.length} attempts</span>
              <span className="chip bg-pass-100 text-pass-700 h-8">{count("PASS")} pass</span>
              <span className="chip bg-fail-100 text-fail-700 h-8">{count("FAIL")} fail</span>
              <span className="chip bg-amber-100 text-amber-800 h-8">{count("ABORTED")} stopped · {count("ERROR")} errors</span>
            </div>
          )}
          <div className="card overflow-hidden">
            <table className="grid-table">
              <thead><tr><th>{order ? "Tested" : "Time"}</th>{!order && <th>Order reference</th>}<th>Serial</th><th>Transformer</th><th>Operator</th><th>Steps</th><th>Result</th></tr></thead>
              <tbody>
                {rows?.map((r) => (
                  <tr key={r.result_id} className="hover:bg-slate-50">
                    <td className="tabular-nums">{order ? r.started_at?.slice(0, 16).replace("T", " ") : r.started_at?.slice(11, 16)}</td>
                    {!order && <td>{r.order_ref || "—"}</td>}
                    <td><button className="font-mono font-bold text-brand-700 underline" onClick={() => show(r.result_id)}>{r.serial}</button></td>
                    <td>{r.transformer}{r.revision != null && <span className="block text-xs text-slate-500">Rev {r.revision}</span>}</td>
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

      {open && <ResultDetail r={open} onClose={() => setOpen(null)} deleting={deleting}
        onDelete={superadmin ? () => remove(open) : undefined} />}
    </div>
  );
}

function Verdict({ v }: { v: string }) {
  return v === "PASS"
    ? <span className="chip bg-pass-100 text-pass-700"><CheckCircle2 size={14} /> PASS</span>
    : <span className="chip bg-fail-100 text-fail-700"><XCircle size={14} /> {v}</span>;
}

function ResultDetail({ r, onClose, deleting, onDelete }: {
  r: FullResult; onClose: () => void; deleting: boolean; onDelete?: () => void;
}) {
  return (
    <Modal wide onClose={onClose} title={<span className="flex items-center gap-3">{r.serial} <Verdict v={r.verdict} /></span>}>
      <div className="grid grid-cols-4 gap-3 text-sm mb-4">
        {r.order_ref && <Info k="Order reference" v={r.order_ref} />}
        <Info k="Transformer" v={r.transformer_name} />
        <Info k="Revision" v={r.revision == null ? "—" : String(r.revision)} />
        <Info k="Station" v={r.station} />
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
        {onDelete && <button className="btn btn-danger" disabled={deleting} onClick={onDelete}>Delete result</button>}
      </div>
    </Modal>
  );
}

function Info({ k, v }: { k: string; v: string }) {
  return <div className="bg-slate-50 rounded-xl p-3"><div className="label">{k}</div><div className="font-semibold">{v}</div></div>;
}
