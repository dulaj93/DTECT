import { FormEvent, ReactNode, useEffect, useRef, useState } from "react";
import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { ClipboardList, DatabaseBackup, FlaskConical, KeyRound, LogOut, PlayCircle, Power, Settings as SettingsIcon, Users, Wrench } from "lucide-react";
import { api, reportError } from "./api";
import StatusBar from "./components/StatusBar";
import { orderResultsPath } from "./components/OrderControls";
import WelcomeScreen from "./components/WelcomeScreen";
import PasswordChange from "./components/PasswordChange";
import TouchInput, { keepTouchInputFocus } from "./components/TouchInput";
import { Modal, Toasts } from "./components/ui";
import RunPage from "./pages/RunPage";
import RecipesPage, { designAuthorRoles } from "./pages/RecipesPage";
import RecipeEditor from "./pages/RecipeEditor";
import ResultsPage from "./pages/ResultsPage";
import ServicePage from "./pages/ServicePage";
import SettingsPage from "./pages/SettingsPage";
import AccountsPage from "./pages/AccountsPage";
import BackupsPage from "./pages/BackupsPage";
import { startLiveConnection, useStore } from "./store";
import { PASSWORD_MAX, SESSION_IDLE_MS } from "./types";
import type { Meta, Role, User } from "./types";

const NAV: { to: string; label: string; icon: typeof Users; roles: Role[] | "all"; station?: boolean }[] = [
  { to: "/run", label: "Run", icon: PlayCircle, roles: ["operator", "admin"], station: true },
  { to: "/recipes", label: "Designs", icon: FlaskConical, roles: [...designAuthorRoles, "quality"] },
  { to: "/results", label: "Results", icon: ClipboardList, roles: "all" },
  { to: "/service", label: "Service", icon: Wrench, roles: ["maintenance", "admin"], station: true },
  { to: "/settings", label: "Settings", icon: SettingsIcon, roles: ["maintenance", "admin"], station: true },
  { to: "/accounts", label: "Accounts", icon: Users, roles: ["admin", "supervisor"] },
  { to: "/backups", label: "Backups", icon: DatabaseBackup, roles: ["maintenance", "admin"] },
  { to: "/audit", label: "Audit", icon: ClipboardList, roles: ["quality", "maintenance", "admin"] },
];
const BENCH_BROWSER = ["localhost", "127.0.0.1", "[::1]"].includes(location.hostname);

function Login({ shutdown }: { shutdown: ReactNode }) {
  const setUser = useStore((s) => s.setUser);
  const restoreNotice = new URLSearchParams(location.search).has("restored");
  const [id, setId] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  const submit = async (event: FormEvent) => {
    event.preventDefault();
    setBusy(true);
    setError("");
    try {
      setUser(await api.post<User>("/api/login", { id, password }));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Sign-in failed");
    } finally {
      setBusy(false);
    }
  };

  return <div className="h-full overflow-auto bg-slate-100"><div className="min-h-full flex items-center justify-center p-5">
    <form className="card w-full max-w-sm p-7 space-y-4" onSubmit={submit}>
      <h1 className="text-2xl font-bold">Sign in to D-TECT</h1>
      {restoreNotice && <p role="status" className="text-pass-700">Restore complete. Sign in with an account from the backup.</p>}
      <div>
        <label htmlFor="account-id" className="label">Account ID</label>
        <TouchInput id="account-id" keyboardLabel="Account ID keyboard" required className="input"
          autoComplete="username" value={id} onValueChange={setId} maxLength={40} />
      </div>
      <div>
        <label htmlFor="password" className="label">Password</label>
        <TouchInput id="password" keyboardLabel="Password keyboard" required type="password" className="input"
          autoComplete="current-password" value={password} onValueChange={setPassword} maxLength={PASSWORD_MAX} />
      </div>
      {error && <p role="alert" className="text-fail-600">{error}</p>}
      <button className="btn btn-primary w-full" disabled={busy} onPointerDown={keepTouchInputFocus}>{busy ? "Signing in…" : "Sign in"}</button>
      {BENCH_BROWSER && <button type="button" className="btn btn-danger w-full"
        onPointerDown={keepTouchInputFocus} onClick={() => api.post("/api/run/estop").catch((e) => setError(e.message))}>STOP</button>}
      {shutdown}
    </form>
  </div><Toasts /></div>;
}

export default function App() {
  const user = useStore((s) => s.user);
  const setUser = useStore((s) => s.setUser);
  const running = useStore((s) => s.run?.state === "running" || s.run?.state === "confirm" || !!s.run?.scan_permit);
  const order = useStore((s) => s.run?.order_ref);
  const piControls = useStore((s) => s.meta?.kiosk_exit);
  const toast = useStore((s) => s.toast);
  const [loading, setLoading] = useState(true);
  const [showWelcome, setShowWelcome] = useState(true);
  const [editPassword, setEditPassword] = useState(false);
  const [poweroffRequested, setPoweroffRequested] = useState(false);
  const initialLogout = useRef<Promise<unknown> | null>(null);
  const role = user?.role === "superadmin" ? "admin" : user?.role;
  useEffect(() => {
    initialLogout.current ??= api.post("/api/logout").catch(reportError);
    void initialLogout.current.finally(() => setLoading(false));
    api.get<Meta>("/api/meta").then((meta) => useStore.setState({ meta })).catch(reportError);
  }, []);
  useEffect(() => {
    if (user?.station && !user.password_change_required && role && ["operator", "admin", "maintenance"].includes(role)) {
      return startLiveConnection();
    }
  }, [user, role]);
  useEffect(() => {
    if (!user) return;
    let lastActivity = Date.now();
    let lastRenewal = 0;
    let renewal: ReturnType<typeof setTimeout> | undefined;
    let idle: ReturnType<typeof setTimeout>;
    const endSession = () => {
      setEditPassword(false);
      setUser(null);
      void api.post("/api/logout").catch(reportError);
    };
    const checkIdle = () => {
      clearTimeout(idle);
      const remaining = SESSION_IDLE_MS - (Date.now() - lastActivity);
      if (remaining <= 0) endSession();
      else idle = setTimeout(checkIdle, remaining);
    };
    const activity = () => {
      const now = Date.now();
      if (now - lastActivity >= SESSION_IDLE_MS) return endSession();
      lastActivity = now;
      if (renewal !== undefined) return;
      renewal = setTimeout(() => {
        renewal = undefined;
        if (Date.now() - lastActivity >= SESSION_IDLE_MS) return endSession();
        lastRenewal = Date.now();
        // The server expires sessions during disconnection and revokes disabled accounts.
        void api.post("/api/session/activity").catch(() => {});
      }, Math.max(0, 5000 - (now - lastRenewal)));
    };
    const events = ["pointerdown", "pointermove", "keydown", "wheel"] as const;
    for (const event of events) window.addEventListener(event, activity, { passive: true });
    document.addEventListener("visibilitychange", checkIdle);
    checkIdle();
    return () => {
      clearTimeout(idle);
      clearTimeout(renewal);
      for (const event of events) window.removeEventListener(event, activity);
      document.removeEventListener("visibilitychange", checkIdle);
    };
  }, [user, setUser]);

  const poweroff = async () => {
    if (!window.confirm("Shut down the system? Wait for shutdown to finish before switching off the power.")) return;
    setPoweroffRequested(true);
    try {
      await api.post("/api/station/poweroff");
      toast("System shutdown requested. Wait for shutdown to finish before switching off the power.");
    } catch (e) {
      setPoweroffRequested(false);
      reportError(e);
    }
  };
  const shutdown = (compact = false) => piControls && BENCH_BROWSER && (user?.station ?? true) && (
    <button type="button" className={`btn ${compact ? "btn-sm" : "w-full"}`} onClick={poweroff}
      disabled={running || poweroffRequested}><Power size={16} /> System shutdown</button>
  );

  if (showWelcome) return <WelcomeScreen onContinue={() => setShowWelcome(false)} />;
  if (loading) return <div className="p-5">Connecting…</div>;
  if (!user) return <Login shutdown={shutdown()} />;

  const signOut = () => api.post("/api/logout").then(() => {
    setEditPassword(false);
    setShowWelcome(true);
    setUser(null);
  }).catch(reportError);
  if (user.password_change_required) return <div className="h-full overflow-auto bg-slate-100">
    <div className="min-h-full flex items-center justify-center p-5">
      <section className="card w-full max-w-sm p-7 space-y-4">
        <h1 className="text-2xl font-bold">Change your temporary password</h1>
        <PasswordChange temporary onChanged={setUser} />
        <button className="btn w-full" onPointerDown={keepTouchInputFocus} onClick={signOut}>Sign out</button>
        {user.station && <button className="btn btn-danger w-full" onPointerDown={keepTouchInputFocus}
          onClick={() => api.post("/api/run/estop").catch(reportError)}>STOP</button>}
        {shutdown()}
      </section>
    </div>
    <Toasts />
  </div>;

  const nav = NAV.filter((item) => (item.roles === "all" || (role && item.roles.includes(role)))
    && (!item.station || user.station));
  const can = (path: string) => nav.some((item) => item.to === path);
  const home = nav[0]?.to ?? "/station-required";
  const stationControls = user.station && role && ["operator", "admin", "maintenance"].includes(role);
  return (
    <div className="h-full flex flex-col">
      {stationControls && <StatusBar />}
      <header className="no-print flex items-center justify-between bg-white border-b px-4 py-2">
        <span className="font-semibold">{user.id} <span className="capitalize text-slate-500">· {user.role}</span></span>
        <div className="flex gap-2">
          <button className="btn btn-sm" onClick={() => setEditPassword(true)} disabled={running}>
            <KeyRound size={16} /> Change password
          </button>
          <button className="btn btn-sm" onClick={signOut} disabled={running}><LogOut size={16} /> Sign out</button>
          {shutdown(true)}
        </div>
      </header>
      <div className="flex-1 flex min-h-0">
        {nav.length > 0 && <nav className="no-print w-24 shrink-0 bg-slate-900 flex flex-col gap-1 py-3 px-2">
          {nav.map(({ to, label, icon: Icon }) => <NavLink key={to} to={to === "/results" && order ? orderResultsPath(order) : to}
            className={({ isActive }) => `flex flex-col items-center gap-1 py-3 rounded-xl text-[11px] font-semibold ${isActive ? "bg-brand-500 text-white" : "text-slate-400 hover:bg-slate-800 hover:text-white"}`}>
            <Icon size={24} />{label}
          </NavLink>)}
        </nav>}
        <main className="flex-1 min-w-0 overflow-auto">
          <Routes>
            {can("/run") && <Route path="/run" element={<RunPage />} />}
            {can("/recipes") && <Route path="/recipes" element={<RecipesPage />} />}
            {can("/recipes") && <Route path="/recipes/:id" element={<RecipeEditor />} />}
            {can("/results") && <Route path="/results" element={<ResultsPage />} />}
            {can("/service") && <Route path="/service" element={<ServicePage />} />}
            {can("/settings") && <Route path="/settings" element={<SettingsPage />} />}
            {can("/backups") && <Route path="/backups" element={<BackupsPage />} />}
            {can("/accounts") && <Route path="/accounts" element={<AccountsPage />} />}
            {can("/audit") && <Route path="/audit" element={<AccountsPage auditOnly />} />}
            <Route path="/station-required" element={<div className="p-5">Use the browser at the test bench to run tests.</div>} />
            <Route path="*" element={<Navigate to={home} replace />} />
          </Routes>
        </main>
      </div>
      {editPassword && <Modal title="Change password" onClose={() => setEditPassword(false)}>
        <PasswordChange onChanged={() => {
          setEditPassword(false);
          toast("Password changed", "success");
        }} />
      </Modal>}
      <Toasts />
    </div>
  );
}
