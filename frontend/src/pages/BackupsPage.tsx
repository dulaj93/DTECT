import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { DatabaseBackup, Download, HardDrive, RotateCcw, Upload } from "lucide-react";
import { api, reportError } from "../api";
import TouchInput, { keepTouchInputFocus } from "../components/TouchInput";
import { Modal } from "../components/ui";
import { useStore } from "../store";

interface Copy { name: string; size: number; at: number }
interface BackupStatus {
  can_restore: boolean;
  mount: string;
  mounted: boolean;
  daily: { at: string; error: string | null } | null;
  external: Copy[];
  recovery: Copy[];
}
type Location = "external" | "recovery";
type Restore = { file: File } | { name: string; location: Location };

const base = "/api/backups";
const emptyDestination = { host: "", share: "", domain: "", username: "", password: "" };
type Destination = Omit<typeof emptyDestination, "password">;
const destinationFields = [
  { key: "host", label: "Windows hostname or IP", max: 253 },
  { key: "share", label: "Share name", max: 80 },
  { key: "domain", label: "Domain (optional)", max: 255 },
  { key: "username", label: "Windows username", max: 255 },
  { key: "password", label: "Windows password", max: 1024 },
] as const;

function WindowsDestination({ onSave }: { onSave: () => Promise<void> }) {
  const toast = useStore((s) => s.toast);
  const [fields, setFields] = useState(emptyDestination);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    api.get<Destination | null>(base + "/destination")
      .then((destination) => { if (destination) setFields({ ...destination, password: "" }); })
      .catch((e: Error) => setError(e.message))
      .finally(() => setLoading(false));
  }, []);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (saving) return;
    setSaving(true);
    setError("");
    try {
      const destination = await api.put<Destination>(base + "/destination", fields);
      setFields({ ...destination, password: "" });
      toast("Windows backup destination verified and saved", "success");
      await onSave();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Could not save the Windows backup destination.");
    } finally {
      setSaving(false);
    }
  };

  return <form className="card space-y-3 p-5" onSubmit={submit}>
    <h2 className="text-lg font-semibold">Windows backup destination</h2>
    <p>Enter the Windows share and an account with read and write access. D-TECT saves backups in a D-TECT subfolder.</p>
    <div className="grid gap-3 sm:grid-cols-2">
      {destinationFields.map(({ key, label, max }) => <div key={key} className="space-y-1">
        <label htmlFor={`backup-${key}`} className="block font-medium">{label}</label>
        <TouchInput id={`backup-${key}`} className="input w-full" value={fields[key]} keyboardLabel={label}
          type={key === "password" ? "password" : "text"}
          autoComplete={key === "password" ? "new-password" : "off"}
          autoCapitalize="none" spellCheck={false} maxLength={max}
          required={key !== "domain"} disabled={loading || saving}
          onValueChange={(value) => setFields((current) => ({ ...current, [key]: value }))} />
      </div>)}
    </div>
    <p className="text-sm text-slate-600">For a local Windows account, enter the Windows computer name as the domain.</p>
    {error && <p role="alert" className="text-fail-600">{error}</p>}
    <button className="btn btn-primary" disabled={loading || saving} onPointerDown={keepTouchInputFocus}>
      {saving ? "Verifying…" : "Verify and save destination"}
    </button>
  </form>;
}

export default function BackupsPage() {
  const toast = useStore((s) => s.toast);
  const role = useStore((s) => s.user?.role);
  const superadmin = role === "superadmin";
  const admin = role === "admin" || superadmin;
  const running = useStore((s) => s.run?.state === "running" || s.run?.state === "confirm");
  const [status, setStatus] = useState<BackupStatus>();
  const [ready, setReady] = useState<Restore>();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const load = () => api.get<BackupStatus>(base).then(setStatus).catch(reportError);
  useEffect(() => { load(); }, []);

  const save = async () => {
    setBusy(true);
    try {
      const result = await api.post<{ name: string }>(base + "/save");
      toast(`Saved ${result.name} to backup storage`, "success");
      await load();
    } catch (e) { reportError(e); } finally { setBusy(false); }
  };

  const choose = (restore: Restore) => {
    setError("");
    setReady(restore);
  };

  const remove = async (location: Location, name: string) => {
    if (!window.confirm(`Permanently delete backup ${name}?`)) return;
    setBusy(true);
    try {
      await api.del(`${base}/files/${location}/${encodeURIComponent(name)}`);
      await load();
    } catch (e) { reportError(e); } finally { setBusy(false); }
  };

  const restore = async () => {
    if (!ready || busy) return;
    setBusy(true);
    setError("");
    try {
      if ("file" in ready) {
        const response = await fetch(base + "/restore?confirm=replace", {
          method: "POST",
          headers: { "Content-Type": "application/octet-stream" },
          body: ready.file,
        });
        const data = await response.json();
        if (!response.ok) throw new Error(data.detail || "Restore failed.");
      } else {
        await api.post(`${base}/restore/${ready.location}/${encodeURIComponent(ready.name)}?confirm=replace`);
      }
      window.location.replace("/?restored=1");
    } catch (e) {
      setError(e instanceof Error ? e.message : "Restore failed.");
    } finally { setBusy(false); }
  };

  const list = (copies: Copy[], location: Location) => copies.length ? (
    <div className="overflow-x-auto">
      <table className="grid-table">
        <thead><tr><th>File</th><th>Created</th><th>Size</th><th /></tr></thead>
        <tbody>{copies.map((copy) => <tr key={copy.name}>
          <td className="font-mono text-xs">{copy.name}</td>
          <td>{new Date(copy.at * 1000).toLocaleString()}</td>
          <td>{Math.max(1, Math.ceil(copy.size / 1024)).toLocaleString()} KB</td>
          <td><div className="flex justify-end gap-2">
            <a className="btn btn-sm" href={`${base}/files/${location}/${encodeURIComponent(copy.name)}`}>
              <Download size={16} /> Download
            </a>
            {status?.can_restore && <button className="btn btn-sm" disabled={running || busy}
              onClick={() => choose({ name: copy.name, location })}><RotateCcw size={15} /> Restore</button>}
            {superadmin && <button className="btn btn-sm btn-danger" disabled={busy} onClick={() => remove(location, copy.name)}>Delete</button>}
          </div></td>
        </tr>)}</tbody>
      </table>
    </div>
  ) : <p className="p-4 text-slate-600">No copies available.</p>;

  return <div className="mx-auto max-w-6xl space-y-4 p-5">
    <h1 className="text-2xl font-bold">Backup &amp; Restore</h1>
    <section className="card p-5 space-y-3">
      <h2 className="flex items-center gap-2 text-lg font-semibold"><HardDrive size={20} /> Daily backups</h2>
      {status && <>
        <p><span className="font-medium">{status.mounted ? "Storage connected" : "Storage unavailable"}</span>
          <span className="ml-3 font-mono text-sm">{status.mount}</span></p>
        <p className={status.daily?.error ? "text-fail-600" : "text-slate-600"}>
          {status.daily?.error ? `Last check failed. ${status.daily.error}` : status.daily
            ? `Last successful check ${new Date(status.daily.at).toLocaleString()}`
            : "The daily backup job has yet to report a check."}
        </p>
      </>}
      <div className="flex flex-wrap gap-2">
        <button className="btn btn-primary" disabled={!status?.mounted || busy} onClick={save}>
          <DatabaseBackup size={18} /> Save backup now
        </button>
        <a className="btn" href={base + "/download"}><Download size={18} /> Download current backup</a>
        <button className="btn" onClick={load} disabled={busy}>Refresh</button>
      </div>
    </section>
    {admin && <WindowsDestination onSave={load} />}
    <section className="card overflow-hidden">
      <h2 className="p-4 text-lg font-semibold">Saved backups</h2>
      {status && list(status.external, "external")}
    </section>
    {status?.can_restore && <section className="card p-5 space-y-3">
      <h2 className="text-lg font-semibold">Restore from a file</h2>
      <p>Restore replaces the current designs, results, and user accounts. Finish any pending test first.</p>
      <label className="inline-flex items-center gap-3">
        <Upload size={18} />
        <input type="file" aria-label="Choose D-TECT backup" accept=".sqlite3" disabled={running || busy}
          onChange={(e) => {
            const file = e.target.files?.[0];
            if (file) choose({ file });
            e.target.value = "";
          }} />
      </label>
    </section>}
    {!!status?.recovery.length && <section className="card overflow-hidden">
      <h2 className="p-4 text-lg font-semibold">Copies saved before a restore</h2>
      {list(status.recovery, "recovery")}
    </section>}
    {ready && <Modal title="Replace current D-TECT data?" onClose={busy ? undefined : () => setReady(undefined)}>
      <p className="break-all font-medium">{"file" in ready ? ready.file.name : ready.name}</p>
      <p className="my-4">D-TECT will save a recovery copy first. After the restore, everyone must sign in again.
        {superadmin && " Your superadmin password stays the same."}</p>
      {error && <p role="alert" className="mb-4 text-fail-600">{error}</p>}
      <button className="btn btn-danger" disabled={busy || running} onClick={restore}>
        {busy ? "Restoring…" : "Restore and replace data"}
      </button>
    </Modal>}
  </div>;
}
