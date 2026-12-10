import { ReactNode, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { createPortal } from "react-dom";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";
import {
  AlertTriangle, ArrowLeft, CheckCircle2, ListChecks, Loader2, Plus, RefreshCw, Save, Trash2, Wand2, XCircle, Zap,
} from "lucide-react";
import { api, reportError } from "../api";
import { useStore } from "../store";
import Diagram from "../components/Diagram";
import TouchInput, { keepTouchInputFocus } from "../components/TouchInput";
import { Field, IssueList, NumberInput, Toggle } from "../components/ui";
import { designAuthorRoles, statusLabel } from "./RecipesPage";
import type { Issue, Recipe, RecipeSummary, Step, Tap, Winding } from "../types";

const TABS = ["Details", "Windings", "Relays", "Test steps", "Review"] as const;
type Tab = (typeof TABS)[number];
const PALETTE = ["#2563eb", "#dc2626", "#16a34a", "#eab308", "#7c3aed", "#ea580c", "#7c4a1e", "#1a1a1a", "#6b7280", "#ffffff"];

const newWinding = (id: string, voltage: number, n: number): Winding => ({
  id, voltage, relay_a: null, relay_b: null, start_pin: null, end_pin: null,
  wire_color_start: PALETTE[(2 * n) % PALETTE.length], wire_color_end: PALETTE[(2 * n + 1) % PALETTE.length],
  dot_polarity: true, winding_type: "basic_winding", taps: [],
});

const blankRecipe = (): Recipe => ({
  name: "", transformer_id: "", type: "", rated_power_va: 0, rated_frequency_hz: 50, notes: "",
  primary: [newWinding("P1", 230, 0)], secondary: [newWinding("S1", 0, 1)],
  auto_matrix: { enabled: true, energize_winding: "P1", energize_tap_index: null },
  ratio_rules: [],
  test: { supply_level: 230, tolerance_percent: 5, minimum_absolute_delta: 0.1, phase_check: true },
});

const slugify = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").slice(0, 64);

export default function RecipeEditor() {
  const { id = "new" } = useParams();
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const toast = useStore((s) => s.toast);
  const isNew = id === "new";
  const user = useStore((s) => s.user);
  const canCreate = !!user && designAuthorRoles.includes(user.role);
  const canReview = user?.role === "quality" || user?.role === "admin" || user?.role === "superadmin";
  const [design, setDesign] = useState<RecipeSummary>();
  const [comment, setComment] = useState("");
  const canEdit = canCreate && (user?.role !== "supervisor" || isNew || design?.author === user.id);
  const readOnly = !canEdit || design?.status === "review";


  const [recipe, setRecipe] = useState<Recipe | null>(null);
  const [tab, setTab] = useState<Tab>("Details");
  const [issues, setIssues] = useState<Issue[]>([]);
  const [steps, setSteps] = useState<Step[]>([]);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [idTouched, setIdTouched] = useState(!isNew);
  // Test steps are regenerated when the windings changed since the last generate.
  const topoVersion = useRef(0);
  const rulesVersion = useRef(0);

  useEffect(() => {
    const from = params.get("from");
    if (!isNew) {
      api.get<RecipeSummary[]>("/api/recipes").then(async (entries) => {
        const current = entries.find((entry) => entry.transformer_id === id);
        if (!current) throw new Error("Design not found");
        setRecipe(await api.get<Recipe>(`/api/recipes/${id}?revision=${current.revision}`));
        setDesign(current);
      }).catch((e) => { reportError(e); navigate("/recipes"); });
    } else if (from) {
      api.get<Recipe>(`/api/recipes/${from}`).then((r) => {
        setRecipe({ ...r, name: `${r.name} (copy)`, transformer_id: `${r.transformer_id}_copy` });
        setIdTouched(true);
        setDirty(true);
      }).catch(reportError);
    } else {
      setRecipe(blankRecipe());
    }
  }, [id, isNew, params, navigate]);

  const update = useCallback((fn: (draft: Recipe) => void, topology = false) => {
    setRecipe((r) => {
      if (!r) return r;
      const draft = structuredClone(r);
      fn(draft);
      return draft;
    });
    setDirty(true);
    if (topology) topoVersion.current++;
  }, []);

  // live validation
  useEffect(() => {
    if (!recipe) return;
    const t = setTimeout(() => {
      api.post<{ issues: Issue[]; steps: Step[] }>("/api/recipes-tools/check", recipe)
        .then((r) => { setIssues(r.issues); setSteps(r.steps); })
        .catch(() => {});
    }, 350);
    return () => clearTimeout(t);
  }, [recipe]);

  const regenerate = useCallback(async (r: Recipe, quiet = false): Promise<Recipe | null> => {
    try {
      const out = await api.post<Recipe>("/api/recipes-tools/generate-steps", r);
      rulesVersion.current = topoVersion.current;
      setRecipe(out);
      setDirty(true);
      if (!quiet) toast(`${out.ratio_rules.length} test steps generated`, "success");
      return out;
    } catch (e) {
      if (!quiet) reportError(e);
      return null;
    }
  }, [toast]);

  const openTab = (t: Tab) => {
    setTab(t);
    if ((t === "Test steps" || t === "Review") && recipe && topoVersion.current !== rulesVersion.current && recipe.auto_matrix.energize_winding) {
      regenerate(recipe, true);
    }
  };

  const save = async () => {
    if (!recipe || readOnly) return;
    let r = recipe;
    if (topoVersion.current !== rulesVersion.current && r.auto_matrix.energize_winding) {
      r = (await regenerate(r, true)) ?? r;
    }
    if (!r.transformer_id) { toast("Give the transformer a name first", "error"); setTab("Details"); return; }
    setSaving(true);
    try {
      const base = design ? `?base=${design.revision}` : "";
      const res = await api.put<{ recipe: Recipe; revision: number; issues: Issue[] }>(`/api/recipes/${r.transformer_id}${base}`, r);
      if (design) setDesign({ ...design, revision: res.revision, status: "draft", author: user?.id ?? "", reviewer: null, comment: "" });
      setDirty(false);
      const errors = res.issues.filter((i) => i.level === "error").length;
      toast(errors ? `Saved — ${errors} problem(s) must be fixed before testing` : "Saved", errors ? "error" : "success");
      if (isNew) navigate(`/recipes/${r.transformer_id}`, { replace: true });
    } catch (e) {
      reportError(e);
    } finally {
      setSaving(false);
    }
  };

  const review = async (action: "submit" | "approve" | "return") => {
    if (!design || dirty) return;
    setSaving(true);
    try {
      await api.post(`/api/recipes/${id}/${design.revision}/review`, { action, comment });
      navigate("/recipes");
    } catch (e) { reportError(e); } finally { setSaving(false); }
  };

  if (isNew && !canCreate) return <div className="p-5">Only Supervisors, Engineers, and Administrators can create designs.</div>;
  if (!recipe) return <div className="p-10 text-slate-500 flex gap-2"><Loader2 className="animate-spin" /> Loading…</div>;

  const errors = issues.filter((i) => i.level === "error");
  const warnings = issues.filter((i) => i.level === "warning");

  return (
    <div className="h-full flex flex-col">
      {/* header */}
      <div className="no-print flex items-center gap-3 px-5 py-3 bg-white border-b border-slate-200">
        <button className="btn btn-ghost" onClick={() => (!dirty || window.confirm("Leave without saving?")) && navigate("/recipes")}>
          <ArrowLeft size={20} />
        </button>
        <div className="min-w-0">
          <div className="text-xl font-bold truncate">{recipe.name || "New transformer"}</div>
          <div className="text-xs font-mono text-slate-400">{recipe.transformer_id || "—"}{design && ` · Rev ${design.revision} · ${statusLabel[design.status]}`}{dirty && " · unsaved changes"}</div>
        </div>
        <div className="flex gap-1 mx-auto">
          {TABS.map((t, i) => (
            <button key={t} className={`tab whitespace-nowrap ${tab === t ? "tab-active" : ""}`} onClick={() => openTab(t)}>
              <span className="opacity-60 mr-1">{i + 1}</span> {t}
            </button>
          ))}
        </div>
        <button className="chip h-9 px-3 bg-slate-100" onClick={() => openTab("Review")}>
          {errors.length ? <span className="text-fail-600 flex items-center gap-1"><XCircle size={14} />{errors.length}</span>
            : <span className="text-pass-600 flex items-center gap-1"><CheckCircle2 size={14} />OK</span>}
          {warnings.length > 0 && <span className="text-amber-600 flex items-center gap-1 ml-1"><AlertTriangle size={14} />{warnings.length}</span>}
        </button>
        {!readOnly && <button className="btn btn-primary" onClick={save} disabled={saving}>
          {saving ? <Loader2 className="animate-spin" size={18} /> : <Save size={18} />} Save
        </button>}
      </div>
      {design && <div className="bg-white border-b px-5 py-3 flex flex-wrap items-center gap-3">
        <span>Author: {design.author}{design.reviewer && ` · Reviewed by ${design.reviewer}`}</span>
        {design.comment && <span className="text-slate-600">{design.comment}</span>}
        {canEdit && design.status === "draft" && <button className="btn btn-primary" disabled={dirty || saving || !!errors.length} onClick={() => review("submit")}>Submit to Quality</button>}
        {canReview && design.status === "review" && design.author !== user?.id && <>
          <TouchInput className="input" containerClassName="flex-1 min-w-40" value={comment} onValueChange={setComment}
            placeholder="Review comments" aria-label="Review comments" keyboardLabel="Review comments keyboard" maxLength={1000} />
          <button className="btn" disabled={saving || !comment.trim()} onPointerDown={keepTouchInputFocus} onClick={() => review("return")}>Return to author</button>
          <button className="btn btn-primary" disabled={saving || !!errors.length} onPointerDown={keepTouchInputFocus} onClick={() => review("approve")}>Approve revision</button>
        </>}
      </div>}

      <div className="flex-1 min-h-0 flex">
        <div className="flex-1 min-w-0 overflow-auto p-5">
          <fieldset disabled={readOnly} className="min-w-0">
          {tab === "Details" && <DetailsTab recipe={recipe} update={update} isNew={isNew} idTouched={idTouched} setIdTouched={setIdTouched} />}
          {tab === "Windings" && <WindingsTab recipe={recipe} update={update} />}
          {tab === "Relays" && <RelaysTab recipe={recipe} update={update} setRecipe={(r) => { setRecipe(r); setDirty(true); }} />}
          {tab === "Test steps" && <StepsTab recipe={recipe} update={update} steps={steps} onRegenerate={() => regenerate(recipe)} />}
          {tab === "Review" && <ReviewTab recipe={recipe} issues={issues} steps={steps} onSave={save} saving={saving} />}
          </fieldset>
        </div>
        <aside className="w-[42%] max-w-[620px] shrink-0 border-l border-slate-200 bg-white p-3 flex flex-col">
          <div className="label px-2">Live diagram</div>
          <div className="flex-1 min-h-0 flex items-center"><Diagram recipe={recipe} /></div>
        </aside>
      </div>
    </div>
  );
}

type Update = (fn: (d: Recipe) => void, topology?: boolean) => void;

function Section({ title, children, right }: { title: string; children: ReactNode; right?: ReactNode }) {
  return (
    <section className="card p-5 mb-4">
      <div className="flex items-center mb-4">
        <h3 className="text-lg font-bold flex-1">{title}</h3>
        {right}
      </div>
      {children}
    </section>
  );
}

/* ── 1. details ─────────────────────────────────────────────────────────── */

function DetailsTab({ recipe, update, isNew, idTouched, setIdTouched }: {
  recipe: Recipe; update: Update; isNew: boolean; idTouched: boolean; setIdTouched: (v: boolean) => void;
}) {
  const levels = useStore((s) => s.meta?.supply_levels) ?? [115, 230, 300, 400, 500, 600];
  return (
    <>
      <Section title="Transformer">
        <div className="grid grid-cols-2 gap-4">
          <Field label="Name" className="col-span-2">
            <TouchInput className="input" value={recipe.name} autoFocus={isNew} keyboardLabel="Transformer name keyboard"
              onValueChange={(value) => update((d) => { d.name = value; if (isNew && !idTouched) d.transformer_id = slugify(value); })} />
          </Field>
          <Field label="ID (file name)" hint={isNew ? "Lower-case letters, digits, - and _" : "Fixed once saved"}>
            <TouchInput className="input font-mono" value={recipe.transformer_id} disabled={!isNew} keyboardLabel="Transformer ID keyboard"
              onValueChange={(value) => { setIdTouched(true); update((d) => { d.transformer_id = value.toLowerCase(); }); }} />
          </Field>
          <Field label="Type / part number">
            <TouchInput className="input" value={recipe.type} keyboardLabel="Part number keyboard"
              onValueChange={(value) => update((d) => { d.type = value; })} />
          </Field>
          <Field label="Rated power (VA)">
            <NumberInput value={recipe.rated_power_va} onChange={(v) => update((d) => { d.rated_power_va = v; })} />
          </Field>
          <Field label="Frequency (Hz)">
            <NumberInput value={recipe.rated_frequency_hz} onChange={(v) => update((d) => { d.rated_frequency_hz = v; })} />
          </Field>
          <Field label="Notes" className="col-span-2">
            <TouchInput multiline className="input h-20 py-2" value={recipe.notes} keyboardLabel="Notes keyboard"
              onValueChange={(value) => update((d) => { d.notes = value; })} />
          </Field>
        </div>
      </Section>
      <Section title="Test settings">
        <Field label="Input voltage applied to the energized winding">
          <div className="flex flex-wrap gap-2">
            {levels.map((l) => (
              <button key={l} type="button" onClick={() => update((d) => { d.test.supply_level = l; })}
                      className={`btn btn-lg min-w-[96px] ${recipe.test.supply_level === l ? "btn-primary" : ""}`}>
                <Zap size={18} /> {l} V
              </button>
            ))}
          </div>
        </Field>
        <div className="grid grid-cols-3 gap-4 mt-4">
          <Field label="Default tolerance (%)" hint="Used for new test steps">
            <NumberInput value={recipe.test.tolerance_percent} onChange={(v) => update((d) => { d.test.tolerance_percent = v; })} />
          </Field>
          <Field label="Minimum window (V)" hint="Smallest allowed deviation">
            <NumberInput value={recipe.test.minimum_absolute_delta} onChange={(v) => update((d) => { d.test.minimum_absolute_delta = v; })} />
          </Field>
          <Field label="Winding phase check">
            <Toggle checked={recipe.test.phase_check} onChange={(v) => update((d) => { d.test.phase_check = v; })}
                    label={recipe.test.phase_check ? "On" : "Off"} />
          </Field>
        </div>
      </Section>
    </>
  );
}

/* ── 2. windings ────────────────────────────────────────────────────────── */

function WindingsTab({ recipe, update }: { recipe: Recipe; update: Update }) {
  const addWinding = (side: "primary" | "secondary") => update((d) => {
    const prefix = side === "primary" ? "P" : "S";
    const used = new Set([...d.primary, ...d.secondary].map((w) => w.id));
    let n = 1;
    while (used.has(`${prefix}${n}`)) n++;
    d[side].push(newWinding(`${prefix}${n}`, 0, d.primary.length + d.secondary.length));
  }, true);

  return (
    <div className="grid grid-cols-1 2xl:grid-cols-2 gap-4">
      {(["primary", "secondary"] as const).map((side) => (
        <Section key={side} title={side === "primary" ? "Primary windings" : "Secondary windings"}
                 right={<button className="btn btn-sm" onClick={() => addWinding(side)}><Plus size={16} /> Add winding</button>}>
          <div className="space-y-3">
            {recipe[side].map((w, i) => <WindingCard key={i} side={side} index={i} w={w} recipe={recipe} update={update} />)}
            {!recipe[side].length && <p className="text-slate-400 text-sm">No {side} windings.</p>}
          </div>
        </Section>
      ))}
    </div>
  );
}

function WindingCard({ side, index, w, recipe, update }: { side: "primary" | "secondary"; index: number; w: Winding; recipe: Recipe; update: Update }) {
  const energized = recipe.auto_matrix.energize_winding === w.id;
  const edit = (fn: (wd: Winding, d: Recipe) => void) => update((d) => fn(d[side][index], d), true);
  return (
    <div className={`rounded-xl border-2 p-4 ${energized ? "border-amber-400 bg-amber-50/50" : "border-slate-200"}`}>
      <div className="flex items-end gap-3">
        <Field label="Name" className="w-24">
          <TouchInput className="input font-bold" value={w.id} keyboardLabel="Winding name keyboard"
                 onValueChange={(value) => edit((wd, d) => {
                   const v = value.toUpperCase().replace(/[^A-Z0-9_]/g, "");
                   if (d.auto_matrix.energize_winding === wd.id) d.auto_matrix.energize_winding = v;
                   wd.id = v;
                 })} />
        </Field>
        <Field label="Voltage (V)" className="w-32">
          <NumberInput value={w.voltage} onChange={(v) => edit((wd) => { wd.voltage = v; })} />
        </Field>
        <button type="button" onClick={() => edit((_, d) => { d.auto_matrix.energize_winding = w.id; d.auto_matrix.energize_tap_index = null; })}
                className={`btn ${energized ? "bg-amber-500 border-amber-500 text-white hover:bg-amber-500" : ""}`}>
          <Zap size={18} /> {energized ? "Energized" : "Energize this"}
        </button>
        <div className="flex-1" />
        <button className="btn btn-ghost text-fail-600" title="Delete winding"
                onClick={() => update((d) => {
                  d[side].splice(index, 1);
                  if (d.auto_matrix.energize_winding === w.id) d.auto_matrix.energize_winding = null;
                }, true)}>
          <Trash2 size={18} />
        </button>
      </div>

      <div className="mt-3">
        <div className="label">Taps {energized && <span className="normal-case font-medium text-amber-700">(max 4 on the energized winding)</span>}</div>
        <div className="space-y-2">
          {w.taps.map((t, ti) => (
            <div key={ti} className="flex items-center gap-2">
              <TouchInput className="input input-sm" containerClassName="w-32 shrink-0" placeholder="Label"
                aria-label="Tap label" keyboardLabel="Tap label keyboard" value={t.label}
                onValueChange={(value) => edit((wd) => { wd.taps[ti].label = value; })} />
              <div className="w-28 shrink-0">
                <NumberInput className="input input-sm" keyboardLabel="Tap voltage keypad" placeholder="Volts" value={t.voltage}
                  onChange={(v) => edit((wd) => { wd.taps[ti].voltage = v; })} />
              </div>
              <span className="text-xs text-slate-400">V from start</span>
              {energized && (
                <label className="flex items-center gap-1.5 text-xs font-semibold text-amber-700 ml-2">
                  <input type="radio" className="w-4 h-4" checked={recipe.auto_matrix.energize_tap_index === ti}
                         onChange={() => update((d) => { d.auto_matrix.energize_tap_index = ti; }, true)} />
                  supply on this tap
                </label>
              )}
              <div className="flex-1" />
              <button className="btn btn-ghost btn-sm text-fail-600" onClick={() => edit((wd, d) => {
                wd.taps.splice(ti, 1);
                if (energized && d.auto_matrix.energize_tap_index != null && d.auto_matrix.energize_tap_index >= ti) d.auto_matrix.energize_tap_index = null;
              })}><Trash2 size={16} /></button>
            </div>
          ))}
        </div>
        <div className="flex items-center gap-3 mt-2">
          <button className="btn btn-sm" onClick={() => edit((wd) => {
            const t: Tap = { label: `T${wd.taps.length + 1}`, voltage: 0, relay_b: null, pin: null, wire_color: PALETTE[(wd.taps.length + 4) % PALETTE.length] };
            wd.taps.push(t);
          })}><Plus size={16} /> Add tap</button>
          {energized && w.taps.length > 0 && (
            <label className="flex items-center gap-1.5 text-xs font-semibold text-amber-700">
              <input type="radio" className="w-4 h-4" checked={recipe.auto_matrix.energize_tap_index == null}
                     onChange={() => update((d) => { d.auto_matrix.energize_tap_index = null; }, true)} />
              supply across the full winding
            </label>
          )}
        </div>
      </div>
    </div>
  );
}

/* ── 3. relays & colours ────────────────────────────────────────────────── */

interface NodeRow { key: string; winding: string; label: string; group: "A1" | "A2" | "B" | "EN"; relay: number | null; color: string;
  setRelay: (d: Recipe, v: number | null) => void; setColor: (d: Recipe, c: string) => void }

function nodeRows(recipe: Recipe): NodeRow[] {
  const rows: NodeRow[] = [];
  const ew = recipe.auto_matrix.energize_winding;
  (["primary", "secondary"] as const).forEach((side) => recipe[side].forEach((w, wi) => {
    const en = w.id === ew;
    const W = (d: Recipe) => d[side][wi];
    rows.push({ key: `${w.id}-s`, winding: w.id, label: "Start", group: en ? "EN" : "A1", relay: en ? null : w.relay_a, color: w.wire_color_start,
      setRelay: (d, v) => { W(d).relay_a = v; W(d).start_pin = v; }, setColor: (d, c) => { W(d).wire_color_start = c; } });
    rows.push({ key: `${w.id}-e`, winding: w.id, label: "End", group: en ? "EN" : "A2", relay: en ? null : w.relay_b, color: w.wire_color_end,
      setRelay: (d, v) => { W(d).relay_b = v; W(d).end_pin = v; }, setColor: (d, c) => { W(d).wire_color_end = c; } });
    w.taps.forEach((t, ti) => rows.push({ key: `${w.id}-t${ti}`, winding: w.id, label: `Tap ${t.label || ti + 1}`, group: en ? "B" : "A2",
      relay: t.relay_b, color: t.wire_color,
      setRelay: (d, v) => { W(d).taps[ti].relay_b = v; W(d).taps[ti].pin = v; }, setColor: (d, c) => { W(d).taps[ti].wire_color = c; } }));
  }));
  return rows;
}

const RANGES: Record<string, [number, number]> = { A1: [1, 16], A2: [17, 32], B: [37, 40] };
const GROUP_TEXT: Record<string, string> = { A1: "Start · 1–16", A2: "End/tap · 17–32", B: "Primary tap · 37–40", EN: "Mains (not switched)" };

function RelaysTab({ recipe, update, setRecipe }: { recipe: Recipe; update: Update; setRecipe: (r: Recipe) => void }) {
  const rows = nodeRows(recipe);
  const used = new Map<number, string>();
  rows.forEach((r) => r.relay != null && used.set(r.relay, `${r.winding} ${r.label}`));

  const autoAssign = async () => {
    try {
      setRecipe(await api.post<Recipe>("/api/recipes-tools/auto-assign", recipe));
      useStore.getState().toast("Relays and wire numbers assigned", "success");
    } catch (e) { reportError(e); }
  };

  return (
    <Section title="Relays & wire colours"
             right={<button className="btn btn-primary" onClick={autoAssign}><Wand2 size={18} /> Auto-assign relays</button>}>
      <p className="text-sm text-slate-500 mb-4">
        The wire number on each lead is its relay number. Auto-assign numbers every node in order; you can then change any of them.
      </p>
      <table className="grid-table">
        <thead><tr><th>Winding</th><th>Node</th><th>Relay group</th><th className="w-56">Relay / wire no.</th><th>Wire colour</th></tr></thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.key}>
              <td className="font-bold">{r.winding}</td>
              <td>{r.label}</td>
              <td className="text-slate-500 text-xs">{GROUP_TEXT[r.group]}</td>
              <td>
                {r.group === "EN" ? (
                  <span className="chip bg-amber-100 text-amber-800">{r.label === "Start" ? "L" : "N"}</span>
                ) : (
                  <select className="input input-sm" value={r.relay ?? ""}
                          onChange={(e) => update((d) => r.setRelay(d, e.target.value ? Number(e.target.value) : null))}>
                    <option value="">— none —</option>
                    {Array.from({ length: RANGES[r.group][1] - RANGES[r.group][0] + 1 }, (_, k) => RANGES[r.group][0] + k).map((n) => {
                      const by = used.get(n);
                      return <option key={n} value={n} disabled={!!by && n !== r.relay}>{n}{by && n !== r.relay ? ` (${by})` : ""}</option>;
                    })}
                  </select>
                )}
              </td>
              <td><ColorPicker value={r.color} onChange={(c) => update((d) => r.setColor(d, c))} /></td>
            </tr>
          ))}
        </tbody>
      </table>
    </Section>
  );
}

// Same list as WIRE_COLORS in backend/dtect/domain/recipe.py; used until /api/meta has loaded.
const FALLBACK_WIRE_COLORS: Record<string, string> = {
  Black: "#1a1a1a", Brown: "#7c4a1e", Red: "#dc2626", Orange: "#ea580c", Yellow: "#eab308", Green: "#16a34a",
  Blue: "#2563eb", Violet: "#7c3aed", Grey: "#6b7280", "Y/G": "#65a30d", White: "#ffffff", Clear: "#cbd5e1",
};

function ColorPicker({ value, onChange }: { value: string; onChange: (c: string) => void }) {
  const loaded = useStore((s) => s.meta?.wire_colors);
  const colors = loaded && Object.keys(loaded).length ? loaded : FALLBACK_WIRE_COLORS;
  // Popup position (fixed, viewport coords) — null = closed.
  const [pos, setPos] = useState<{ left: number; top: number } | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const popup = useRef<HTMLDivElement>(null);
  const name = Object.entries(colors).find(([, h]) => h.toLowerCase() === value?.toLowerCase())?.[0] ?? value;

  const toggle = () => {
    if (pos || !button.current) { setPos(null); return; }
    // The table sits in a scrolling panel; a popup inside it gets cut off on the lower
    // rows. Float it over the page instead, right-aligned to the button, opening upwards
    // when there is not enough room below.
    const r = button.current.getBoundingClientRect();
    const W = 288, H = 4 * 44 + 16, gap = 4;
    const left = Math.max(8, Math.min(r.right - W, window.innerWidth - W - 8));
    const top = r.bottom + gap + H <= window.innerHeight - 8 ? r.bottom + gap : Math.max(8, r.top - gap - H);
    setPos({ left, top });
  };

  // Close on a click outside, Esc, scrolling or resizing (only one picker open at a time).
  useEffect(() => {
    if (!pos) return;
    const inside = (t: EventTarget | null) =>
      !!t && (button.current?.contains(t as Node) || popup.current?.contains(t as Node));
    const onDown = (e: PointerEvent) => { if (!inside(e.target)) setPos(null); };
    const onKey = (e: KeyboardEvent) => { if (e.key === "Escape") setPos(null); };
    const onMove = (e: Event) => { if (!inside(e.target)) setPos(null); };
    document.addEventListener("pointerdown", onDown);
    document.addEventListener("keydown", onKey);
    window.addEventListener("scroll", onMove, true);
    window.addEventListener("resize", onMove);
    return () => {
      document.removeEventListener("pointerdown", onDown);
      document.removeEventListener("keydown", onKey);
      window.removeEventListener("scroll", onMove, true);
      window.removeEventListener("resize", onMove);
    };
  }, [pos]);

  return (
    <>
      <button ref={button} type="button" className="btn btn-sm w-36 justify-start" onClick={toggle}>
        <span className="w-5 h-5 rounded-full border border-slate-400 shrink-0" style={{ background: value }} /> {name}
      </button>
      {pos && createPortal(
        <div ref={popup} style={{ position: "fixed", left: pos.left, top: pos.top, width: 288 }}
             className="z-50 card p-2 grid grid-cols-3 gap-1 shadow-xl">
          {Object.entries(colors).map(([n, hex]) => (
            <button key={n} type="button" className={`flex items-center gap-2 px-2 py-2 rounded-lg text-sm hover:bg-slate-100 ${hex.toLowerCase() === value?.toLowerCase() ? "bg-brand-50 font-bold" : ""}`}
                    onClick={() => { onChange(hex); setPos(null); }}>
              <span className="w-5 h-5 rounded-full border border-slate-400 shrink-0" style={{ background: hex }} /> {n}
            </button>
          ))}
        </div>,
        document.body,
      )}
    </>
  );
}

/* ── 4. test steps ──────────────────────────────────────────────────────── */

function StepsTab({ recipe, update, steps, onRegenerate }: { recipe: Recipe; update: Update; steps: Step[]; onRegenerate: () => void }) {
  const byRule = useMemo(() => new Map(steps.map((s) => [s.rule_id, s])), [steps]);
  const enabled = recipe.ratio_rules.filter((r) => r.enabled).length;
  return (
    <Section title={`Test steps · ${enabled} of ${recipe.ratio_rules.length} enabled`}
             right={<button className="btn" onClick={onRegenerate}><RefreshCw size={18} /> Regenerate</button>}>
      <p className="text-sm text-slate-500 mb-4">
        Steps are generated from the windings: the energized winding's taps first, then every other winding and tap.
        Expected voltages scale with the measured input voltage (V1). On/off and tolerance changes are kept when steps are
        regenerated; nominal voltages are taken from the Windings page again.
      </p>
      {!recipe.ratio_rules.length ? (
        <div className="text-center py-10">
          <ListChecks size={48} className="mx-auto text-slate-300 mb-3" />
          <button className="btn btn-primary btn-lg" onClick={onRegenerate}><Wand2 /> Generate test steps</button>
        </div>
      ) : (
        <table className="grid-table">
          <thead><tr><th className="w-14">On</th><th>Measurement</th><th className="w-28">Nominal V</th><th className="w-24">Tol. %</th><th className="w-24">Min Δ V</th><th>Relays</th></tr></thead>
          <tbody>
            {recipe.ratio_rules.map((rule, i) => {
              const s = byRule.get(rule.id);
              return (
                <tr key={rule.id} className={rule.enabled ? "" : "opacity-50"}>
                  <td><input type="checkbox" className="w-6 h-6 accent-brand-500" checked={rule.enabled}
                             onChange={(e) => update((d) => { d.ratio_rules[i].enabled = e.target.checked; })} /></td>
                  <td>
                    <div className="font-semibold">{rule._label || `${rule.measurement_segment.node_a} → ${rule.measurement_segment.node_b}`}</div>
                    {s?.phase_check && <span className="text-xs text-brand-600 font-semibold">+ phase check</span>}
                  </td>
                  <td><NumberInput className="input input-sm" value={rule.measurement_segment.nominal_voltage}
                                   onChange={(v) => update((d) => { d.ratio_rules[i].measurement_segment.nominal_voltage = v; })} /></td>
                  <td><NumberInput className="input input-sm" value={rule.tolerance_percent}
                                   onChange={(v) => update((d) => { d.ratio_rules[i].tolerance_percent = v; })} /></td>
                  <td><NumberInput className="input input-sm" value={rule.minimum_absolute_delta}
                                   onChange={(v) => update((d) => { d.ratio_rules[i].minimum_absolute_delta = v; })} /></td>
                  <td className="text-xs">
                    {s?.route ? <span className="font-mono">{s.route.relays.join(" · ")}</span>
                      : rule.enabled ? <span className="text-fail-600">{s?.route_error ?? "…"}</span> : "—"}
                  </td>
                </tr>
              );
            })}
          </tbody>
        </table>
      )}
    </Section>
  );
}

/* ── 5. review ──────────────────────────────────────────────────────────── */

function ReviewTab({ recipe, issues, steps, onSave, saving }: { recipe: Recipe; issues: Issue[]; steps: Step[]; onSave: () => void; saving: boolean }) {
  const ew = recipe.auto_matrix.energize_winding;
  const errors = issues.filter((i) => i.level === "error").length;
  return (
    <>
      <Section title="Summary">
        <dl className="grid grid-cols-2 gap-x-6 gap-y-2 text-sm">
          <dt className="text-slate-500">Name</dt><dd className="font-semibold">{recipe.name || "—"}</dd>
          <dt className="text-slate-500">Input voltage</dt><dd className="font-semibold">{recipe.test.supply_level} V</dd>
          <dt className="text-slate-500">Energized winding</dt>
          <dd className="font-semibold">{ew ?? "—"}{recipe.auto_matrix.energize_tap_index != null && ` (tap ${recipe.auto_matrix.energize_tap_index + 1})`}</dd>
          <dt className="text-slate-500">Windings</dt><dd className="font-semibold">{recipe.primary.length} primary · {recipe.secondary.length} secondary</dd>
          <dt className="text-slate-500">Test steps</dt><dd className="font-semibold">{steps.length}</dd>
        </dl>
      </Section>
      <Section title={errors ? `${errors} problem(s) to fix before testing` : "Checks"}>
        <IssueList issues={issues} />
      </Section>
      <button className="btn btn-primary btn-lg w-full" onClick={onSave} disabled={saving}>
        {saving ? <Loader2 className="animate-spin" /> : <Save />} Save transformer
      </button>
    </>
  );
}
