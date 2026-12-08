import { useEffect, useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Copy, FlaskConical, Plus, Search, Zap } from "lucide-react";
import { api, reportError } from "../api";
import TouchInput from "../components/TouchInput";
import { useStore } from "../store";
import { Empty } from "../components/ui";
import type { RecipeSummary, Role } from "../types";

export const statusLabel = { draft: "Draft", review: "In review", approved: "Approved", superseded: "Superseded" };
export const designAuthorRoles: Role[] = ["supervisor", "engineer", "admin"];

export default function RecipesPage() {
  const role = useStore((s) => s.user?.role);
  const canCreate = !!role && designAuthorRoles.includes(role);
  const [list, setList] = useState<RecipeSummary[]>([]);
  const [query, setQuery] = useState("");

  useEffect(() => { api.get<RecipeSummary[]>("/api/recipes").then(setList).catch(reportError); }, []);
  const shown = useMemo(() => list.filter((r) => `${r.name} ${r.transformer_id}`.toLowerCase().includes(query.toLowerCase())), [list, query]);

  return (
    <div className="p-5 max-w-6xl mx-auto">
      <div className="flex items-center gap-3 mb-5">
        <h1 className="text-2xl font-bold flex-1">Transformer designs</h1>
        <div className="relative w-72">
          <Search size={18} className="absolute left-3 top-3.5 text-slate-400" />
          <TouchInput className="input pl-10" placeholder="Search designs" aria-label="Search designs"
            keyboardLabel="Design search keyboard" value={query} onValueChange={setQuery} />
        </div>
        {canCreate && <Link className="btn btn-primary" to="/recipes/new"><Plus size={20} /> New design</Link>}
      </div>
      {!shown.length ? <Empty icon={<FlaskConical size={50} />} title={query ? "No matching designs" : "No transformer designs yet"} /> :
        <div className="card overflow-auto">
          <table className="grid-table">
            <thead><tr><th>Design</th><th>Revision</th><th>Status</th><th>Input</th><th>Steps</th><th /></tr></thead>
            <tbody>
              {shown.map((r) => (
                <tr key={r.transformer_id}>
                  <td><div className="font-semibold">{r.name}</div><div className="text-xs text-slate-500">{r.transformer_id} · {r.author}</div>
                    {r.comment && <div className="mt-1 text-sm">{r.comment}</div>}</td>
                  <td>{r.revision}</td><td>{statusLabel[r.status]}</td>
                  <td>{r.supply_level != null && <span className="chip bg-amber-100 text-amber-800"><Zap size={12} />{r.supply_level} V</span>}</td>
                  <td>{r.steps}</td>
                  <td><div className="flex gap-2 justify-end">
                    <Link className="btn btn-sm" to={`/recipes/${r.transformer_id}`}>{r.status === "review" ? "Review" : "Open"}</Link>
                    {canCreate && <Link className="btn btn-sm" title="Duplicate" to={`/recipes/new?from=${r.transformer_id}`}><Copy size={16} /></Link>}
                  </div></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>}
    </div>
  );
}
