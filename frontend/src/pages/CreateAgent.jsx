import { useEffect, useMemo, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { ArrowRight, Check, FileText, FileUp, MessagesSquare, Play, RotateCcw, ShieldCheck, Trash2, UploadCloud, Zap } from "lucide-react";
import { motion } from "framer-motion";
import { api, errorMessage } from "../services/api";
import { usePolling } from "../hooks/useAsync";
import { useToast } from "../context/ToastContext";
import PipelineMonitor from "../components/PipelineMonitor";
import GroundabilityTable from "../components/GroundabilityTable";
import RequirementsEditor from "../components/RequirementsEditor";
import { Card, ErrorBox, PageHeader, Score, Spinner, StatusBadge } from "../components/ui";

const STEPS = ["Requirement", "Documents", "Analysis", "Questions", "Groundability", "Generate agent", "Generate evals", "Evaluate & optimize", "Result"];
const ACCEPT = ".pdf,.docx,.txt,.md,.csv";
const MAX_MB = 20;

function stepFromState(s) {
  if (!s) return 2;
  const st = s.stages || {};
  if (s.status === "completed") return 8;
  if (s.status === "awaiting_answers") return 3;
  if (s.status === "awaiting_approval") return 4;
  if (st.optimization?.status === "running" || st.judging?.status === "running" || st.report?.status === "running") return 7;
  if (st.eval_generation?.status === "running") return 6;
  if (st.generation?.status === "running") return 5;
  if (st.groundability?.status === "running" || st.groundability?.status === "completed") return 4;
  return 2;
}

function Stepper({ current }) {
  return (
    <ol className="mb-6 flex gap-1 overflow-x-auto pb-1">
      {STEPS.map((s, i) => (
        <li key={s} className="flex shrink-0 items-center gap-1">
          <span
            className={`flex h-6 w-6 items-center justify-center rounded-full text-[11px] font-semibold ${
              i < current ? "bg-ink-900 text-white" : i === current ? "bg-ink-900 text-white ring-4 ring-ink-200" : "bg-ink-100 text-ink-500"
            }`}
          >
            {i < current ? <Check className="h-3.5 w-3.5" /> : i + 1}
          </span>
          <span className={`text-xs whitespace-nowrap ${i === current ? "font-medium text-ink-900" : "text-ink-500"}`}>{s}</span>
          {i < STEPS.length - 1 && <span className="mx-1 h-px w-4 bg-ink-200" />}
        </li>
      ))}
    </ol>
  );
}

export default function CreateAgent() {
  const toast = useToast();
  const [params, setParams] = useSearchParams();
  const agentId = params.get("agent");
  const [brief, setBrief] = useState("");
  const [name, setName] = useState("");
  const [files, setFiles] = useState([]);
  const [localStep, setLocalStep] = useState(0);
  const [unattended, setUnattended] = useState(false);
  const [busy, setBusy] = useState("");
  const [err, setErr] = useState("");
  const [progress, setProgress] = useState(0);
  const [answers, setAnswers] = useState({});
  const [reqDraft, setReqDraft] = useState(null);
  const dropRef = useRef(null);

  const terminal = (s) => !!s && ["completed", "failed", "interrupted"].includes(s.status);
  const [stopped, setStopped] = useState(false);
  const { data: state, error: pollErr, refresh } = usePolling(() => api.status(agentId), { active: !!agentId && !stopped, interval: 2500, deps: [agentId] });
  useEffect(() => setStopped(terminal(state)), [state]);
  const step = agentId ? stepFromState(state) : localStep;

  useEffect(() => {
    if (state?.status === "awaiting_approval" && state.requirements && !reqDraft) setReqDraft(state.requirements);
  }, [state, reqDraft]);

  // ---------------------------------------------------------------- files
  const addFiles = (list) => {
    const next = [...files];
    for (const f of list) {
      const ext = "." + f.name.split(".").pop().toLowerCase();
      if (!ACCEPT.split(",").includes(ext)) {
        toast.error(`${f.name}: unsupported type`);
        continue;
      }
      if (f.size > MAX_MB * 1024 * 1024) {
        toast.error(`${f.name}: larger than ${MAX_MB} MB`);
        continue;
      }
      if (!next.some((x) => x.name === f.name && x.size === f.size)) next.push(f);
    }
    setFiles(next);
  };

  const launch = async () => {
    setErr("");
    try {
      setBusy("Creating agent…");
      const agent = await api.createAgent(brief.trim(), name.trim());
      setBusy("Uploading documents…");
      await api.uploadDocuments(agent.id, files, setProgress);
      setBusy("Starting the factory…");
      await api.start(agent.id, unattended);
      setParams({ agent: agent.id });
      toast.success("Factory started");
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy("");
    }
  };

  const submitAnswers = async () => {
    setBusy("Submitting answers…");
    try {
      await api.answers(agentId, answers);
      toast.success("Answers submitted; checking groundability");
      refresh();
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy("");
    }
  };

  const approve = async () => {
    setBusy("Approving…");
    try {
      await api.approve(agentId, reqDraft);
      toast.success("Requirements approved; building the agent");
      refresh();
    } catch (e) {
      setErr(errorMessage(e));
    } finally {
      setBusy("");
    }
  };

  const resume = async () => {
    try {
      await api.resume(agentId);
      toast.success("Run resumed");
      refresh();
    } catch (e) {
      toast.error(errorMessage(e));
    }
  };

  const reset = () => {
    setParams({});
    setBrief("");
    setName("");
    setFiles([]);
    setLocalStep(0);
    setAnswers({});
    setReqDraft(null);
    setErr("");
  };

  const briefOk = brief.trim().length >= 20;
  const questions = state?.questions || [];

  return (
    <>
      <PageHeader
        title="Create agent"
        subtitle="Brief + documents in; a tested agent and an honest quality report out."
        actions={
          agentId && (
            <>
              <Link to={`/factory/${agentId}`} className="btn-secondary">
                Open monitor
              </Link>
              <button className="btn-ghost" onClick={reset}>
                <RotateCcw className="h-4 w-4" /> New agent
              </button>
            </>
          )
        }
      />
      <Stepper current={step} />
      <ErrorBox message={err || pollErr} />

      {/* ---------------- steps 1-3: inputs ---------------- */}
      {!agentId && (
        <motion.div key={localStep} initial={{ opacity: 0, y: 6 }} animate={{ opacity: 1, y: 0 }} className="mt-4">
          {localStep === 0 && (
            <Card title="1. Describe the assistant" subtitle="One paragraph: who uses it, what it must answer, what it must refuse.">
              <label className="label">Name (optional)</label>
              <input className="input mb-4" value={name} onChange={(e) => setName(e.target.value)} placeholder="e.g. HR Policy Assistant" maxLength={200} />
              <label className="label">Brief</label>
              <textarea
                className="input min-h-40"
                value={brief}
                onChange={(e) => setBrief(e.target.value)}
                maxLength={5000}
                placeholder="I need an assistant that answers HR policy questions for shore staff…"
              />
              <div className="mt-2 flex items-center justify-between text-xs text-ink-500">
                <span>{brief.trim().length < 20 ? "At least 20 characters" : "Looks good"}</span>
                <span>{brief.length}/5000</span>
              </div>
              <div className="mt-4 flex justify-end">
                <button className="btn-primary" disabled={!briefOk} onClick={() => setLocalStep(1)}>
                  Next <ArrowRight className="h-4 w-4" />
                </button>
              </div>
            </Card>
          )}
          {localStep === 1 && (
            <Card title="2. Upload the knowledge documents" subtitle={`PDF, DOCX, TXT, MD or CSV · up to ${MAX_MB} MB each`}>
              <div
                ref={dropRef}
                onDragOver={(e) => {
                  e.preventDefault();
                  dropRef.current.classList.add("border-ink-500");
                }}
                onDragLeave={() => dropRef.current.classList.remove("border-ink-500")}
                onDrop={(e) => {
                  e.preventDefault();
                  dropRef.current.classList.remove("border-ink-500");
                  addFiles([...e.dataTransfer.files]);
                }}
                className="flex flex-col items-center justify-center gap-2 rounded-xl border-2 border-dashed border-ink-200 px-6 py-10 text-center transition-colors"
              >
                <UploadCloud className="h-8 w-8 text-ink-400" />
                <div className="text-sm text-ink-700">Drag files here or</div>
                <label className="btn-secondary cursor-pointer">
                  <FileUp className="h-4 w-4" /> Choose files
                  <input type="file" multiple accept={ACCEPT} className="hidden" onChange={(e) => addFiles([...e.target.files])} />
                </label>
              </div>
              {files.length > 0 && (
                <ul className="mt-4 divide-y divide-ink-100 rounded-lg border border-ink-200">
                  {files.map((f) => (
                    <li key={f.name + f.size} className="flex items-center gap-3 px-3 py-2 text-sm">
                      <FileText className="h-4 w-4 text-ink-400" />
                      <span className="min-w-0 flex-1 truncate">{f.name}</span>
                      <span className="text-xs text-ink-500 tabular-nums">{(f.size / 1024).toFixed(0)} KB</span>
                      <button className="text-ink-400 hover:text-red-600" onClick={() => setFiles(files.filter((x) => x !== f))} aria-label={`Remove ${f.name}`}>
                        <Trash2 className="h-4 w-4" />
                      </button>
                    </li>
                  ))}
                </ul>
              )}
              <div className="mt-4 flex justify-between">
                <button className="btn-ghost" onClick={() => setLocalStep(0)}>
                  Back
                </button>
                <button className="btn-primary" disabled={!files.length} onClick={() => setLocalStep(2)}>
                  Next <ArrowRight className="h-4 w-4" />
                </button>
              </div>
            </Card>
          )}
          {localStep === 2 && (
            <Card title="3. Start document analysis" subtitle="Choose how the factory handles clarifying questions and the requirements checkpoint.">
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {[
                  [false, MessagesSquare, "Interactive", "Answer up to 5 clarifying questions and approve/edit the requirements before the agent is generated."],
                  [true, Zap, "Unattended", "Questions are answered with logged default assumptions and the requirements are auto-approved."],
                ].map(([val, Icon, title, text]) => (
                  <button
                    key={title}
                    onClick={() => setUnattended(val)}
                    className={`rounded-xl border p-4 text-left transition-colors ${unattended === val ? "border-ink-900 ring-4 ring-ink-100" : "border-ink-200 hover:border-ink-300"}`}
                  >
                    <div className="flex items-center gap-2 text-sm font-medium">
                      <Icon className="h-4 w-4" /> {title}
                    </div>
                    <p className="mt-1 text-xs text-ink-500">{text}</p>
                  </button>
                ))}
              </div>
              <div className="mt-4 rounded-lg bg-ink-50 p-3 text-xs text-ink-600">
                <div className="font-medium text-ink-800">{name || "Unnamed agent"}</div>
                <div className="mt-1 line-clamp-3">{brief}</div>
                <div className="mt-1">{files.length} document(s)</div>
              </div>
              {busy && (
                <div className="mt-4 flex items-center gap-2 text-sm text-ink-600">
                  <Spinner /> {busy} {busy.startsWith("Uploading") && `${progress}%`}
                </div>
              )}
              <div className="mt-4 flex justify-between">
                <button className="btn-ghost" onClick={() => setLocalStep(1)} disabled={!!busy}>
                  Back
                </button>
                <button className="btn-primary" onClick={launch} disabled={!!busy}>
                  <Play className="h-4 w-4" /> Start factory
                </button>
              </div>
            </Card>
          )}
        </motion.div>
      )}

      {/* ---------------- steps 3-9: live run ---------------- */}
      {agentId && (
        <div className="mt-4 grid grid-cols-1 gap-6 xl:grid-cols-3">
          <div className="space-y-6 xl:col-span-2">
            {!state && <Card>{pollErr ? "Unable to load the run." : <span className="flex items-center gap-2 text-sm text-ink-500"><Spinner /> Loading run…</span>}</Card>}

            {state?.status === "awaiting_answers" && (
              <Card title="4. Clarifying questions" subtitle={`${questions.length} question(s) (max 5). Leave blank to accept the default assumption.`}>
                <div className="space-y-4">
                  {questions.map((q) => (
                    <div key={q.id}>
                      <label className="text-sm font-medium text-ink-900">
                        {q.id}. {q.question}
                      </label>
                      {q.why && <p className="text-xs text-ink-500">Why it matters: {q.why}</p>}
                      <input
                        className="input mt-1.5"
                        placeholder={`Default: ${q.default_assumption}`}
                        value={answers[q.id] || ""}
                        onChange={(e) => setAnswers({ ...answers, [q.id]: e.target.value })}
                        maxLength={1000}
                      />
                    </div>
                  ))}
                </div>
                <div className="mt-5 flex justify-end">
                  <button className="btn-primary" onClick={submitAnswers} disabled={!!busy}>
                    {busy ? <Spinner /> : <ArrowRight className="h-4 w-4" />} Submit answers
                  </button>
                </div>
              </Card>
            )}

            {state?.groundability && (
              <Card title="5. Groundability report" subtitle="Topics the documents cannot support are refused by the agent - never answered from thin air.">
                <GroundabilityTable report={state.groundability} />
              </Card>
            )}

            {state?.status === "awaiting_approval" && reqDraft && (
              <Card
                title="Human checkpoint: approve requirements"
                subtitle="Edit anything before the agent is generated."
                actions={
                  <button className="btn-primary" onClick={approve} disabled={!!busy}>
                    {busy ? <Spinner /> : <ShieldCheck className="h-4 w-4" />} Approve & generate
                  </button>
                }
              >
                <RequirementsEditor value={reqDraft} onChange={setReqDraft} />
              </Card>
            )}

            {state?.status === "completed" && (
              <Card title="9. Result">
                <div className="flex flex-col gap-4 sm:flex-row sm:items-center">
                  <div>
                    <div className="text-xs text-ink-500">Final score</div>
                    <Score value={state.final_score} size="lg" />
                    <div className="text-xs text-ink-500">baseline {state.initial_score}%</div>
                  </div>
                  <div className="flex flex-wrap gap-2 sm:ml-auto">
                    <Link className="btn-primary" to={`/chat/${agentId}`}>
                      <MessagesSquare className="h-4 w-4" /> Test agent
                    </Link>
                    <Link className="btn-secondary" to={`/evaluations/${agentId}`}>
                      Evaluation
                    </Link>
                    <Link className="btn-secondary" to={`/reports/${agentId}`}>
                      Quality report
                    </Link>
                    <Link className="btn-secondary" to={`/agents/${agentId}`}>
                      Configuration
                    </Link>
                  </div>
                </div>
              </Card>
            )}

            {(state?.status === "failed" || state?.status === "interrupted") && (
              <Card title="Run stopped">
                <ErrorBox message={state.error || "The run stopped."} />
                <div className="mt-3 flex gap-2">
                  <button className="btn-primary" onClick={resume}>
                    <RotateCcw className="h-4 w-4" /> Resume from last completed stage
                  </button>
                </div>
              </Card>
            )}

            {state && state.status === "running" && (
              <Card>
                <div className="flex items-center gap-2 text-sm text-ink-700">
                  <Spinner /> {STEPS[step]} in progress — this page updates from the backend automatically.
                </div>
              </Card>
            )}
          </div>
          <Card title="Pipeline" actions={state && <StatusBadge status={state.status} />}>
            <PipelineMonitor stages={state?.stages} compact />
            {stopped && <p className="mt-3 text-xs text-ink-500">Run finished. Polling stopped.</p>}
          </Card>
        </div>
      )}
    </>
  );
}
