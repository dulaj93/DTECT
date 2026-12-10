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
  const user = useStore((s) => s.user);
  const supervisor = user?.role === "supervisor";
  const superadmin = user?.role === "superadmin";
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
  const loadAudit = () => api.get<Audit[]>("/api/audit").then(setAudit).catch(reportError);
  useEffect(() => {
    if (auditOnly) loadAudit();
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
    const canonical = (value: string) => value.replace(/^t([0-9]{1,5})$/, (_, digits: string) => `t${digits.padStart(5, "0")}`);
    if (!selected && accounts.some((entry) => canonical(entry.id) === canonical(account))) {
      return reportError(new Error("That account already exists"));
    }
    setBusy(true);
    try {
      const saved = await api.put<{ id: string }>(`/api/accounts/${encodeURIComponent(account)}`, {
        role: supervisor ? "operator" : role, active, password: password || null,
      });
      toast(password ? "Temporary password saved. The user will change it at sign-in." : "Account updated", "success");
      setPassword("");
      setId(saved.id);
      setSelected(saved.id);
      await load();
    } catch (e) { reportError(e); } finally { setBusy(false); }
  };

  const remove = async () => {
    if (!window.confirm(`Permanently delete account ${selected}? Historical results will keep the recorded account ID.`)) return;
    setBusy(true);
    try {
      await api.del(`/api/accounts/${encodeURIComponent(selected)}`);
      select();
      await load();
    } catch (e) { reportError(e); } finally { setBusy(false); }
  };
  const removeAuditEntry = async (number: number) => {
    if (!window.confirm(`Permanently delete audit entry ${number}? This deletion will be recorded.`)) return;
    setBusy(true);
    try {
      await api.del(`/api/audit/${number}`);
      await loadAudit();
    } catch (e) { reportError(e); } finally { setBusy(false); }
  };

  if (auditOnly) return <section className="p-5 max-w-5xl mx-auto">
    <h1 className="text-2xl font-bold mb-4">Audit history</h1>
    <div className="card overflow-auto"><table className="grid-table">
      <thead><tr><th>Time</th><th>Account</th><th>Action</th><th>Target</th>{superadmin && <th />}</tr></thead>
      <tbody>{audit.map((row) => <tr key={row.number}><td>{new Date(row.at * 1000).toLocaleString()}</td>
        <td>{row.actor}</td><td>{row.action}</td><td>{row.target}</td>
        {superadmin && <td><button className="btn btn-sm btn-danger" disabled={busy} onClick={() => removeAuditEntry(row.number)}>Delete</button></td>}
      </tr>)}</tbody>
    </table></div>
  </section>;

  return <section className="p-5 max-w-5xl mx-auto">
    <h1 className="text-2xl font-bold mb-4">{supervisor ? "Operator accounts" : "Accounts"}</h1>
    <div className="grid grid-cols-2 gap-5">
      <div className="card p-4 space-y-2">
        <button className="btn" disabled={busy} onClick={() => select()}>{supervisor ? "New operator" : "New account"}</button>
        {accounts.map((account) => <button key={account.id} className="btn w-full justify-between"
          disabled={busy || account.id === user?.id || account.role === "superadmin"} onClick={() => select(account)}>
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
            {selected ? "Temporary password (optional)" : "Temporary password"}
          </label>
          <TouchInput id="manage-account-password" keyboardLabel="Temporary password keyboard" className="input"
            type="password" autoComplete="new-password" minLength={PASSWORD_MIN} maxLength={PASSWORD_MAX}
            disabled={busy} required={!selected} value={password} onValueChange={setPassword} />
          <p className="mt-1 text-sm text-slate-600">Use at least {PASSWORD_MIN} characters. The user chooses their own password after signing in.</p>
        </div>
        <label className="flex gap-2"><input type="checkbox" checked={active} disabled={!selected || busy}
          onChange={(e) => setActive(e.target.checked)} /> Active account</label>
        <div className="flex gap-2">
          <button className="btn btn-primary" disabled={busy || ((!selected || !!password) && password.length < PASSWORD_MIN)}
            onPointerDown={keepTouchInputFocus}>Save account</button>
          {superadmin && selected && <button type="button" className="btn btn-danger" disabled={busy} onClick={remove}>Delete account</button>}
        </div>
      </form>
    </div>
  </section>;
}
