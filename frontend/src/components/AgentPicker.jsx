import { Link } from "react-router-dom";
import { Bot } from "lucide-react";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import { EmptyState, ErrorBox, Loading, Score, StatusBadge } from "./ui";

/** Lists agents and links each one to `${base}/${id}`. Used when a page has no agent selected. */
export default function AgentPicker({ base, filter = () => true, emptyText }) {
  const { data, error, loading, reload } = useAsync(() => api.agents(), []);
  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  const list = (data || []).filter(filter);
  if (!list.length)
    return (
      <EmptyState
        icon={Bot}
        title="No agents here yet"
        text={emptyText || "Create an agent first."}
        action={
          <Link to="/create" className="btn-primary">
            Create agent
          </Link>
        }
      />
    );
  return (
    <div className="card divide-y divide-ink-100">
      {list.map((a) => (
        <Link key={a.id} to={`${base}/${a.id}`} className="flex items-center gap-4 px-4 py-3 hover:bg-ink-50">
          <div className="min-w-0 flex-1">
            <div className="truncate text-sm font-medium text-ink-900">{a.name}</div>
            <div className="truncate text-xs text-ink-500">{a.description || a.brief}</div>
          </div>
          <StatusBadge status={a.status} />
          <div className="w-16 text-right">
            <Score value={a.final_score} size="sm" />
          </div>
        </Link>
      ))}
    </div>
  );
}
