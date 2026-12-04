import { FormEvent, useEffect, useState } from "react";
import { api, reportError } from "../api";
import TouchInput, { keepTouchInputFocus } from "../components/TouchInput";
import { useStore } from "../store";
import { PASSWORD_MAX, PASSWORD_MIN } from "../types";
import type { Role } from "../types";

interface Account { id: string; role: Role; active: number; password_change_required: number }
interface Audit { number: number; at: number; actor: string; action: string; target: string }

const roles: Role[] = ["operator", "supervisor", "engineer", "quality", "maintenance", "admin"];

export default function AccountsPage({ auditOnly = false }) {
  const supervisor = useStore((s) => s.user?.role === "supervisor");
  const toast = useStore((s) => s.toast);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [audit, setAudit] = useState<Audit[]>([]);
  const [selected, setSelected] = useState("");
  const [id, setId] = useState("");
  const [role, setRole] = useState<Role>("operator");
  const [active, setActive] = useState(true);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const load = () => api.get<Account[]>("/api/accounts").then(setAccounts).catch(reportError);
  useEffect(() => {
    if (auditOnly) api.get<Audit[]>("/api/audit").then(setAudit).catch(reportError);
    else load();
  }, [auditOnly]);

  const select = (account?: Account) => {
    setSelected(account?.id ?? "");
    setId(account?.id ?? "");
    setRole(account?.role ?? "operator");
    setActive(account ? Boolean(account.active) : true);
    setPassword("");
  };

  const save = async (event: FormEvent) => {
    event.preventDefault();
    const account = id.trim().toLowerCase();
    if (!selected && accounts.some((entry) => entry.id === account)) return reportError(new Error("That account already exists"));
    setBusy(true);
    try {
      await api.put(`/api/accounts/${encodeURIComponent(account)}`, {
        role: supervisor ? "operator" : role, active, password: password || null,
      });
      toast(password ? "Temporary password saved. The user will change it at sign-in." : "Account updated", "success");
      setPassword("");
      setSelected(account);
      await load();
    } catch (e) { reportError(e); } finally { setBusy(false); }
  };

  if (auditOnly) return <section className="p-5 max-w-5xl mx-auto">
    <h1 className="text-2xl font-bold mb-4">Audit history</h1>
    <div className="card overflow-auto"><table className="grid-table">
      <thead><tr><th>Time</th><th>Account</th><th>Action</th><th>Target</th></tr></thead>
      <tbody>{audit.map((row) => <tr key={row.number}><td>{new Date(row.at * 1000).toLocaleString()}</td>
        <td>{row.actor}</td><td>{row.action}</td><td>{row.target}</td></tr>)}</tbody>
    </table></div>
  </section>;

  return <section className="p-5 max-w-5xl mx-auto">
    <h1 className="text-2xl font-bold mb-4">{supervisor ? "Operator accounts" : "Accounts"}</h1>
    <div className="grid grid-cols-2 gap-5">
      <div className="card p-4 space-y-2">
        <button className="btn" disabled={busy} onClick={() => select()}>{supervisor ? "New operator" : "New account"}</button>
        {accounts.map((account) => <button key={account.id} className="btn w-full justify-between" disabled={busy} onClick={() => select(account)}>
          <span>{account.id}</span><span className="capitalize">{account.role}{!account.active && " · Disabled"}
            {!!account.password_change_required && " · Password setup pending"}</span>
        </button>)}
      </div>
      <form className="card p-4 space-y-3" onSubmit={save}>
        <div>
          <label htmlFor="manage-account-id" className="label">Account ID</label>
          <TouchInput id="manage-account-id" keyboardLabel="Account ID keyboard" className="input" required
            value={id} disabled={!!selected || busy} maxLength={40} onValueChange={setId} autoComplete="off" />
        </div>
        {!supervisor && <label className="block"><span className="label">Role</span><select className="input capitalize" value={role} disabled={busy} onChange={(e) => setRole(e.target.value as Role)}>
          {roles.map((value) => <option key={value}>{value}</option>)}
        </select></label>}
        <div>
          <label htmlFor="manage-account-password" className="label">
            {selected && !supervisor ? "Temporary password (optional)" : "Temporary password"}
          </label>
          <TouchInput id="manage-account-password" keyboardLabel="Temporary password keyboard" className="input"
            type="password" autoComplete="new-password" minLength={PASSWORD_MIN} maxLength={PASSWORD_MAX}
            disabled={busy} required={!selected || supervisor} value={password} onValueChange={setPassword} />
          <p className="mt-1 text-sm text-slate-600">Use at least {PASSWORD_MIN} characters. The user chooses their own password after signing in.</p>
        </div>
        {!supervisor && <label className="flex gap-2"><input type="checkbox" checked={active} disabled={!selected || busy}
          onChange={(e) => setActive(e.target.checked)} /> Active account</label>}
        <button className="btn btn-primary" disabled={busy || ((supervisor || !selected || !!password) && password.length < PASSWORD_MIN)}
          onPointerDown={keepTouchInputFocus}>{supervisor && selected ? "Reset password" : "Save account"}</button>
      </form>
    </div>
  </section>;
}
