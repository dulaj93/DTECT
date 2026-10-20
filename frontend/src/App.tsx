import { NavLink, Navigate, Route, Routes } from "react-router-dom";
import { ClipboardList, FlaskConical, PlayCircle, Settings as SettingsIcon, Wrench } from "lucide-react";
import StatusBar from "./components/StatusBar";
import { Toasts } from "./components/ui";
import RunPage from "./pages/RunPage";
import RecipesPage from "./pages/RecipesPage";
import RecipeEditor from "./pages/RecipeEditor";
import ResultsPage from "./pages/ResultsPage";
import ServicePage from "./pages/ServicePage";
import SettingsPage from "./pages/SettingsPage";
import { useStore } from "./store";

const NAV = [
  { to: "/run", label: "Run", icon: PlayCircle },
  { to: "/recipes", label: "Transformers", icon: FlaskConical },
  { to: "/results", label: "Results", icon: ClipboardList },
  { to: "/service", label: "Service", icon: Wrench },
  { to: "/settings", label: "Settings", icon: SettingsIcon },
];

export default function App() {
  const running = useStore((s) => s.run?.state === "running");
  return (
    <div className="h-full flex flex-col">
      <StatusBar />
      <div className="flex-1 flex min-h-0">
        <nav className="no-print w-24 shrink-0 bg-slate-900 flex flex-col items-stretch gap-1 py-3 px-2">
          {NAV.map(({ to, label, icon: Icon }) => (
            <NavLink
              key={to}
              to={to}
              onClick={(e) => running && to !== "/run" && e.preventDefault()}
              className={({ isActive }) =>
                `flex flex-col items-center gap-1 py-3 rounded-xl text-[11px] font-semibold transition ${
                  isActive ? "bg-brand-500 text-white" : "text-slate-400 hover:bg-slate-800 hover:text-white"
                } ${running && to !== "/run" ? "opacity-30" : ""}`
              }
            >
              <Icon size={26} strokeWidth={1.8} />
              {label}
            </NavLink>
          ))}
        </nav>
        <main className="flex-1 min-w-0 overflow-auto">
          <Routes>
            <Route path="/" element={<Navigate to="/run" replace />} />
            <Route path="/run" element={<RunPage />} />
            <Route path="/recipes" element={<RecipesPage />} />
            <Route path="/recipes/:id" element={<RecipeEditor />} />
            <Route path="/results" element={<ResultsPage />} />
            <Route path="/service" element={<ServicePage />} />
            <Route path="/settings" element={<SettingsPage />} />
            <Route path="*" element={<Navigate to="/run" replace />} />
          </Routes>
        </main>
      </div>
      <Toasts />
    </div>
  );
}
