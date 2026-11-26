import { useState } from "react";
import { AlertTriangle, CheckCircle2, ChevronDown, CircleDashed, Clock, Copy, Inbox, Loader2, PauseCircle, XCircle } from "lucide-react";

export function PageHeader({ title, subtitle, actions }) {
  return (
    <div className="mb-6 flex flex-col gap-3 sm:flex-row sm:items-end sm:justify-between">
      <div className="min-w-0">
        <h1 className="text-xl font-semibold tracking-tight text-ink-900 sm:text-2xl">{title}</h1>
        {subtitle && <p className="mt-1 text-sm text-ink-500">{subtitle}</p>}
      </div>
      {actions && <div className="flex flex-wrap gap-2">{actions}</div>}
    </div>
  );
}

export function Spinner({ className = "h-4 w-4" }) {
  return <Loader2 className={`animate-spin ${className}`} />;
}

export function Loading({ label = "Loading…" }) {
  return (
    <div className="flex items-center justify-center gap-2 py-16 text-sm text-ink-500">
      <Spinner /> {label}
    </div>
  );
}

export function ErrorBox({ message, onRetry }) {
  if (!message) return null;
  return (
    <div className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-sm text-red-800">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
      <div className="flex-1">{message}</div>
      {onRetry && (
        <button className="font-medium underline" onClick={onRetry}>
          Retry
        </button>
      )}
    </div>
  );
}

export function EmptyState({ icon: Icon = Inbox, title, text, action }) {
  return (
    <div className="card flex flex-col items-center justify-center gap-2 px-6 py-14 text-center">
      <Icon className="h-8 w-8 text-ink-300" />
      <div className="font-medium text-ink-800">{title}</div>
      {text && <p className="max-w-md text-sm text-ink-500">{text}</p>}
      {action && <div className="mt-2">{action}</div>}
    </div>
  );
}

export function Card({ title, subtitle, actions, children, className = "", bodyClass = "p-5" }) {
  return (
    <section className={`card ${className}`}>
      {(title || actions) && (
        <div className="flex items-center justify-between gap-3 border-b border-ink-100 px-5 py-3.5">
          <div className="min-w-0">
            <h2 className="text-sm font-semibold text-ink-900">{title}</h2>
            {subtitle && <p className="text-xs text-ink-500">{subtitle}</p>}
          </div>
          {actions}
        </div>
      )}
      <div className={bodyClass}>{children}</div>
    </section>
  );
}

export function StatCard({ label, value, hint, icon: Icon }) {
  return (
    <div className="card p-4">
      <div className="flex items-center justify-between text-xs font-medium text-ink-500">
        {label}
        {Icon && <Icon className="h-4 w-4 text-ink-400" />}
      </div>
      <div className="mt-2 text-2xl font-semibold tracking-tight text-ink-900">{value ?? "—"}</div>
      {hint && <div className="mt-0.5 text-xs text-ink-500">{hint}</div>}
    </div>
  );
}

const STATUS = {
  completed: { cls: "bg-emerald-50 text-emerald-700 ring-emerald-200", icon: CheckCircle2, label: "Completed" },
  running: { cls: "bg-blue-50 text-blue-700 ring-blue-200", icon: Loader2, label: "Running", spin: true },
  awaiting_answers: { cls: "bg-amber-50 text-amber-800 ring-amber-200", icon: PauseCircle, label: "Needs answers" },
  awaiting_approval: { cls: "bg-amber-50 text-amber-800 ring-amber-200", icon: PauseCircle, label: "Needs approval" },
  waiting: { cls: "bg-amber-50 text-amber-800 ring-amber-200", icon: PauseCircle, label: "Waiting" },
  failed: { cls: "bg-red-50 text-red-700 ring-red-200", icon: XCircle, label: "Failed" },
  interrupted: { cls: "bg-red-50 text-red-700 ring-red-200", icon: AlertTriangle, label: "Interrupted" },
  draft: { cls: "bg-ink-100 text-ink-600 ring-ink-200", icon: CircleDashed, label: "Draft" },
  pending: { cls: "bg-ink-100 text-ink-500 ring-ink-200", icon: Clock, label: "Pending" },
  skipped: { cls: "bg-ink-100 text-ink-500 ring-ink-200", icon: CircleDashed, label: "Skipped" },
};

export function StatusBadge({ status }) {
  const s = STATUS[status] || STATUS.pending;
  const Icon = s.icon;
  return (
    <span className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-xs font-medium ring-1 ring-inset ${s.cls}`}>
      <Icon className={`h-3 w-3 ${s.spin ? "animate-spin" : ""}`} />
      {s.label}
    </span>
  );
}

export function PassBadge({ passed }) {
  return passed ? (
    <span className="inline-flex items-center gap-1 rounded-full bg-emerald-50 px-2 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-inset ring-emerald-200">
      <CheckCircle2 className="h-3 w-3" /> Pass
    </span>
  ) : (
    <span className="inline-flex items-center gap-1 rounded-full bg-red-50 px-2 py-0.5 text-xs font-medium text-red-700 ring-1 ring-inset ring-red-200">
      <XCircle className="h-3 w-3" /> Fail
    </span>
  );
}

export function Pill({ children, tone = "neutral" }) {
  const tones = {
    neutral: "bg-ink-100 text-ink-700",
    blue: "bg-blue-50 text-blue-700",
    amber: "bg-amber-50 text-amber-800",
    red: "bg-red-50 text-red-700",
    green: "bg-emerald-50 text-emerald-700",
  };
  return <span className={`inline-flex items-center rounded-md px-1.5 py-0.5 text-xs font-medium ${tones[tone]}`}>{children}</span>;
}

export function Score({ value, size = "md" }) {
  if (value === null || value === undefined) return <span className="text-ink-400">—</span>;
  const tone = value >= 85 ? "text-emerald-700" : value >= 60 ? "text-amber-700" : "text-red-700";
  const sz = size === "lg" ? "text-3xl" : size === "sm" ? "text-sm" : "text-lg";
  return <span className={`font-semibold tabular-nums ${tone} ${sz}`}>{Number(value).toFixed(1)}%</span>;
}

export function KV({ items }) {
  return (
    <dl className="grid grid-cols-1 gap-x-6 gap-y-3 sm:grid-cols-2">
      {items.map(([k, v]) => (
        <div key={k} className="min-w-0">
          <dt className="text-xs text-ink-500">{k}</dt>
          <dd className="mt-0.5 break-words text-sm text-ink-900">{v ?? "—"}</dd>
        </div>
      ))}
    </dl>
  );
}

export function JsonView({ data, maxHeight = "28rem" }) {
  const text = JSON.stringify(data, null, 2);
  return (
    <div className="relative">
      <button className="btn-secondary absolute top-2 right-2 px-2 py-1 text-xs" onClick={() => navigator.clipboard?.writeText(text)}>
        <Copy className="h-3 w-3" /> Copy
      </button>
      <pre className="mono overflow-auto rounded-lg bg-ink-900 p-4 leading-relaxed text-ink-100" style={{ maxHeight }}>
        {text}
      </pre>
    </div>
  );
}

export function Collapsible({ title, children, defaultOpen = false, right }) {
  const [open, setOpen] = useState(defaultOpen);
  return (
    <div className="rounded-lg border border-ink-200">
      <button className="flex w-full items-center justify-between gap-3 px-3.5 py-2.5 text-left text-sm" onClick={() => setOpen(!open)}>
        <span className="min-w-0 flex-1 font-medium text-ink-800">{title}</span>
        {right}
        <ChevronDown className={`h-4 w-4 shrink-0 text-ink-400 transition-transform ${open ? "rotate-180" : ""}`} />
      </button>
      {open && <div className="border-t border-ink-100 px-3.5 py-3">{children}</div>}
    </div>
  );
}

export function Tabs({ tabs, value, onChange }) {
  return (
    <div className="mb-4 flex gap-1 overflow-x-auto border-b border-ink-200">
      {tabs.map((t) => (
        <button
          key={t.value}
          onClick={() => onChange(t.value)}
          className={`-mb-px border-b-2 px-3 py-2 text-sm whitespace-nowrap transition-colors ${value === t.value ? "border-ink-900 font-medium text-ink-900" : "border-transparent text-ink-500 hover:text-ink-800"}`}
        >
          {t.label}
        </button>
      ))}
    </div>
  );
}

export function fmtDate(s) {
  if (!s) return "—";
  const d = new Date(s);
  return isNaN(d) ? s : d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" });
}
