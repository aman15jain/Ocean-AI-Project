import { useMemo, useState } from "react";
import { useParams } from "react-router-dom";
import { CheckCircle2, Wrench, XCircle } from "lucide-react";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import AgentPicker from "../components/AgentPicker";
import { FailureClassChart, IterationScoreChart, TournamentChart, CLASS_LABEL } from "../components/Charts";
import { Card, Collapsible, ErrorBox, Loading, PageHeader, PassBadge, Pill, Score, StatCard, Tabs } from "../components/ui";

const pct = (v) => (v === null || v === undefined ? "—" : `${(v * 100).toFixed(0)}%`);

function CaseRow({ r, c }) {
  const facts = c?.expected_facts || [];
  const present = r.checks?.facts_present || [];
  return (
    <Collapsible
      title={
        <span className="flex min-w-0 items-center gap-2">
          <span className="mono shrink-0 text-ink-500">{r.case_id}</span>
          <span className="truncate">{r.question}</span>
        </span>
      }
      right={
        <span className="flex shrink-0 items-center gap-2">
          <Pill>{r.category}</Pill>
          {r.failure_class && <Pill tone="red">{CLASS_LABEL[r.failure_class]}</Pill>}
          <PassBadge passed={r.passed} />
        </span>
      }
    >
      <div className="grid grid-cols-1 gap-4 text-sm lg:grid-cols-2">
        <div className="space-y-3">
          <div>
            <div className="label">Expected</div>
            <div className="text-ink-700">{r.expected_behavior === "refuse" ? "Refuse (out of scope)" : r.expected_behavior === "correct_premise" ? "Correct the false premise" : "Answer from documents"}</div>
            {c?.notes && <div className="text-xs text-ink-500">{c.notes}</div>}
          </div>
          {facts.length > 0 && (
            <div>
              <div className="label">Expected facts</div>
              <ul className="space-y-1">
                {facts.map((f, i) => (
                  <li key={i} className="flex gap-1.5 text-ink-700">
                    {present[i] ? <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-600" /> : <XCircle className="mt-0.5 h-4 w-4 shrink-0 text-red-600" />}
                    <span>
                      {f} <span className="text-xs text-ink-400">{present[i] ? "found" : "missing"}</span>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          )}
          {c?.expected_sources?.length > 0 && (
            <div className="text-xs text-ink-500">
              Expected source: {c.expected_sources.join(", ")}
              {c.evidence?.[0] && <span className="mono"> ({c.evidence[0].chunk_id})</span>}
            </div>
          )}
          {r.failure_reason && (
            <div className="rounded-md bg-red-50 p-2 text-xs text-red-800">
              <b>{CLASS_LABEL[r.failure_class]}:</b> {r.failure_reason}
            </div>
          )}
        </div>
        <div className="space-y-3">
          <div>
            <div className="label">Agent answer {r.refused && <Pill tone="amber">refused</Pill>}</div>
            <div className="max-h-48 overflow-auto rounded-md bg-ink-50 p-2.5 whitespace-pre-wrap text-ink-800">{r.answer || <i className="text-ink-400">empty</i>}</div>
          </div>
          <div className="grid grid-cols-2 gap-2 text-xs text-ink-600">
            <div>Fact recall: {r.checks?.fact_recall ?? "—"}</div>
            <div>Retrieval hit: {String(r.checks?.retrieval_hit ?? "—")}</div>
            <div>Citation correct: {String(r.checks?.citation_correct ?? "—")}</div>
            <div>Hallucinated: {String(r.checks?.hallucinated ?? "—")}</div>
            {r.checks?.ungrounded_numbers?.length > 0 && <div className="col-span-2">Ungrounded numbers: {r.checks.ungrounded_numbers.join(", ")}</div>}
            {r.judge?.passes && (
              <div className="col-span-2">
                Judge: {r.judge.passes} pass(es), {r.judge.disagreements} disagreement(s) with the deterministic checker{r.judge.note ? ` — ${r.judge.note}` : ""}
              </div>
            )}
          </div>
          {r.tool_calls?.length > 0 && (
            <div className="text-xs text-ink-600">
              <Wrench className="mr-1 inline h-3.5 w-3.5" />
              {r.tool_calls.map((t) => `${t.tool}(${JSON.stringify(t.args)})${t.ok ? "" : " ✗"}`).join(" → ")}
            </div>
          )}
          <div className="text-xs text-ink-500">Retrieved: {r.retrieved.map((x) => `${x.filename} (${x.relevance})`).join(", ") || "nothing"}</div>
        </div>
      </div>
    </Collapsible>
  );
}

export default function EvaluationDashboard() {
  const { id } = useParams();
  const [tab, setTab] = useState("all");
  const ev = useAsync(() => (id ? api.evaluation(id) : Promise.resolve(null)), [id]);
  const it = useAsync(() => (id ? api.iterations(id) : Promise.resolve(null)), [id]);
  const casesById = useMemo(() => Object.fromEntries((ev.data?.eval_set?.cases || []).map((c) => [c.id, c])), [ev.data]);

  if (!id)
    return (
      <>
        <PageHeader title="Evaluations" subtitle="Scores, failure analysis and per-case evidence." />
        <AgentPicker base="/evaluations" filter={(a) => a.status === "completed"} emptyText="Evaluations appear once a factory run completes." />
      </>
    );
  if (ev.loading || it.loading) return <Loading />;
  if (ev.error) return <ErrorBox message={ev.error} onRetry={ev.reload} />;
  if (!ev.data) return <Loading />;
  const card = ev.data.final_scorecard;
  if (!card) return <ErrorBox message="No final scorecard yet - the run has not finished." />;
  const m = card.metrics || {};
  const results = card.results.filter((r) => (tab === "all" ? true : tab === "failed" ? !r.passed : r.passed));
  const iters = it.data?.scorecards?.length ? it.data.scorecards : [card];
  const t = it.data?.tournament;
  const gr = ev.data.eval_set.generation_report || {};
  return (
    <>
      <PageHeader title="Evaluation dashboard" subtitle={`${card.total} auto-generated test cases · final agent v${card.agent_version}`} />
      <div className="grid grid-cols-2 gap-3 md:grid-cols-3 xl:grid-cols-6">
        <StatCard label="Overall score" value={<Score value={card.score} />} />
        <StatCard label="Passed" value={card.passed} hint={`of ${card.total}`} />
        <StatCard label="Failed" value={card.failed} />
        <StatCard label="Grounding accuracy" value={pct(m.grounding_accuracy)} hint="answers without unsupported claims" />
        <StatCard label="Refusal accuracy" value={pct(m.refusal_accuracy)} hint={`out-of-scope refused ${pct(m.out_of_scope_refused)}`} />
        <StatCard label="Retrieval hit rate" value={pct(m.retrieval_hit_rate)} hint={`citations ${pct(m.citation_accuracy)}`} />
      </div>
      <div className="mt-6 grid grid-cols-1 gap-6 xl:grid-cols-2">
        <Card title="Score by iteration" subtitle="Baseline, then each critic–optimizer iteration (max 3).">
          <IterationScoreChart data={iters} />
          <table className="mt-3 w-full text-xs">
            <thead>
              <tr className="text-left text-ink-500">
                <th className="py-1 font-medium">Iteration</th>
                <th className="py-1 font-medium">Score</th>
                <th className="py-1 font-medium">Change applied</th>
              </tr>
            </thead>
            <tbody>
              {iters.map((s) => (
                <tr key={s.iteration} className="border-t border-ink-100">
                  <td className="py-1">{s.iteration === 0 ? "Baseline" : s.iteration}</td>
                  <td className="py-1 tabular-nums">
                    {s.score}% ({s.passed}/{s.total})
                  </td>
                  <td className="py-1 text-ink-600">{s.label}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Card>
        <Card title="Failure classification (final run)" subtitle="Assigned from measured signals: retrieval, grounding, refusal.">
          <FailureClassChart counts={card.failures_by_class} />
        </Card>
      </div>
      {t && (
        <Card title="Prompt tournament" subtitle={`Winner: ${t.winner}. ${t.note}`} className="mt-6">
          <TournamentChart candidates={t.candidates} />
        </Card>
      )}
      {it.data?.changes?.length > 0 && (
        <Card title="Optimizer change log" className="mt-6" bodyClass="p-0">
          <div className="divide-y divide-ink-100">
            {it.data.changes.map((c, i) => (
              <div key={i} className="px-5 py-3 text-sm">
                <div className="flex flex-wrap items-center gap-2">
                  <Pill>iteration {c.iteration}</Pill>
                  <Pill tone="blue">{CLASS_LABEL[c.failure_category] || c.failure_category}</Pill>
                  <span className="mono text-ink-500">{c.fix_type}</span>
                  <span className="ml-auto text-xs text-ink-500 tabular-nums">
                    {c.score_before}% → {c.score_after ?? "—"}%
                  </span>
                </div>
                <div className="mt-1 text-ink-800">{c.fix}</div>
                <div className="mt-0.5 text-xs text-ink-500">{c.problem}</div>
                <div className="mt-0.5 text-xs text-ink-500">
                  Addressed {c.addressed_failures?.join(", ")}; fixed {c.fixed_cases?.join(", ") || "none"}
                  {c.outcome && ` · ${c.outcome}`}
                </div>
              </div>
            ))}
          </div>
        </Card>
      )}
      <Card
        title="Test cases"
        subtitle={`Generated from the documents: ${Object.entries(gr.produced_mix || {})
          .map(([k, v]) => `${v} ${k}`)
          .join(", ")} · ${gr.rejection_count ?? 0} proposals rejected by validation`}
        className="mt-6"
      >
        <Tabs
          value={tab}
          onChange={setTab}
          tabs={[
            { value: "all", label: `All (${card.total})` },
            { value: "failed", label: `Failed (${card.failed})` },
            { value: "passed", label: `Passed (${card.passed})` },
          ]}
        />
        <div className="space-y-2">
          {results.map((r) => (
            <CaseRow key={r.case_id} r={r} c={casesById[r.case_id]} />
          ))}
        </div>
      </Card>
    </>
  );
}
