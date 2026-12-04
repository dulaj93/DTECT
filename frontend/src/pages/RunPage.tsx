import { useEffect, useMemo, useRef, useState } from "react";
import { useNavigate } from "react-router-dom";
import {
  AlertTriangle, CheckCircle2, ChevronRight, CircleDashed, Loader2, Play, RotateCcw, Search, ShieldCheck,
  SkipForward, Square, XCircle, Zap,
} from "lucide-react";
import { api, reportError } from "../api";
import { useStore } from "../store";
import Diagram from "../components/Diagram";
import OrderControls, { orderResultsPath } from "../components/OrderControls";
import TouchInput, { keepTouchInputFocus } from "../components/TouchInput";
import { Empty, fmtV, Modal } from "../components/ui";
import type { Recipe, RecipeSummary, RunSnapshot, RunStep } from "../types";

export default function RunPage() {
  const run = useStore((s) => s.run);
  if (!run) return <div className="p-10 text-slate-500 flex items-center gap-2"><Loader2 className="animate-spin" /> Connecting…</div>;
  if (run.state === "idle" && run.order_id) return <OrderReady key={run.order_id} run={run} />;
  if (run.state === "idle") return <Setup />;
  if (!run.recipe) return <div className="p-5">Station in use by another operator.</div>;
  return <Live run={run} />;
}

/* ─────────────────────────── Choose the design and open an order ─────────────────────────── */

function Setup() {
  const navigate = useNavigate();
  const [list, setList] = useState<RecipeSummary[] | null>(null);
  const [query, setQuery] = useState("");
  const [selected, setSelected] = useState<string>("");
  const submitting = useRef(false);
  const [order, setOrder] = useState("");
  const [schematic, setSchematic] = useState<Recipe | null>(null);
  const [schematicError, setSchematicError] = useState("");
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.get<RecipeSummary[]>("/api/recipes?approved=true").then(setList).catch(reportError);
  }, []);

  const shown = useMemo(() => {
    const q = query.toLowerCase();
    return (list ?? []).filter((r) => !q || r.name.toLowerCase().includes(q) || r.transformer_id.includes(q));
  }, [list, query]);
  const pick = list?.find((r) => r.transformer_id === selected);
  useEffect(() => {
    if (!pick) return;
    let current = true;
    api.get<Recipe>(`/api/recipes/${encodeURIComponent(pick.transformer_id)}?revision=${pick.revision}`)
      .then((recipe) => { if (current) setSchematic(recipe); })
      .catch((e: Error) => { if (current) setSchematicError(e.message); });
    return () => { current = false; };
  }, [pick]);

  const start = async () => {
    if (!pick || !schematic || !order.trim() || submitting.current) return;
    submitting.current = true;
    setBusy(true);
    try {
      const run = await api.post<RunSnapshot>("/api/run/order", {
        transformer_id: pick.transformer_id, revision: pick.revision, order_ref: order,
      });
      useStore.setState({ run });
      navigate(orderResultsPath(run.order_ref ?? order.trim()));
    } catch (e) {
      reportError(e);
    } finally {
      submitting.current = false;
      setBusy(false);
    }
  };

  return (
    <div className="h-full flex gap-5 p-5">
      <section className="flex-1 min-w-0 flex flex-col">
        <div className="flex items-center gap-3 mb-4">
          <h1 className="text-2xl font-bold flex-1">Choose the transformer</h1>
          <div className="relative w-80">
            <Search size={18} className="absolute left-3 top-3.5 text-slate-400" />
            <TouchInput id="design-search" keyboardLabel="Design search keyboard" aria-label="Search name or ID"
              className="input pl-10" placeholder="Search name or ID" value={query} onValueChange={setQuery} />
          </div>
        </div>
        <div className="flex-1 overflow-auto -m-1 p-1">
          {list && !shown.length && (
            <Empty icon={<Search size={48} />} title={query ? "No matching designs" : "No approved designs"}>
              {!query && "Approved designs appear here after Quality review."}
            </Empty>
          )}
          <div className="grid grid-cols-2 xl:grid-cols-3 gap-3">
            {shown.map((r) => {
              const active = r.transformer_id === selected;
              return (
                <button
                  key={r.transformer_id}
                  disabled={!!r.error}
                  onClick={() => { setSelected(r.transformer_id); setSchematic(null); setSchematicError(""); setOrder(""); }}
                  className={`card text-left p-4 transition border-2 ${active ? "border-brand-500 ring-4 ring-brand-100" : "border-transparent hover:border-slate-300"} disabled:opacity-50`}
                >
                  <div className="font-bold text-lg leading-snug line-clamp-2">{r.name}</div>
                  <div className="text-xs text-slate-400 font-mono mb-3">{r.transformer_id}</div>
                  {r.error ? (
                    <div className="text-xs text-fail-600">{r.error}</div>
                  ) : (
                    <div className="flex flex-wrap gap-1.5">
                      <span className="chip bg-amber-100 text-amber-800"><Zap size={12} />{r.supply_level} V in</span>
                      <span className="chip bg-slate-100 text-slate-600">{r.windings} windings</span>
                      <span className="chip bg-slate-100 text-slate-600">{r.steps} steps</span>
                      {!!r.problems && (
                        <span className="chip bg-fail-100 text-fail-700"><AlertTriangle size={12} />Needs fixing</span>
                      )}
                    </div>
                  )}
                </button>
              );
            })}
          </div>
        </div>
      </section>

      {pick && <Modal wide title={pick.name} onClose={busy ? undefined : () => setSelected("")}>
        <p className="mb-2 text-sm text-slate-600">Rev {pick.revision} · Input {pick.supply_level} V · {pick.steps} measurements</p>
        <h3 className="font-semibold">DUT connection schematic</h3>
        <p className="text-sm text-slate-600">Match the DUT leads to the bench terminals shown before starting the order.</p>
        {schematicError ? <p role="alert" className="py-4 text-fail-600">{schematicError}</p>
          : schematic ? <Diagram recipe={schematic} height="clamp(210px, 36dvh, 380px)" />
          : <p role="status" className="py-4 text-slate-500">Loading schematic…</p>}
        <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => { event.preventDefault(); start(); }}>
          <div className="flex-1 min-w-64">
            <label htmlFor="order-reference" className="label">Order reference</label>
            <TouchInput id="order-reference" keyboardLabel="Order reference keyboard" maxLength={120} required
              className="input font-mono" value={order} onValueChange={setOrder} disabled={busy} />
          </div>
          <button className="btn btn-primary" disabled={!schematic || !order.trim() || busy} onPointerDown={keepTouchInputFocus}>
            {busy ? <Loader2 className="animate-spin" /> : <Play size={20} />} Start order
          </button>
        </form>
      </Modal>}
    </div>
  );
}

function OrderReady({ run }: { run: RunSnapshot }) {
  const recipe = useRunDesign(run);
  return <div className="space-y-4 p-5">
    <OrderControls key={run.order_id} run={run} />
    {recipe && <section className="card p-4">
      <h2 className="font-semibold">DUT connection schematic</h2>
      <Diagram recipe={recipe} height="clamp(210px, 46dvh, 440px)" />
    </section>}
  </div>;
}

/* ─────────────────────────── 2. confirm + live progress + result ─────────────────────────── */

function useRunDesign(run: RunSnapshot) {
  const [recipe, setRecipe] = useState<Recipe | null>(null);
  const tid = run.recipe?.transformer_id;
  useEffect(() => {
    if (!tid) return;
    let current = true;
    api.get<Recipe>("/api/run/design")
      .then((r) => { if (current) setRecipe(r); })
      .catch(() => { if (current) setRecipe(null); });
    return () => { current = false; };
  }, [tid, run.recipe?.revision, run.order_id]);
  return recipe;
}

function Live({ run }: { run: RunSnapshot }) {
  const bench = useStore((s) => s.bench);
  const recipe = useRunDesign(run);

  const done = run.steps.filter((s) => s.status === "pass" || s.status === "fail").length;
  const cur = run.steps[run.current];
  const highlight = run.state === "running" && cur ? { winding_id: cur.winding_id, tap_index: cur.tap_index } : null;

  return (
    <div className="h-full flex flex-col gap-4 p-5">
      {run.state === "done" ? <Verdict key={run.started_at ?? run.serial} run={run} /> : <Header run={run} done={done} />}
      {run.state === "done" && run.order_id &&
        <OrderControls key={run.result_id ?? run.serial} run={run} />}

      <div className="flex-1 min-h-0 flex gap-4">
        <section className="flex-1 min-w-0 card overflow-hidden flex flex-col">
          <StepTable steps={run.steps} current={run.state === "running" ? run.current : -1} />
        </section>
        <aside className="w-[400px] shrink-0 flex flex-col gap-4">
          <div className="grid grid-cols-2 gap-3">
            <BigMeter title="V1 · Input" value={bench?.v1?.value} ok={!!bench?.v1?.connected}
                      sub={run.recipe ? `needs ${run.recipe.supply_level} V` : ""} />
            <BigMeter title="V2 · Measured" value={bench?.v2?.value} ok={!!bench?.v2?.connected}
                      sub={cur?.expected != null ? `expect ${fmtV(cur.expected)}` : cur ? `≈ ${fmtV(cur.nominal_voltage * ((bench?.v1?.value ?? 0) / (cur.excitation_nominal || 1)))}` : ""} />
          </div>
          <div className="card flex-1 min-h-0 p-2 flex items-center justify-center">
            {recipe ? <Diagram recipe={recipe} highlight={highlight} width={560} /> : <span className="text-slate-400">Diagram</span>}
          </div>
        </aside>
      </div>

      {run.state === "confirm" && <ConfirmDialog run={run} />}
    </div>
  );
}

function Header({ run, done }: { run: RunSnapshot; done: number }) {
  const total = run.steps.length;
  const pct = total ? (done / total) * 100 : 0;
  return (
    <div className="card p-5 flex items-center gap-6">
      <div className="min-w-0">
        <div className="text-sm text-slate-500 font-semibold">{run.recipe?.name}{run.order_ref && ` · Order ${run.order_ref}`}</div>
        <div className="text-3xl font-black font-mono">{run.serial}</div>
      </div>
      <div className="flex-1">
        <div className="flex justify-between text-sm font-semibold mb-1.5">
          <span className="flex items-center gap-2 text-brand-700">
            {run.state === "running" && <Loader2 size={16} className="animate-spin" />} {run.message || "Ready"}
          </span>
          <span className="text-slate-500">{done} / {total}</span>
        </div>
        <div className="h-3 rounded-full bg-slate-100 overflow-hidden">
          <div className="h-full bg-brand-500 transition-all duration-500" style={{ width: `${pct}%` }} />
        </div>
      </div>
      <button className="btn btn-lg btn-danger" onClick={() => api.post("/api/run/stop").catch(reportError)}>
        <Square size={20} fill="currentColor" /> Stop
      </button>
    </div>
  );
}

function Verdict({ run }: { run: RunSnapshot }) {
  const [serial, setSerial] = useState("");
  const style = {
    PASS: { bg: "bg-pass-600", icon: <CheckCircle2 size={64} />, title: "PASS" },
    FAIL: { bg: "bg-fail-600", icon: <XCircle size={64} />, title: "FAIL" },
    ABORTED: { bg: "bg-amber-500", icon: <AlertTriangle size={64} />, title: "STOPPED" },
    ERROR: { bg: "bg-fail-700", icon: <AlertTriangle size={64} />, title: "NOT TESTED" },
  }[run.verdict ?? "ERROR"];
  const [busy, setBusy] = useState(false);
  const submitting = useRef(false);
  const scan = useRef<string>();
  const next = async () => {
    if (!serial.trim() || !run.result_id || submitting.current) return;
    submitting.current = true;
    setBusy(true);
    try {
      scan.current ??= crypto.randomUUID();
      useStore.setState({ run: await api.post<RunSnapshot>("/api/run/next", { serial, scan_id: scan.current }) });
    } catch (e) { reportError(e); } finally { submitting.current = false; setBusy(false); }
  };

  return (
    <div className={`${style.bg} text-white rounded-2xl p-5 flex items-center gap-6 shadow-lg`}>
      {style.icon}
      <div className="min-w-0">
        <div className="text-5xl font-black tracking-tight">{style.title}</div>
        <div className="text-lg font-semibold opacity-95">{run.serial} · {run.message}</div>
        {run.notes.map((n, i) => <div key={i} className="text-sm opacity-90">⚠ {n}</div>)}
        <div className="text-sm opacity-80 mt-1">
          This session: {run.session.tested} tested · {run.session.passed} pass · {run.session.failed} fail
          {run.applied_voltage != null && ` · input ${run.applied_voltage} V`}
        </div>
      </div>
      {!run.order_id && <div className="flex-1" />}
      {!run.order_id &&
      <div className="flex flex-col gap-2 w-[360px] shrink-0">
        <div className="flex gap-2">
          <TouchInput id="next-serial" keyboardLabel="Next serial number keypad" aria-label="Next serial number"
            manualKeypad maxLength={120} autoFocus className="input h-14 min-w-0 text-xl font-mono text-slate-800" placeholder="Next serial"
            value={serial} disabled={!run.result_id} onValueChange={(value) => { scan.current = undefined; setSerial(value); }}
            onKeyDown={(e) => { if (e.key === "Enter" && !e.repeat) { e.preventDefault(); next(); } }} />
          <button className="btn btn-lg bg-white text-slate-800 border-white" disabled={!serial.trim() || busy || !run.result_id}
            onPointerDown={keepTouchInputFocus} onClick={next}>
            <SkipForward /> Next
          </button>
        </div>
        <div className="flex gap-2">
          <button className="btn flex-1 bg-white/15 border-white/30 text-white hover:bg-white/25" onClick={() => api.post("/api/run/retry").catch(reportError)}>
            <RotateCcw size={18} /> Retest
          </button>
          <button className="btn flex-1 bg-white/15 border-white/30 text-white hover:bg-white/25" onClick={() => api.post("/api/run/finish").catch(reportError)}>
            Finish
          </button>
        </div>
      </div>}
    </div>
  );
}

function ConfirmDialog({ run }: { run: RunSnapshot }) {
  const [busy, setBusy] = useState(false);
  const level = run.recipe?.supply_level;
  const items = [
    "The transformer is connected to the test leads with the correct wire colours",
    "The safety cover is closed and nobody is touching the unit",
    run.supply_mode === "auto"
      ? `The input will switch automatically to ${level} V`
      : `Set the input voltage selector to ${level} V`,
  ];
  const go = async () => {
    setBusy(true);
    try { await api.post("/api/run/confirm"); } catch (e) { reportError(e); } finally { setBusy(false); }
  };
  return (
    <Modal title={<span className="flex items-center gap-2"><ShieldCheck className="text-brand-500" /> Ready to test {run.serial}?</span>}>
      <p className="text-slate-600 mb-4">{run.recipe?.name} · {run.steps.length} measurements</p>
      <ul className="space-y-3 mb-6">
        {items.map((t, i) => (
          <li key={i} className={`flex gap-3 items-start text-lg ${i === 2 ? "font-bold text-amber-700" : ""}`}>
            <ChevronRight className="mt-1 shrink-0 text-brand-500" /> {t}
          </li>
        ))}
      </ul>
      <div className="flex gap-3">
        <button className="btn btn-lg flex-1" onClick={() => api.post("/api/run/cancel").catch(reportError)}>Cancel</button>
        <button className="btn btn-lg btn-pass flex-[2]" disabled={busy} onClick={go}>
          {busy ? <Loader2 className="animate-spin" /> : <Zap />} Power on & test
        </button>
      </div>
    </Modal>
  );
}

function BigMeter({ title, value, ok, sub }: { title: string; value: number | null | undefined; ok: boolean; sub: string }) {
  return (
    <div className="card p-4">
      <div className="label">{title}</div>
      <div className={`text-3xl font-black tabular-nums ${ok ? "text-slate-900" : "text-slate-300"}`}>{ok ? fmtV(value) : "No meter"}</div>
      <div className="text-xs text-slate-500 font-medium h-4">{sub}</div>
    </div>
  );
}

function StepTable({ steps, current }: { steps: RunStep[]; current: number }) {
  const rowRef = useRef<HTMLTableRowElement>(null);
  useEffect(() => {
    // braces matter: newer browsers return a Promise from scrollIntoView, which React must not get as cleanup
    rowRef.current?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [current]);
  return (
    <div className="overflow-auto flex-1">
      <table className="grid-table">
        <thead>
          <tr>
            <th className="w-10">#</th><th>Measurement</th><th className="text-right">Expected</th>
            <th className="text-right">Measured</th><th className="text-right">Dev.</th><th>Phase</th><th className="w-28">Result</th>
          </tr>
        </thead>
        <tbody>
          {steps.map((s, i) => (
            <tr key={s.rule_id} ref={i === current ? rowRef : undefined}
                className={i === current ? "bg-brand-50" : s.status === "fail" ? "bg-fail-50" : ""}>
              <td className="text-slate-400 font-semibold">{i + 1}</td>
              <td>
                <div className="font-semibold">{s.label}</div>
                <div className="text-xs text-slate-400">
                  {s.route ? `relays ${s.route.relays.slice(0, s.route.kind === "A" ? 2 : 1).join(" + ")}` : s.route_error}
                  {" · "}±{s.tolerance_percent}%
                </div>
                {s.error && <div className="text-xs text-fail-600 font-semibold">{s.error}</div>}
              </td>
              <td className="text-right tabular-nums">{fmtV(s.expected ?? null)}</td>
              <td className="text-right tabular-nums font-bold">{fmtV(s.measured ?? null)}</td>
              <td className="text-right tabular-nums text-slate-500">{s.deviation_percent != null ? `${s.deviation_percent.toFixed(1)}%` : "—"}</td>
              <td>
                {s.phase_check ? (s.phase === true ? <span className="text-pass-600 font-bold">IN</span> : s.phase === false ? <span className="text-fail-600 font-bold">OUT</span> : "…") : <span className="text-slate-300">—</span>}
                {s.phase_percent != null && <span className="text-xs text-slate-400 ml-1">{s.phase_percent.toFixed(0)}%</span>}
              </td>
              <td>
                <StatusPill status={s.status} />
                {s.checks && <div className="text-xs text-slate-400 mt-1 tabular-nums" title="passing / failing independent checks">checks {s.checks}</div>}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function StatusPill({ status }: { status: RunStep["status"] }) {
  switch (status) {
    case "pass": return <span className="chip bg-pass-100 text-pass-700"><CheckCircle2 size={14} /> PASS</span>;
    case "fail": return <span className="chip bg-fail-100 text-fail-700"><XCircle size={14} /> FAIL</span>;
    case "measuring": return <span className="chip bg-brand-100 text-brand-700"><Loader2 size={14} className="animate-spin" /> Measuring</span>;
    case "skipped": return <span className="chip bg-slate-100 text-slate-500">Skipped</span>;
    default: return <span className="chip bg-slate-50 text-slate-400"><CircleDashed size={14} /> Waiting</span>;
  }
}
