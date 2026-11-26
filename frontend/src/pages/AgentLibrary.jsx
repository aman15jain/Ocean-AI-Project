import { useState } from "react";
import { Link } from "react-router-dom";
import { BarChart3, Bot, Download, Eye, FileStack, MessagesSquare, PlusCircle, Search, Wrench } from "lucide-react";
import { useAsync } from "../hooks/useAsync";
import { api, errorMessage } from "../services/api";
import { useToast } from "../context/ToastContext";
import { EmptyState, ErrorBox, Loading, PageHeader, Score, StatusBadge, fmtDate } from "../components/ui";

export default function AgentLibrary() {
  const { data, error, loading, reload } = useAsync(() => api.agents(), []);
  const [q, setQ] = useState("");
  const toast = useToast();
  const list = (data || []).filter((a) => `${a.name} ${a.description} ${a.brief}`.toLowerCase().includes(q.toLowerCase()));
  const download = async (id) => {
    try {
      await api.download(id, "agent");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  return (
    <>
      <PageHeader
        title="Agent library"
        subtitle="Every agent the factory produced, with its measured quality."
        actions={
          <Link to="/create" className="btn-primary">
            <PlusCircle className="h-4 w-4" /> Create agent
          </Link>
        }
      />
      <div className="relative mb-4 max-w-sm">
        <Search className="absolute top-2.5 left-3 h-4 w-4 text-ink-400" />
        <input className="input pl-9" placeholder="Search agents…" value={q} onChange={(e) => setQ(e.target.value)} />
      </div>
      {loading && <Loading />}
      <ErrorBox message={error} onRetry={reload} />
      {data && !list.length && <EmptyState icon={Bot} title={q ? "No matching agents" : "No agents yet"} text="Agents appear here once you create them." />}
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2 xl:grid-cols-3">
        {list.map((a) => {
          const built = a.status === "completed";
          return (
            <div key={a.id} className="card flex flex-col p-4">
              <div className="flex items-start justify-between gap-3">
                <div className="min-w-0">
                  <Link to={`/agents/${a.id}`} className="block truncate font-medium text-ink-900 hover:underline">
                    {a.name}
                  </Link>
                  <div className="text-xs text-ink-500">{fmtDate(a.created_at)}</div>
                </div>
                <StatusBadge status={a.status} />
              </div>
              <p className="mt-2 line-clamp-2 min-h-10 text-sm text-ink-600">{a.description || a.brief}</p>
              <div className="mt-3 flex items-center gap-4 text-xs text-ink-600">
                <span className="inline-flex items-center gap-1">
                  <FileStack className="h-3.5 w-3.5" /> {a.n_documents} docs
                </span>
                <span className="inline-flex items-center gap-1" title={(a.tools || []).join(", ")}>
                  <Wrench className="h-3.5 w-3.5" /> {a.n_tools} tools
                </span>
                <span className="ml-auto">
                  <Score value={a.final_score} size="sm" />
                </span>
              </div>
              <div className="mt-4 flex flex-wrap gap-1.5 border-t border-ink-100 pt-3">
                <Link to={`/agents/${a.id}`} className="btn-ghost px-2 py-1 text-xs">
                  <Eye className="h-3.5 w-3.5" /> Details
                </Link>
                {built ? (
                  <>
                    <Link to={`/chat/${a.id}`} className="btn-ghost px-2 py-1 text-xs">
                      <MessagesSquare className="h-3.5 w-3.5" /> Test
                    </Link>
                    <Link to={`/evaluations/${a.id}`} className="btn-ghost px-2 py-1 text-xs">
                      <BarChart3 className="h-3.5 w-3.5" /> Evaluation
                    </Link>
                    <button onClick={() => download(a.id)} className="btn-ghost px-2 py-1 text-xs">
                      <Download className="h-3.5 w-3.5" /> JSON
                    </button>
                  </>
                ) : (
                  a.status !== "draft" && (
                    <Link to={`/factory/${a.id}`} className="btn-ghost px-2 py-1 text-xs">
                      Monitor
                    </Link>
                  )
                )}
              </div>
            </div>
          );
        })}
      </div>
    </>
  );
}
