import { CheckCircle2, Circle, Loader2, PauseCircle, XCircle } from "lucide-react";
import { fmtDate } from "./ui";

export const STAGES = [
  ["intake", "Intake Interviewer", "Reads the brief and documents, asks up to 5 questions"],
  ["groundability", "Groundability Guard", "Checks every requested topic against the documents"],
  ["generation", "Agent Generator", "Prompt candidates, retrieval config, gated tool selection"],
  ["eval_generation", "Evaluation Generator", "Writes and mechanically validates the test set"],
  ["judging", "Automated Judge", "Runs every case; deterministic checks + LLM judge"],
  ["optimization", "Critic–Optimizer", "Classifies failures, applies targeted fixes (≤3 iterations)"],
  ["report", "Final Report", "Honest scorecard and remaining failures"],
];

const ICON = {
  completed: <CheckCircle2 className="h-5 w-5 text-emerald-600" />,
  running: <Loader2 className="h-5 w-5 animate-spin text-blue-600" />,
  waiting: <PauseCircle className="h-5 w-5 text-amber-600" />,
  failed: <XCircle className="h-5 w-5 text-red-600" />,
  pending: <Circle className="h-5 w-5 text-ink-300" />,
  skipped: <Circle className="h-5 w-5 text-ink-300" />,
};

const LABEL = { completed: "Completed", running: "Running", waiting: "Waiting for you", failed: "Failed", pending: "Pending", skipped: "Skipped" };

function duration(a, b) {
  if (!a) return null;
  const ms = (b ? new Date(b) : new Date()) - new Date(a);
  if (!(ms >= 0)) return null;
  const s = Math.round(ms / 1000);
  return s < 60 ? `${s}s` : `${Math.floor(s / 60)}m ${s % 60}s`;
}

/** Real stage states from the backend; nothing here is simulated. */
export default function PipelineMonitor({ stages = {}, compact = false }) {
  return (
    <ol className="relative">
      {STAGES.map(([key, label, desc], i) => {
        const st = stages[key] || { status: "pending" };
        const last = i === STAGES.length - 1;
        return (
          <li key={key} className="relative flex gap-3 pb-5 last:pb-0">
            {!last && <span className={`absolute top-6 left-[9.5px] h-[calc(100%-1.25rem)] w-px ${st.status === "completed" ? "bg-emerald-300" : "bg-ink-200"}`} />}
            <div className="relative z-10 bg-white">{ICON[st.status] || ICON.pending}</div>
            <div className="min-w-0 flex-1">
              <div className="flex flex-wrap items-center gap-x-2">
                <span className="text-sm font-medium text-ink-900">{label}</span>
                <span className="text-xs text-ink-500">{LABEL[st.status] || st.status}</span>
                {duration(st.started_at, st.finished_at) && <span className="text-xs text-ink-400 tabular-nums">· {duration(st.started_at, st.finished_at)}</span>}
              </div>
              {!compact && <div className="text-xs text-ink-500">{desc}</div>}
              {st.detail && <div className="mt-1 text-xs break-words text-ink-700">{st.detail}</div>}
            </div>
          </li>
        );
      })}
    </ol>
  );
}

export function EventLog({ events = [] }) {
  if (!events.length) return <p className="text-sm text-ink-500">No events yet.</p>;
  return (
    <div className="mono max-h-80 space-y-1 overflow-y-auto">
      {[...events].reverse().map((e, i) => (
        <div key={i} className="flex gap-2 text-ink-700">
          <span className="shrink-0 text-ink-400">{fmtDate(e.ts).split(", ").pop()}</span>
          {e.stage && <span className="shrink-0 text-ink-500">[{e.stage}]</span>}
          <span className="break-words">{e.message}</span>
        </div>
      ))}
    </div>
  );
}
