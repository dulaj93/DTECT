import { useEffect, useState } from "react";
import { Loader2, RefreshCw, Save } from "lucide-react";
import exampleSettings from "../../../config/settings.example.json";
import { api, reportError } from "../api";
import { useStore } from "../store";
import { Field, NumberInput, Toggle } from "../components/ui";
import TouchInput from "../components/TouchInput";
import type { Settings } from "../types";

interface Discovered {
  ports: { device: string; description: string }[];
  meters: { serial: string; bridge: string }[];
}

export default function SettingsPage() {
  return <SettingsForm />;
}

function SettingsForm() {
  const toast = useStore((s) => s.toast);
  const [s, setS] = useState<Settings | null>(null);
  const [found, setFound] = useState<Discovered>({ ports: [], meters: [] });
  const [saving, setSaving] = useState(false);

  const discover = () => api.get<Discovered>("/api/bench/discover").then(setFound).catch(reportError);
  useEffect(() => {
    api.get<Settings>("/api/settings").then(setS).catch(reportError);
    discover();
  }, []);

  const edit = (fn: (d: Settings) => void) => setS((cur) => {
    if (!cur) return cur;
    const d = structuredClone(cur);
    fn(d);
    return d;
  });

  const restoreMeasurementDefaults = () => {
    edit((draft) => { draft.run = { ...exampleSettings.run }; });
    toast("Measurement defaults loaded. Select Save settings to apply.", "success");
  };

  const save = async () => {
    if (!s) return;
    setSaving(true);
    try {
      setS(await api.put<Settings>("/api/settings", s));
      toast("Station settings saved for all accounts", "success");
    } catch (e) { reportError(e); } finally { setSaving(false); }
  };

  if (!s) return <div className="p-10 text-slate-500"><Loader2 className="animate-spin" /></div>;

  const meterOptions = (current: string) => {
    const serials = new Set(found.meters.map((m) => m.serial));
    if (current) serials.add(current);
    return [...serials];
  };

  return (
    <div className="p-5 max-w-4xl mx-auto space-y-4">
      <div className="flex items-center">
        <h1 className="text-2xl font-bold flex-1">Settings</h1>
        <button className="btn btn-primary btn-lg" onClick={save} disabled={saving}>
          {saving ? <Loader2 className="animate-spin" /> : <Save />} Save settings
        </button>
      </div>

      <section className="card p-5 grid grid-cols-2 gap-4">
        <h3 className="col-span-2 text-lg font-bold">Station</h3>
        <Field label="Station name"><TouchInput className="input" keyboardLabel="Station name keyboard" value={s.station_name}
          onValueChange={(value) => edit((d) => { d.station_name = value; })} /></Field>
      </section>

      <section className="card p-5 grid grid-cols-2 gap-4">
        <div className="col-span-2 flex items-center">
          <h3 className="text-lg font-bold flex-1">Hardware</h3>
          <button className="btn btn-sm" onClick={discover}><RefreshCw size={16} /> Scan USB</button>
        </div>
        <Field label="Simulator" hint="Run without the bench (training, demos, development)">
          <Toggle checked={s.hardware.simulate} onChange={(v) => edit((d) => { d.hardware.simulate = v; })} label={s.hardware.simulate ? "Simulator ON" : "Real bench"} />
        </Field>
        <Field label="Relay controller port">
          <select className="input" value={s.hardware.relay_port} onChange={(e) => edit((d) => { d.hardware.relay_port = e.target.value; })}>
            <option value="">Auto-detect</option>
            {found.ports.map((p) => <option key={p.device} value={p.device}>{p.device} — {p.description}</option>)}
            {s.hardware.relay_port && !found.ports.some((p) => p.device === s.hardware.relay_port) && <option value={s.hardware.relay_port}>{s.hardware.relay_port}</option>}
          </select>
        </Field>
        <Field label="V1 meter (input / energizing side)">
          <select className="input font-mono" value={s.meters.v1_serial} onChange={(e) => edit((d) => { d.meters.v1_serial = e.target.value; })}>
            <option value="">Auto (first free meter)</option>
            {meterOptions(s.meters.v1_serial).map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
        </Field>
        <Field label="V2 meter (measurement side)">
          <select className="input font-mono" value={s.meters.v2_serial} onChange={(e) => edit((d) => { d.meters.v2_serial = e.target.value; })}>
            <option value="">Auto (first free meter)</option>
            {meterOptions(s.meters.v2_serial).map((m) => <option key={m} value={m}>{m}</option>)}
          </select>
        </Field>
        <p className="col-span-2 text-sm text-slate-500">{found.meters.length} meter(s) and {found.ports.length} serial port(s) found. Use Service › Meters to see which meter is which.</p>
      </section>

      <section className="card p-5 grid grid-cols-2 gap-4">
        <h3 className="col-span-2 text-lg font-bold">Input supply</h3>
        <Field label="Supply switching">
          <div className="flex gap-2">
            {(["manual", "auto"] as const).map((m) => (
              <button key={m} className={`btn flex-1 ${s.supply.mode === m ? "btn-primary" : ""}`} onClick={() => edit((d) => { d.supply.mode = m; })}>
                {m === "manual" ? "Manual (operator)" : "Automatic (relay module)"}
              </button>
            ))}
          </div>
        </Field>
        <Field label="Allowed input deviation (%)" hint="V1 must be this close to the selected level before testing">
          <NumberInput value={s.supply.v1_tolerance_percent} onChange={(v) => edit((d) => { d.supply.v1_tolerance_percent = v; })} />
        </Field>
      </section>

      <section className="card p-5 grid grid-cols-3 gap-4">
        <div className="col-span-3 flex flex-wrap items-center justify-between gap-2">
          <h3 className="text-lg font-bold">Measurement</h3>
          <button className="btn btn-sm" onClick={restoreMeasurementDefaults} disabled={saving}>
            <RefreshCw size={16} /> Restore measurement defaults
          </button>
        </div>
        <Field label="Settle time per step (s)" hint="Wait after switching relays before collecting samples"><NumberInput value={s.run.settle_s} onChange={(v) => edit((d) => { d.run.settle_s = v; })} /></Field>
        <Field label="Readings averaged" hint="Consecutive readings that must agree"><NumberInput value={s.run.samples} onChange={(v) => edit((d) => { d.run.samples = Math.max(1, Math.round(v)); })} /></Field>
        <Field label="Readings agree within (%)" hint={`or within ${s.run.stable_min_delta_v} V for low readings`}>
          <NumberInput value={s.run.stable_tolerance_percent} onChange={(v) => edit((d) => { d.run.stable_tolerance_percent = Math.max(0.1, v); })} />
        </Field>
        <Field label="Wait for steady reading (s)" hint="Step fails as “not stable” after this">
          <NumberInput value={s.run.stable_timeout_s} onChange={(v) => edit((d) => { d.run.stable_timeout_s = Math.max(1, v); })} />
        </Field>
        <Field label="Checks to confirm a PASS" hint="Number of passing checks with fresh samples">
          <NumberInput value={s.run.pass_confirmations} onChange={(v) => edit((d) => { d.run.pass_confirmations = Math.min(5, Math.max(2, Math.round(v))); })} />
        </Field>
        <Field label="Checks to confirm a FAIL" hint="A step fails only after this many failing measurements">
          <NumberInput value={s.run.fail_confirmations} onChange={(v) => edit((d) => { d.run.fail_confirmations = Math.min(5, Math.max(3, Math.round(v))); })} />
        </Field>
        <Field label="Phase check">
          <Toggle checked={s.run.phase_check} onChange={(v) => edit((d) => { d.run.phase_check = v; })} label={s.run.phase_check ? "On" : "Off"} />
        </Field>
        <Field label="Phase readings averaged" hint="Each reading = 100 ms of input samples">
          <NumberInput value={s.run.phase_samples} onChange={(v) => edit((d) => { d.run.phase_samples = Math.min(20, Math.max(1, Math.round(v))); })} />
        </Field>
        <Field label="In-phase threshold (% HIGH)" hint="Average share of HIGH samples needed for IN">
          <NumberInput value={s.run.phase_threshold_percent} onChange={(v) => edit((d) => { d.run.phase_threshold_percent = Math.min(100, Math.max(1, v)); })} />
        </Field>
      </section>
    </div>
  );
}
