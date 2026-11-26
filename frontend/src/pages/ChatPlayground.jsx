import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AlertTriangle, Ban, Bot, FileText, Send, Trash2, User, Wrench } from "lucide-react";
import { useAsync } from "../hooks/useAsync";
import { api, errorMessage } from "../services/api";
import { EmptyState, ErrorBox, PageHeader, Pill, Spinner } from "../components/ui";

const CONF_TONE = { high: "green", medium: "amber", low: "red" };

function Message({ m }) {
  if (m.role === "user")
    return (
      <div className="flex justify-end gap-2">
        <div className="max-w-[85%] rounded-2xl rounded-tr-sm bg-ink-900 px-4 py-2.5 text-sm whitespace-pre-wrap text-white">{m.content}</div>
        <User className="mt-1 h-5 w-5 shrink-0 text-ink-400" />
      </div>
    );
  const o = m.out || {};
  return (
    <div className="flex gap-2">
      <Bot className="mt-1 h-5 w-5 shrink-0 text-ink-500" />
      <div className="max-w-[85%] min-w-0">
        <div className={`rounded-2xl rounded-tl-sm border px-4 py-2.5 text-sm whitespace-pre-wrap ${o.refused ? "border-amber-200 bg-amber-50 text-amber-900" : "border-ink-200 bg-white text-ink-800"}`}>
          {o.refused && (
            <div className="mb-1 flex items-center gap-1 text-xs font-medium">
              <Ban className="h-3.5 w-3.5" /> Refused{o.refusal_reason ? `: ${o.refusal_reason}` : ""}
            </div>
          )}
          {m.content || <i className="text-ink-400">{o.error ? "error" : "empty answer"}</i>}
        </div>
        <div className="mt-1.5 flex flex-wrap items-center gap-1.5 text-xs text-ink-500">
          {o.confidence && <Pill tone={CONF_TONE[o.confidence] || "neutral"}>confidence: {o.confidence}</Pill>}
          {o.sources?.map((s) => (
            <Pill key={s.chunk_id}>
              <FileText className="mr-1 h-3 w-3" />
              {s.document}
              {s.page ? ` p.${s.page}` : ""}
            </Pill>
          ))}
          {o.tool_calls?.map((t, i) => (
            <Pill key={i} tone="blue">
              <Wrench className="mr-1 h-3 w-3" />
              {t.tool}
              {t.ok ? "" : " (failed)"}
            </Pill>
          ))}
          {o.latency_s !== undefined && <span>{o.latency_s}s</span>}
        </div>
        {o.grounding_warnings?.length > 0 && (
          <div className="mt-1 flex items-start gap-1 text-xs text-amber-700">
            <AlertTriangle className="mt-0.5 h-3.5 w-3.5 shrink-0" /> {o.grounding_warnings.join("; ")}
          </div>
        )}
        {o.retrieved?.length > 0 && (
          <details className="mt-1 text-xs text-ink-500">
            <summary className="cursor-pointer">Retrieved passages ({o.retrieved.length})</summary>
            <div className="mt-1 space-y-1">
              {o.retrieved.map((r) => (
                <div key={r.chunk_id} className="rounded-md bg-ink-50 p-2">
                  <div className="mono text-ink-500">
                    {r.chunk_id} · relevance {r.relevance}
                  </div>
                  <div className="line-clamp-3 text-ink-700">{r.text}</div>
                </div>
              ))}
            </div>
          </details>
        )}
      </div>
    </div>
  );
}

export default function ChatPlayground() {
  const { id } = useParams();
  const nav = useNavigate();
  const agents = useAsync(() => api.agents(), []);
  const [msgs, setMsgs] = useState([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const endRef = useRef(null);
  const built = (agents.data || []).filter((a) => a.status === "completed");
  const current = built.find((a) => a.id === id);

  useEffect(() => setMsgs([]), [id]);
  useEffect(() => endRef.current?.scrollIntoView({ behavior: "smooth" }), [msgs, busy]);

  const send = async (e) => {
    e?.preventDefault();
    const q = input.trim();
    if (!q || !id || busy) return;
    const history = msgs.map((m) => ({ role: m.role, content: m.content }));
    setMsgs((m) => [...m, { role: "user", content: q }]);
    setInput("");
    setBusy(true);
    setErr("");
    try {
      const out = await api.chat(id, q, history);
      setMsgs((m) => [...m, { role: "assistant", content: out.answer, out }]);
    } catch (e2) {
      setErr(errorMessage(e2));
    } finally {
      setBusy(false);
    }
  };

  return (
    <>
      <PageHeader
        title="Chat playground"
        subtitle="Talk to any generated agent through the generic chat runner."
        actions={
          <>
            <select className="input w-64" value={id || ""} onChange={(e) => nav(`/chat/${e.target.value}`)}>
              <option value="" disabled>
                Select an agent…
              </option>
              {built.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </select>
            {msgs.length > 0 && (
              <button className="btn-ghost" onClick={() => setMsgs([])}>
                <Trash2 className="h-4 w-4" /> Clear
              </button>
            )}
          </>
        }
      />
      <ErrorBox message={agents.error} onRetry={agents.reload} />
      {!id && agents.data && (
        <EmptyState
          icon={Bot}
          title={built.length ? "Pick an agent to start chatting" : "No completed agents yet"}
          text={built.length ? "Answers come with source citations, confidence, tool calls and refusals." : "Build an agent first."}
          action={!built.length && <Link className="btn-primary" to="/create">Create agent</Link>}
        />
      )}
      {id && (
        <div className="card flex h-[calc(100vh-13rem)] min-h-[28rem] flex-col">
          <div className="flex-1 space-y-5 overflow-y-auto p-4 sm:p-6">
            {!msgs.length && (
              <div className="py-10 text-center text-sm text-ink-500">
                <Bot className="mx-auto mb-2 h-8 w-8 text-ink-300" />
                {current ? `${current.name} — ${current.description}` : "Ask a question."}
              </div>
            )}
            {msgs.map((m, i) => (
              <Message key={i} m={m} />
            ))}
            {busy && (
              <div className="flex items-center gap-2 text-sm text-ink-500">
                <Spinner /> Retrieving and answering…
              </div>
            )}
            <div ref={endRef} />
          </div>
          {err && (
            <div className="px-4">
              <ErrorBox message={err} />
            </div>
          )}
          <form onSubmit={send} className="flex gap-2 border-t border-ink-100 p-3">
            <input className="input" placeholder="Ask the agent…" value={input} onChange={(e) => setInput(e.target.value)} maxLength={2000} disabled={busy} />
            <button className="btn-primary" disabled={busy || !input.trim()}>
              <Send className="h-4 w-4" />
            </button>
          </form>
        </div>
      )}
    </>
  );
}
