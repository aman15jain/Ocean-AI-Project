import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import { RotateCcw } from "lucide-react";
import { api, errorMessage } from "../services/api";
import { usePolling } from "../hooks/useAsync";
import { useToast } from "../context/ToastContext";
import AgentPicker from "../components/AgentPicker";
import PipelineMonitor, { EventLog } from "../components/PipelineMonitor";
import { Card, ErrorBox, KV, Loading, PageHeader, Score, StatusBadge } from "../components/ui";

export default function FactoryMonitor() {
  const { id } = useParams();
  const toast = useToast();
  const [stopped, setStopped] = useState(false);
  const { data: s, error, refresh } = usePolling(() => api.status(id), { active: !!id && !stopped, interval: 2500, deps: [id] });
  useEffect(() => setStopped(!!s && ["completed", "failed", "interrupted", "draft"].includes(s.status)), [s]);

  if (!id)
    return (
      <>
        <PageHeader title="Factory monitor" subtitle="Live pipeline state for every run, straight from the backend." />
        <AgentPicker base="/factory" filter={(a) => a.status !== "draft"} emptyText="Start a factory run from Create Agent." />
      </>
    );

  const resume = async () => {
    try {
      await api.resume(id);
      setStopped(false);
      toast.success("Run resumed");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  const u = s?.usage || {};
  return (
    <>
      <PageHeader
        title="Factory monitor"
        subtitle={s?.agent_name || id}
        actions={
          <>
            {s && <StatusBadge status={s.status} />}
            {(s?.status === "awaiting_answers" || s?.status === "awaiting_approval") && (
              <Link className="btn-primary" to={`/create?agent=${id}`}>
                Continue in wizard
              </Link>
            )}
            {(s?.status === "failed" || s?.status === "interrupted") && (
              <button className="btn-secondary" onClick={resume}>
                <RotateCcw className="h-4 w-4" /> Resume
              </button>
            )}
            {s?.status === "completed" && (
              <Link className="btn-primary" to={`/reports/${id}`}>
                View report
              </Link>
            )}
          </>
        }
      />
      <ErrorBox message={error} />
      {!s && !error && <Loading />}
      {s && (
        <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
          <Card title="Execution pipeline" className="xl:col-span-2">
            <PipelineMonitor stages={s.stages} />
            {s.error && (
              <div className="mt-4">
                <ErrorBox message={s.error} />
              </div>
            )}
          </Card>
          <div className="space-y-6">
            <Card title="Run">
              <KV
                items={[
                  ["Mode", s.unattended ? "Unattended" : "Interactive"],
                  ["Current stage", s.current_stage || "—"],
                  ["Baseline score", <Score key="b" value={s.initial_score} size="sm" />],
                  ["Final score", <Score key="f" value={s.final_score} size="sm" />],
                  ["LLM calls", u.calls ? `${u.calls} (${u.cache_hits || 0} cached)` : "—"],
                  ["Tokens", u.total_tokens ? u.total_tokens.toLocaleString() : "—"],
                ]}
              />
            </Card>
            <Card title="Event log">
              <EventLog events={s.events} />
            </Card>
          </div>
        </div>
      )}
    </>
  );
}
