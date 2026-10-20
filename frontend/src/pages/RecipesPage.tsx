import { useEffect, useMemo, useState } from "react";
import { useNavigate } from "react-router-dom";
import { AlertTriangle, Copy, FlaskConical, Pencil, Plus, Search, Trash2, Zap } from "lucide-react";
import { api, reportError } from "../api";
import { useStore } from "../store";
import { Empty, Modal } from "../components/ui";
import type { RecipeSummary } from "../types";

export default function RecipesPage() {
  const navigate = useNavigate();
  const toast = useStore((s) => s.toast);
  const [list, setList] = useState<RecipeSummary[] | null>(null);
  const [query, setQuery] = useState("");
  const [deleting, setDeleting] = useState<RecipeSummary | null>(null);

  const load = () => api.get<RecipeSummary[]>("/api/recipes").then(setList).catch(reportError);
  useEffect(() => { load(); }, []);

  const shown = useMemo(() => {
    const q = query.toLowerCase();
    return (list ?? []).filter((r) => !q || r.name.toLowerCase().includes(q) || r.transformer_id.includes(q));
  }, [list, query]);

  const remove = async () => {
    if (!deleting) return;
    try {
      await api.del(`/api/recipes/${deleting.transformer_id}`);
      toast(`${deleting.name} deleted`, "success");
      setDeleting(null);
      load();
    } catch (e) { reportError(e); }
  };

  return (
    <div className="p-5 max-w-6xl mx-auto">
      <div className="flex items-center gap-3 mb-5">
        <h1 className="text-2xl font-bold flex-1">Transformers</h1>
        <div className="relative w-80">
          <Search size={18} className="absolute left-3 top-3.5 text-slate-400" />
          <input className="input pl-10" placeholder="Search" value={query} onChange={(e) => setQuery(e.target.value)} />
        </div>
        <button className="btn btn-primary" onClick={() => navigate("/recipes/new")}><Plus size={20} /> New transformer</button>
      </div>

      {list && !list.length ? (
        <Empty icon={<FlaskConical size={56} />} title="No transformers yet">
          <button className="btn btn-primary mt-3" onClick={() => navigate("/recipes/new")}><Plus size={18} /> Create the first one</button>
        </Empty>
      ) : (
        <div className="card overflow-hidden">
          <table className="grid-table">
            <thead>
              <tr><th>Name</th><th>Input</th><th>Windings</th><th>Steps</th><th>Last changed</th><th className="w-56" /></tr>
            </thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.transformer_id} className="hover:bg-slate-50">
                  <td className="py-3">
                    <div className="font-semibold text-base">{r.name}</div>
                    <div className="text-xs font-mono text-slate-400">{r.transformer_id}</div>
                    {r.error && <div className="text-xs text-fail-600 flex items-center gap-1"><AlertTriangle size={12} /> {r.error}</div>}
                    {!!r.problems && <div className="text-xs text-fail-600 flex items-center gap-1"><AlertTriangle size={12} /> {r.problems} problem(s) — open to fix</div>}
                  </td>
                  <td>{r.supply_level != null && <span className="chip bg-amber-100 text-amber-800"><Zap size={12} />{r.supply_level} V</span>}</td>
                  <td>{r.windings ?? "—"}</td>
                  <td>{r.steps ?? "—"}</td>
                  <td className="text-slate-500">{r.modified ? new Date(r.modified * 1000).toLocaleDateString() : ""}</td>
                  <td>
                    <div className="flex gap-1.5 justify-end">
                      <button className="btn btn-sm" onClick={() => navigate(`/recipes/${r.transformer_id}`)}><Pencil size={16} /> Edit</button>
                      <button className="btn btn-sm" title="Duplicate" onClick={() => navigate(`/recipes/new?from=${r.transformer_id}`)}><Copy size={16} /></button>
                      <button className="btn btn-sm text-fail-600" title="Delete" onClick={() => setDeleting(r)}><Trash2 size={16} /></button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {deleting && (
        <Modal title="Delete transformer?" onClose={() => setDeleting(null)}>
          <p className="mb-5">Delete <b>{deleting.name}</b>? Saved test results are kept.</p>
          <div className="flex gap-3">
            <button className="btn flex-1" onClick={() => setDeleting(null)}>Cancel</button>
            <button className="btn btn-danger flex-1" onClick={remove}><Trash2 size={18} /> Delete</button>
          </div>
        </Modal>
      )}
    </div>
  );
}
