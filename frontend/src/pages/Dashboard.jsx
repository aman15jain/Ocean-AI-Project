import { Link } from "react-router-dom";
import { Activity, BarChart3, Bot, FileStack, Gauge, PlusCircle, RefreshCw } from "lucide-react";
import { useState } from "react";
import { useAsync } from "../hooks/useAsync";
import { api, errorMessage } from "../services/api";
import { useToast } from "../context/ToastContext";
import { Card, EmptyState, ErrorBox, Loading, PageHeader, Score, StatCard, StatusBadge, fmtDate } from "../components/ui";

export default function Dashboard() {
  const { data, error, loading, reload } = useAsync(() => api.dashboard(), []);
  const toast = useToast();
  const [syncing, setSyncing] = useState(false);
  const sync = async () => {
    setSyncing(true);
    try {
      const r = await api.syncAgents();
      toast.success(r.imported ? `Imported ${r.imported} run(s) from the factory` : "Everything is in sync");
      reload();
    } catch (e) {
      toast.error(errorMessage(e));
    } finally {
      setSyncing(false);
    }
  };
  return (
    <>
      <PageHeader
        title="Dashboard"
        subtitle="Agents built, tested and shipped by the factory."
        actions={
          <>
            <button className="btn-secondary" onClick={sync} disabled={syncing}>
              <RefreshCw className={`h-4 w-4 ${syncing ? "animate-spin" : ""}`} /> Sync runs
            </button>
            <Link to="/create" className="btn-primary">
              <PlusCircle className="h-4 w-4" /> Create agent
            </Link>
          </>
        }
      />
      {loading && <Loading />}
      <ErrorBox message={error} onRetry={reload} />
      {data && (
        <div className="space-y-6">
          <div className="grid grid-cols-2 gap-3 lg:grid-cols-4">
            <StatCard label="Agents created" value={data.total_agents} hint={`${data.completed_agents} completed · ${data.running_agents} in progress`} icon={Bot} />
            <StatCard label="Documents processed" value={data.total_documents} icon={FileStack} />
            <StatCard label="Evaluation runs" value={data.total_evaluation_runs} hint="baseline + optimizer iterations" icon={BarChart3} />
            <StatCard label="Average quality score" value={data.average_quality_score !== null ? `${data.average_quality_score}%` : "—"} hint="final scores of completed agents" icon={Gauge} />
          </div>
          {data.total_agents === 0 ? (
            <EmptyState
              icon={Bot}
              title="No agents yet"
              text="Write a one-paragraph brief, upload documents, and the factory builds, tests and improves an agent for you."
              action={
                <Link to="/create" className="btn-primary">
                  <PlusCircle className="h-4 w-4" /> Create your first agent
                </Link>
              }
            />
          ) : (
            <div className="grid grid-cols-1 gap-6 xl:grid-cols-5">
              <Card title="Recent agents" className="xl:col-span-3" bodyClass="p-0" actions={<Link to="/agents" className="text-xs font-medium text-ink-600 hover:text-ink-900">View all</Link>}>
                <div className="divide-y divide-ink-100">
                  {data.recent_agents.map((a) => (
                    <Link key={a.id} to={`/agents/${a.id}`} className="flex items-center gap-3 px-5 py-3 hover:bg-ink-50">
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-sm font-medium">{a.name}</div>
                        <div className="truncate text-xs text-ink-500">
                          {a.n_documents} docs · {a.n_tools} tools · {fmtDate(a.created_at)}
                        </div>
                      </div>
                      <StatusBadge status={a.status} />
                      <div className="w-16 text-right">
                        <Score value={a.final_score} size="sm" />
                      </div>
                    </Link>
                  ))}
                </div>
              </Card>
              <Card title="Recent factory runs" className="xl:col-span-2" bodyClass="p-0">
                <div className="divide-y divide-ink-100">
                  {data.recent_runs.length === 0 && <p className="p-5 text-sm text-ink-500">No runs yet.</p>}
                  {data.recent_runs.map((r, i) => (
                    <Link key={i} to={`/factory/${r.agent_id}`} className="flex items-center gap-3 px-5 py-3 hover:bg-ink-50">
                      <Activity className="h-4 w-4 shrink-0 text-ink-400" />
                      <div className="min-w-0 flex-1">
                        <div className="truncate text-sm">{r.agent_name}</div>
                        <div className="text-xs text-ink-500">
                          {fmtDate(r.started_at)}
                          {r.tokens ? ` · ${r.tokens.toLocaleString()} tokens` : ""}
                        </div>
                      </div>
                      <StatusBadge status={r.status} />
                    </Link>
                  ))}
                </div>
              </Card>
            </div>
          )}
        </div>
      )}
    </>
  );
}
