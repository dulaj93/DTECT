import { useState } from "react";
import type { FormEvent } from "react";
import { api } from "../api";
import { PASSWORD_MAX, PASSWORD_MIN } from "../types";
import type { User } from "../types";
import TouchInput, { keepTouchInputFocus } from "./TouchInput";

export default function PasswordChange({ onChanged, temporary = false }: {
  onChanged: (user: User) => void;
  temporary?: boolean;
}) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const fields = [
    { id: "current-password", label: temporary ? "Temporary password" : "Current password", value: current, set: setCurrent },
    { id: "new-password", label: "New password", value: next, set: setNext },
    { id: "repeat-password", label: "Repeat new password", value: repeat, set: setRepeat },
  ];

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    if (busy) return;
    if (next !== repeat) {
      setError("The new passwords do not match.");
      return;
    }
    setBusy(true);
    setError("");
    try {
      onChanged(await api.post<User>("/api/password", { current_password: current, new_password: next }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "The password could not be changed.");
    } finally {
      setBusy(false);
    }
  };

  return <form className="space-y-3" onSubmit={submit}>
    <p className="text-sm text-slate-600">
      {temporary && "Choose your own password before continuing. "}Use at least {PASSWORD_MIN} characters.
    </p>
    {fields.map(({ id, label, value, set }) => <div key={id}>
      <label className="label" htmlFor={id}>{label}</label>
      <TouchInput id={id} keyboardLabel={`${label} keyboard`} className="input" type="password"
        autoComplete={id === "current-password" ? "current-password" : "new-password"}
        minLength={id === "current-password" ? undefined : PASSWORD_MIN} maxLength={PASSWORD_MAX}
        value={value} onValueChange={set} required disabled={busy} />
    </div>)}
    {error && <p role="alert" className="text-fail-600">{error}</p>}
    <button className="btn btn-primary w-full" disabled={busy || !current || next.length < PASSWORD_MIN || !repeat}
      onPointerDown={keepTouchInputFocus}>{busy ? "Saving…" : "Change password"}</button>
  </form>;
}
