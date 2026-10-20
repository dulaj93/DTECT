import { ReactNode, useState } from "react";
import { Lock } from "lucide-react";
import { api } from "../api";
import { useStore } from "../store";
import { PinPad } from "./ui";

/** Shows a PIN pad until the service PIN is entered (kept in memory for this browser tab). */
export default function ServiceLock({ title, children }: { title: string; children: ReactNode }) {
  const pin = useStore((s) => s.servicePin);
  const setPin = useStore((s) => s.setPin);
  const [error, setError] = useState("");
  if (pin) return <>{children}</>;
  const submit = async (p: string) => {
    try {
      await api.post("/api/service/unlock", { pin: p });
      setPin(p);
      setError("");
    } catch {
      setError("Wrong PIN");
    }
  };
  return (
    <div className="h-full flex flex-col items-center justify-center gap-4 p-6">
      <Lock size={40} className="text-slate-400" />
      <h1 className="text-2xl font-bold">{title}</h1>
      <p className="text-slate-500 -mt-2 mb-2">Enter the service PIN to continue</p>
      <PinPad onSubmit={submit} error={error} />
    </div>
  );
}
