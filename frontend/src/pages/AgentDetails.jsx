import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { Download, MessagesSquare, Wrench, XCircle } from "lucide-react";
import { useAsync } from "../hooks/useAsync";
import { api, errorMessage } from "../services/api";
import { useToast } from "../context/ToastContext";
import GroundabilityTable from "../components/GroundabilityTable";
import RequirementsEditor from "../components/RequirementsEditor";
import { Card, ErrorBox, JsonView, KV, Loading, PageHeader, Pill, Score, StatusBadge, Tabs, fmtDate } from "../components/ui";

export default function AgentDetails() {
  const { id } = useParams();
  const toast = useToast();
  const [tab, setTab] = useState("overview");
  const { data: a, error, loading, reload } = useAsync(() => api.agent(id), [id]);
  const { data: st } = useAsync(() => api.status(id), [id]);
  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!a) return <Loading />;
  const d = a.definition;
  const download = async () => {
    try {
      await api.download(id, "agent");
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  return (
    <>
      <PageHeader
        title={a.name}
        subtitle={a.description || a.brief}
        actions={
          <>
            <StatusBadge status={a.status} />
            {d && (
              <>
                <Link to={`/chat/${id}`} className="btn-primary">
                  <MessagesSquare className="h-4 w-4" /> Test agent
                </Link>
                <button className="btn-secondary" onClick={download}>
                  <Download className="h-4 w-4" /> agent.json
                </button>
              </>
            )}
          </>
        }
      />
      <Tabs
        value={tab}
        onChange={setTab}
        tabs={[
          { value: "overview", label: "Overview" },
          { value: "prompt", label: "System prompt" },
          { value: "retrieval", label: "Retrieval & knowledge" },
          { value: "tools", label: "Tools" },
          { value: "contract", label: "Output contract" },
          { value: "requirements", label: "Requirements & groundability" },
          { value: "json", label: "Raw JSON" },
        ]}
      />
      {!d && tab !== "requirements" && (
        <Card>
          <p className="text-sm text-ink-600">
            The agent definition has not been generated yet.{" "}
            {a.status !== "draft" && (
              <Link className="underline" to={`/factory/${id}`}>
                Follow the run
              </Link>
            )}
          </p>
        </Card>
      )}
      {d && tab === "overview" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-3">
          <Card title="Agent" className="lg:col-span-2">
            <KV
              items={[
                ["Agent id", <span key="i" className="mono">{d.agent_id}</span>],
                ["Version", `v${d.version}`],
                ["Role", d.role],
                ["Audience", d.audience],
                ["Model", <span key="m" className="mono">{d.generation.model}</span>],
                ["Temperature", d.generation.temperature],
                ["Created", fmtDate(d.created_at)],
                ["Prompt style (tournament)", d.provenance?.prompt_style || "—"],
              ]}
            />
            {d.responsibilities?.length > 0 && (
              <>
                <div className="label mt-5">Responsibilities</div>
                <ul className="list-disc space-y-1 pl-5 text-sm text-ink-700">
                  {d.responsibilities.map((r, i) => (
                    <li key={i}>{r}</li>
                  ))}
                </ul>
              </>
            )}
          </Card>
          <Card title="Quality">
            <div className="text-xs text-ink-500">Final score</div>
            <Score value={a.final_score} size="lg" />
            <div className="mt-1 text-xs text-ink-500">baseline {a.initial_score ?? "—"}%</div>
            <div className="mt-4 flex flex-col gap-2">
              <Link className="btn-secondary" to={`/evaluations/${id}`}>
                Evaluation dashboard
              </Link>
              <Link className="btn-secondary" to={`/reports/${id}`}>
                Quality report
              </Link>
            </div>
          </Card>
        </div>
      )}
      {d && tab === "prompt" && (
        <Card title="System prompt" subtitle="Role-specific part written by the generator; grounding, refusal, security and output sections are fixed guardrails.">
          <pre className="mono max-h-[36rem] overflow-auto rounded-lg bg-ink-50 p-4 leading-relaxed whitespace-pre-wrap text-ink-800">{d.system_prompt}</pre>
          {d.prompt_sections.additional_rules?.length > 0 && (
            <div className="mt-4">
              <div className="label">Rules added by the optimizer</div>
              <ul className="list-disc space-y-1 pl-5 text-sm text-ink-700">
                {d.prompt_sections.additional_rules.map((r, i) => (
                  <li key={i}>{r}</li>
                ))}
              </ul>
            </div>
          )}
        </Card>
      )}
      {d && tab === "retrieval" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Card title="Retrieval settings">
            <KV
              items={[
                ["Strategy", d.retrieval.strategy],
                ["Top-K", d.retrieval.top_k],
                ["Min relevance (gate)", d.retrieval.min_relevance],
                ["Query rewrite", d.retrieval.query_rewrite ? "on" : "off"],
                ["Chunk size", `${d.knowledge_base.chunk_size} chars`],
                ["Chunk overlap", `${d.knowledge_base.chunk_overlap} chars`],
                ["Embedding model", <span key="e" className="mono">{d.knowledge_base.embedding_model}</span>],
              ]}
            />
            <p className="mt-4 text-xs text-ink-500">
              {d.knowledge_base.rationale}; {d.retrieval.rationale}
            </p>
          </Card>
          <Card title="Knowledge base" bodyClass="p-0">
            <ul className="divide-y divide-ink-100">
              {d.knowledge_base.documents.map((k) => (
                <li key={k.filename} className="flex items-center gap-3 px-5 py-3 text-sm">
                  <Pill>{k.doc_type}</Pill>
                  <span className="min-w-0 flex-1 truncate">{k.filename}</span>
                  <span className="mono text-ink-400">{k.sha256.slice(0, 10)}</span>
                </li>
              ))}
            </ul>
          </Card>
        </div>
      )}
      {d && tab === "tools" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Card title="Attached tools" subtitle="Each attachment is tied to a verbatim requirement.">
            {!d.tools.length && <p className="text-sm text-ink-600">No tools - the brief needs only document retrieval.</p>}
            <div className="space-y-3">
              {d.tools.map((t) => (
                <div key={t.name} className="rounded-lg border border-ink-200 p-3">
                  <div className="flex items-center gap-2 text-sm font-medium">
                    <Wrench className="h-4 w-4 text-ink-500" /> {t.name}
                  </div>
                  <p className="mt-1 text-xs text-ink-600">{t.justification}</p>
                  {t.requirement && <p className="mt-1 text-xs text-ink-500">Requirement: “{t.requirement}”</p>}
                </div>
              ))}
            </div>
          </Card>
          <Card title="Rejected tools" subtitle="Proposals the tool gate refused, and why.">
            <div className="space-y-2">
              {(d.rejected_tools || []).map((r, i) => (
                <div key={i} className="flex gap-2 text-sm">
                  <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-ink-400" />
                  <div>
                    <span className="font-medium">{r.tool}</span> <span className="text-ink-600">— {r.reason}</span>
                  </div>
                </div>
              ))}
            </div>
          </Card>
        </div>
      )}
      {d && tab === "contract" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Card title="Output contract">
            <JsonView data={d.output_contract} />
          </Card>
          <Card title="Grounding & refusal policies">
            <KV
              items={[
                ["Strict grounding", d.policies.strict_grounding ? "on" : "off"],
                ["Partial answers", d.policies.partial_answers ? "allowed" : "refuse"],
                ["Injection defence", d.policies.injection_defense ? "on" : "off"],
                ["Refusal message", d.policies.refusal_message],
              ]}
            />
            <div className="label mt-4">Refused topics</div>
            <div className="flex flex-wrap gap-1.5">
              {[...d.policies.refuse_topics, ...d.policies.unsupported_topics].map((t) => (
                <Pill key={t} tone="red">
                  {t}
                </Pill>
              ))}
            </div>
          </Card>
        </div>
      )}
      {tab === "requirements" && (
        <div className="grid grid-cols-1 gap-6 lg:grid-cols-2">
          <Card title="Requirements">{st?.requirements ? <RequirementsEditor value={st.requirements} readOnly /> : <p className="text-sm text-ink-500">Not available yet.</p>}</Card>
          <Card title="Groundability report">{st?.groundability ? <GroundabilityTable report={st.groundability} /> : <p className="text-sm text-ink-500">Not available yet.</p>}</Card>
        </div>
      )}
      {d && tab === "json" && (
        <Card title="agent.json">
          <JsonView data={d} maxHeight="40rem" />
        </Card>
      )}
    </>
  );
}
