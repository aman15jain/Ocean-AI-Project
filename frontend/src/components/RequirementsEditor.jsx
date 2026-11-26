import { Plus, X } from "lucide-react";

const TEXT_FIELDS = [
  ["agent_name", "Agent name"],
  ["purpose", "Purpose"],
  ["audience", "Audience"],
  ["tone", "Tone"],
];
const LIST_FIELDS = [
  ["scope", "Scope"],
  ["must_answer_topics", "Must-answer topics"],
  ["must_refuse_topics", "Must-refuse topics"],
  ["unsupported_topics", "Unsupported topics (will be refused)"],
  ["capabilities", "Capabilities (drive tool selection)"],
];

function ListEditor({ label, items = [], onChange, readOnly }) {
  return (
    <div>
      <label className="label">{label}</label>
      <div className="flex flex-wrap gap-1.5">
        {items.map((it, i) => (
          <span key={i} className="inline-flex items-center gap-1 rounded-md border border-ink-200 bg-ink-50 py-0.5 pr-1 pl-2 text-xs text-ink-800">
            {it}
            {!readOnly && (
              <button onClick={() => onChange(items.filter((_, j) => j !== i))} className="text-ink-400 hover:text-red-600" aria-label={`Remove ${it}`}>
                <X className="h-3 w-3" />
              </button>
            )}
          </span>
        ))}
        {!readOnly && (
          <form
            onSubmit={(e) => {
              e.preventDefault();
              const v = e.target.elements.item.value.trim();
              if (v) onChange([...items, v]);
              e.target.reset();
            }}
            className="inline-flex"
          >
            <input name="item" placeholder="Add…" className="w-32 rounded-md border border-dashed border-ink-300 px-2 py-0.5 text-xs focus:outline-none" />
            <button className="ml-1 text-ink-400 hover:text-ink-800" aria-label="Add">
              <Plus className="h-3.5 w-3.5" />
            </button>
          </form>
        )}
        {readOnly && !items.length && <span className="text-xs text-ink-400">none</span>}
      </div>
    </div>
  );
}

/** Human checkpoint: review/edit the requirements document before generation. */
export default function RequirementsEditor({ value, onChange, readOnly = false }) {
  if (!value) return null;
  const set = (k, v) => onChange({ ...value, [k]: v });
  return (
    <div className="space-y-4">
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
        {TEXT_FIELDS.map(([k, l]) => (
          <div key={k}>
            <label className="label">{l}</label>
            {readOnly ? <div className="text-sm text-ink-900">{value[k]}</div> : <input className="input" value={value[k] || ""} onChange={(e) => set(k, e.target.value)} />}
          </div>
        ))}
      </div>
      {LIST_FIELDS.map(([k, l]) => (
        <ListEditor key={k} label={l} items={value[k] || []} onChange={(v) => set(k, v)} readOnly={readOnly} />
      ))}
      {value.assumptions?.length > 0 && (
        <div>
          <label className="label">Assumptions (logged)</label>
          <ul className="list-disc space-y-0.5 pl-5 text-xs text-ink-600">
            {value.assumptions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
