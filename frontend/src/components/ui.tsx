import { ReactNode, useEffect, useState } from "react";
import { AlertTriangle, CheckCircle2, Delete, Info, X, XCircle } from "lucide-react";
import { useStore } from "../store";

export function Field({ label, children, hint, className = "" }: { label: string; children: ReactNode; hint?: string; className?: string }) {
  return (
    <label className={`block ${className}`}>
      <span className="label">{label}</span>
      {children}
      {hint && <span className="block text-xs text-slate-400 mt-1">{hint}</span>}
    </label>
  );
}

export function NumberInput({ value, onChange, step = "any", className = "input", ...rest }: {
  value: number | null | undefined;
  onChange: (v: number) => void;
  step?: string;
  className?: string;
  min?: number;
  max?: number;
  disabled?: boolean;
  placeholder?: string;
}) {
  // Keep the raw text while typing so "0." or "" don't jump around.
  const [text, setText] = useState(value == null ? "" : String(value));
  useEffect(() => {
    if (Number(text) !== value) setText(value == null ? "" : String(value));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [value]);
  return (
    <input
      type="number"
      inputMode="decimal"
      step={step}
      className={className}
      value={text}
      onChange={(e) => {
        setText(e.target.value);
        const n = parseFloat(e.target.value);
        onChange(Number.isFinite(n) ? n : 0);
      }}
      {...rest}
    />
  );
}

export function Toggle({ checked, onChange, label }: { checked: boolean; onChange: (v: boolean) => void; label?: string }) {
  return (
    <button type="button" onClick={() => onChange(!checked)} className="inline-flex items-center gap-3 h-11">
      <span className={`relative w-12 h-7 rounded-full transition ${checked ? "bg-brand-500" : "bg-slate-300"}`}>
        <span className={`absolute top-1 w-5 h-5 rounded-full bg-white shadow transition-all ${checked ? "left-6" : "left-1"}`} />
      </span>
      {label && <span className="font-medium text-slate-700">{label}</span>}
    </button>
  );
}

export function Modal({ title, children, onClose, wide = false }: { title: ReactNode; children: ReactNode; onClose?: () => void; wide?: boolean }) {
  return (
    <div className="fixed inset-0 z-40 bg-slate-900/50 flex items-center justify-center p-6" onClick={onClose}>
      <div className={`card w-full ${wide ? "max-w-5xl" : "max-w-lg"} max-h-full flex flex-col shadow-2xl`} onClick={(e) => e.stopPropagation()}>
        <div className="flex items-center justify-between px-6 pt-5 pb-3">
          <h2 className="text-xl font-bold">{title}</h2>
          {onClose && (
            <button className="btn btn-ghost btn-sm" onClick={onClose} aria-label="Close">
              <X size={20} />
            </button>
          )}
        </div>
        <div className="px-6 pb-6 overflow-auto">{children}</div>
      </div>
    </div>
  );
}

export function Toasts() {
  const toasts = useStore((s) => s.toasts);
  const dismiss = useStore((s) => s.dismiss);
  return (
    <div className="fixed bottom-4 right-4 z-50 flex flex-col gap-2 max-w-md">
      {toasts.map((t) => {
        const Icon = t.kind === "error" ? XCircle : t.kind === "success" ? CheckCircle2 : Info;
        const color = t.kind === "error" ? "bg-fail-600" : t.kind === "success" ? "bg-pass-600" : "bg-slate-800";
        return (
          <button key={t.id} onClick={() => dismiss(t.id)} className={`${color} text-white rounded-xl shadow-lg px-4 py-3 flex items-start gap-3 text-left`}>
            <Icon size={20} className="shrink-0 mt-0.5" />
            <span className="font-medium">{t.text}</span>
          </button>
        );
      })}
    </div>
  );
}

export function IssueList({ issues }: { issues: { level: string; message: string }[] }) {
  if (!issues.length) return <p className="text-pass-700 font-medium flex items-center gap-2"><CheckCircle2 size={18} /> No problems found.</p>;
  return (
    <ul className="space-y-1.5">
      {issues.map((i, n) => (
        <li key={n} className={`flex items-start gap-2 text-sm ${i.level === "error" ? "text-fail-700" : "text-amber-700"}`}>
          {i.level === "error" ? <XCircle size={16} className="mt-0.5 shrink-0" /> : <AlertTriangle size={16} className="mt-0.5 shrink-0" />}
          {i.message}
        </li>
      ))}
    </ul>
  );
}

/** Big touch keypad for the service PIN. */
export function PinPad({ onSubmit, error }: { onSubmit: (pin: string) => void; error?: string }) {
  const [pin, setPin] = useState("");
  const press = (k: string) => {
    if (k === "del") setPin((p) => p.slice(0, -1));
    else if (k === "ok") {
      onSubmit(pin);
      setPin("");
    } else if (pin.length < 8) setPin((p) => p + k);
  };
  return (
    <div className="w-72 mx-auto">
      <div className="h-14 mb-4 rounded-xl bg-slate-100 flex items-center justify-center text-3xl tracking-[0.5em] font-bold">
        {"•".repeat(pin.length) || <span className="text-base tracking-normal font-medium text-slate-400">Enter PIN</span>}
      </div>
      {error && <p className="text-center text-fail-600 font-medium mb-3">{error}</p>}
      <div className="grid grid-cols-3 gap-3">
        {["1", "2", "3", "4", "5", "6", "7", "8", "9", "del", "0", "ok"].map((k) => (
          <button key={k} onClick={() => press(k)} className={`btn btn-lg text-2xl ${k === "ok" ? "btn-primary" : ""}`}>
            {k === "del" ? <Delete /> : k === "ok" ? "OK" : k}
          </button>
        ))}
      </div>
    </div>
  );
}

export function Empty({ icon, title, children }: { icon: ReactNode; title: string; children?: ReactNode }) {
  return (
    <div className="flex flex-col items-center justify-center text-center py-16 text-slate-500">
      <div className="text-slate-300 mb-3">{icon}</div>
      <p className="text-lg font-semibold text-slate-600">{title}</p>
      {children && <div className="mt-2 max-w-md">{children}</div>}
    </div>
  );
}

export function fmtV(v: number | null | undefined, digits?: number) {
  if (v == null || !Number.isFinite(v)) return "—";
  const d = digits ?? (Math.abs(v) < 10 ? 3 : Math.abs(v) < 100 ? 2 : 1);
  return `${v.toFixed(d)} V`;
}
