import { useEffect, useRef, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Play, RotateCcw, ScanBarcode, ShieldCheck } from "lucide-react";
import { api, reportError } from "../api";
import { useStore } from "../store";
import type { RunSnapshot } from "../types";
import TouchInput, { keepTouchInputFocus } from "./TouchInput";

export function orderResultsPath(order: string) {
  return `/results?${new URLSearchParams({ order_ref: order })}`;
}

export default function OrderControls({ run, onResults = false }: { run: RunSnapshot; onResults?: boolean }) {
  const navigate = useNavigate();
  const [serial, setSerial] = useState("");
  const [retry, setRetry] = useState(false);
  const [busy, setBusy] = useState(false);
  const pending = useRef(false);
  const scanId = useRef<string>();
  const ready = run.simulated || !!run.scan_permit;
  const inputId = "order-unit-serial";

  useEffect(() => {
    if (ready && !busy) document.getElementById(inputId)?.focus();
  }, [ready, busy]);

  const command = async (action: string, data?: object) => {
    if (pending.current) return;
    pending.current = true;
    setBusy(true);
    try {
      const updated = await api.post<RunSnapshot>("/api/run/" + action, data);
      useStore.setState({ run: updated });
      if (action === "scan" || action === "finish") navigate("/run");
    } catch (e) {
      reportError(e);
    } finally {
      pending.current = false;
      setBusy(false);
    }
  };

  const submit = () => {
    if (!ready || !serial.trim() || pending.current) return;
    scanId.current ??= crypto.randomUUID();
    void command("scan", {
      order_id: run.order_id, serial, scan_id: scanId.current, permit: run.scan_permit,
      retry: retry && serial.trim() === run.serial,
    });
  };

  const level = run.recipe?.supply_level;
  return <section className="card space-y-3 p-4">
    <div className="flex flex-wrap items-center justify-between gap-3">
      <div className="min-w-0">
        <h2 className="font-semibold break-words">{run.recipe?.name}</h2>
        <p className="text-sm text-slate-600">Rev {run.recipe?.revision} · Order {run.order_ref}</p>
      </div>
      <div className="flex flex-wrap gap-2">
        {!onResults && run.order_ref && <Link className="btn" to={orderResultsPath(run.order_ref)}>Order results</Link>}
        {onResults && <Link className="btn" to="/run">Run &amp; schematic</Link>}
        <button className="btn" disabled={busy} onClick={() => command("finish")}>Finish order</button>
      </div>
    </div>
    {!ready ? <div className="flex flex-wrap items-center justify-between gap-3">
      <p className="max-w-2xl text-sm text-slate-700">
        Check the DUT leads, close the safety cover, and make sure nobody is touching the unit.
        {run.supply_mode === "manual" ? ` Set the input selector to ${level} V.` : ` The bench will select ${level} V when the test starts.`}
      </p>
      <button className="btn btn-primary" disabled={busy} onClick={() => command("arm", { order_id: run.order_id })}>
        <ShieldCheck size={18} /> Confirm setup
      </button>
    </div> : <form className="flex flex-wrap items-end gap-2" onSubmit={(event) => { event.preventDefault(); submit(); }}>
      {!run.simulated && <p className="w-full text-sm text-slate-700">
        Before scanning each unit, check the DUT leads, close the safety cover, and make sure nobody is touching the unit.
      </p>}
      <div className="min-w-64 flex-1">
        <label htmlFor={inputId} className="label flex items-center gap-2">
          <ScanBarcode size={16} /> {run.state === "done" ? "Scan next serial to start test" : "Scan serial to start test"}
        </label>
        <TouchInput id={inputId} keyboardLabel="Serial number keypad" manualKeypad maxLength={120}
          className="input min-w-0 font-mono" placeholder="Scan or type serial" value={serial}
          disabled={busy} autoComplete="off"
          onValueChange={(value) => { scanId.current = undefined; setSerial(value); }} />
      </div>
      <button className="btn btn-pass" disabled={busy || !serial.trim()} onPointerDown={keepTouchInputFocus}>
        <Play size={18} /> Start test
      </button>
      {run.state === "done" && run.serial && <button type="button" className="btn" disabled={busy}
        onClick={() => {
          scanId.current = undefined;
          setRetry(true);
          setSerial(run.serial);
          document.getElementById(inputId)?.focus();
        }}>
        <RotateCcw size={18} /> Retest
      </button>}
      {!run.simulated && <button type="button" className="btn" disabled={busy} onClick={() => command("cancel")}>
        Pause scanning
      </button>}
    </form>}
  </section>;
}
