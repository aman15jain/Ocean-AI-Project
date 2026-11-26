import { useParams } from "react-router-dom";
import { AlertTriangle, Download } from "lucide-react";
import { useAsync } from "../hooks/useAsync";
import { api, errorMessage } from "../services/api";
import { useToast } from "../context/ToastContext";
import AgentPicker from "../components/AgentPicker";
import { CLASS_LABEL } from "../components/Charts";
import { Card, ErrorBox, Loading, PageHeader, Pill, Score } from "../components/ui";

const DOWNLOADS = [
  ["agent", "Agent JSON"],
  ["evals", "Evaluation set"],
  ["iterations", "Iteration log"],
  ["scorecard", "Final scorecard"],
  ["report", "Report (JSON)"],
  ["report_md", "Report (Markdown)"],
  ["requirements", "Requirements"],
  ["groundability", "Groundability"],
];

export default function Reports() {
  const { id } = useParams();
  const toast = useToast();
  const { data, error, loading, reload } = useAsync(() => (id ? api.report(id) : Promise.resolve(null)), [id]);
  if (!id)
    return (
      <>
        <PageHeader title="Reports" subtitle="Honest quality reports and downloadable artifacts." />
        <AgentPicker base="/reports" filter={(a) => a.status === "completed"} emptyText="Reports appear once a factory run completes." />
      </>
    );
  if (loading) return <Loading />;
  if (error) return <ErrorBox message={error} onRetry={reload} />;
  if (!data?.report) return <Loading />;
  const r = data.report;
  const dl = async (a) => {
    try {
      await api.download(id, a);
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };
  return (
    <>
      <PageHeader title={`Quality report — ${r.agent.agent_name}`} subtitle={r.agent.description} />
      <div className="grid grid-cols-1 gap-6 xl:grid-cols-3">
        <div className="space-y-6 xl:col-span-2">
          <Card title="Summary">
            <div className="flex flex-wrap items-end gap-8">
              <div>
                <div className="text-xs text-ink-500">Final score</div>
                <Score value={r.final_score} size="lg" />
                <div className="text-xs text-ink-500">
                  {r.final_passed}/{r.final_total} passed · 95% CI {r.confidence_interval_95?.[0]}–{r.confidence_interval_95?.[1]}%
                </div>
              </div>
              <div>
                <div className="text-xs text-ink-500">Initial score</div>
                <Score value={r.initial_score} />
              </div>
              <div className="min-w-0 flex-1">
                <div className="text-xs text-ink-500">Stop reason</div>
                <div className="text-sm text-ink-800">{r.stop_reason}</div>
              </div>
            </div>
          </Card>
          <Card title="Caveats" subtitle="Read before trusting the number.">
            <ul className="space-y-2 text-sm text-ink-700">
              {r.caveats.map((c, i) => (
                <li key={i} className="flex gap-2">
                  <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-amber-600" />
                  {c}
                </li>
              ))}
            </ul>
          </Card>
          <Card title="What still fails and why" bodyClass="p-0">
            {!r.remaining_failures.length && <p className="p-5 text-sm text-ink-600">No failing cases in the final run — see the caveats: this usually means the test set is too easy.</p>}
            <div className="divide-y divide-ink-100">
              {r.remaining_failures.map((f) => (
                <div key={f.case_id} className="px-5 py-3 text-sm">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="mono text-ink-500">{f.case_id}</span>
                    <Pill>{f.category}</Pill>
                    <Pill tone="red">{CLASS_LABEL[f.failure_class] || f.failure_class}</Pill>
                  </div>
                  <div className="mt-1 text-ink-900">{f.question}</div>
                  <div className="mt-0.5 text-xs text-ink-600">{f.reason}</div>
                </div>
              ))}
            </div>
            {r.analysis?.analysis && (
              <div className="border-t border-ink-100 p-5 text-sm">
                <div className="label">Analysis</div>
                <p className="text-ink-700">{r.analysis.analysis}</p>
                {r.analysis.deployment_risks?.length > 0 && (
                  <ul className="mt-2 list-disc pl-5 text-ink-700">
                    {r.analysis.deployment_risks.map((x, i) => (
                      <li key={i}>{x}</li>
                    ))}
                  </ul>
                )}
                <div className="mt-2 text-xs text-ink-400">{r.analysis.status}</div>
              </div>
            )}
          </Card>
          <Card title="Full report (Markdown)">
            <pre className="mono max-h-[40rem] overflow-auto rounded-lg bg-ink-50 p-4 whitespace-pre-wrap text-ink-800">{data.markdown}</pre>
          </Card>
        </div>
        <div className="space-y-6">
          <Card title="Downloads" bodyClass="p-2">
            {DOWNLOADS.map(([k, l]) => (
              <button key={k} onClick={() => dl(k)} className="btn-ghost w-full justify-start">
                <Download className="h-4 w-4" /> {l}
              </button>
            ))}
          </Card>
          <Card title="Iterations">
            <table className="w-full text-sm">
              <tbody>
                {r.iterations.map((it) => (
                  <tr key={it.iteration} className="border-b border-ink-100 last:border-0">
                    <td className="py-1.5">{it.iteration === 0 ? "Baseline" : `Iteration ${it.iteration}`}</td>
                    <td className="py-1.5 text-right tabular-nums">{it.score}%</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Card>
          <Card title="Cost">
            <div className="space-y-1 text-sm text-ink-700">
              <div>{r.usage?.calls ?? 0} LLM calls ({r.usage?.cache_hits ?? 0} cached)</div>
              <div>{(r.usage?.total_tokens ?? 0).toLocaleString()} tokens</div>
              <div className="text-xs text-ink-500">
                Agent {r.models?.agent_model} · Judge {r.models?.judge_model}
              </div>
            </div>
          </Card>
        </div>
      </div>
    </>
  );
}
