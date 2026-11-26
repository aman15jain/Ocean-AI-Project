import { useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { Activity, BarChart3, Bot, FileText, LayoutDashboard, Library, Menu, MessagesSquare, PlusCircle, X } from "lucide-react";
import { useAsync } from "../hooks/useAsync";
import { api } from "../services/api";
import ErrorBoundary from "../components/ErrorBoundary";

const NAV = [
  { to: "/", label: "Dashboard", icon: LayoutDashboard, end: true },
  { to: "/create", label: "Create Agent", icon: PlusCircle },
  { to: "/factory", label: "Factory Monitor", icon: Activity },
  { to: "/agents", label: "Agent Library", icon: Library },
  { to: "/evaluations", label: "Evaluations", icon: BarChart3 },
  { to: "/chat", label: "Chat Playground", icon: MessagesSquare },
  { to: "/reports", label: "Reports", icon: FileText },
];

function Health() {
  const { data, error } = useAsync(() => api.health(), []);
  const ok = data?.status === "ok" && data?.agentic?.status === "ok";
  const llm = data?.agentic?.llm_configured;
  const label = error ? "API offline" : !data ? "Checking…" : !ok ? "Agentic service offline" : llm ? "All systems ready" : "LLM key missing";
  const tone = error || (data && !ok) ? "bg-red-500" : data && !llm ? "bg-amber-500" : data ? "bg-emerald-500" : "bg-ink-300";
  return (
    <div className="flex items-center gap-2 rounded-lg border border-ink-200 px-3 py-2 text-xs text-ink-600" title={data?.agentic?.models ? JSON.stringify(data.agentic.models, null, 1) : ""}>
      <span className={`h-2 w-2 rounded-full ${tone}`} />
      {label}
    </div>
  );
}

export default function AppLayout() {
  const [open, setOpen] = useState(false);
  const loc = useLocation();
  const nav = (
    <nav className="flex flex-col gap-0.5">
      {NAV.map(({ to, label, icon: Icon, end }) => (
        <NavLink
          key={to}
          to={to}
          end={end}
          onClick={() => setOpen(false)}
          className={({ isActive }) =>
            `flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors ${isActive ? "bg-ink-900 text-white" : "text-ink-600 hover:bg-ink-100 hover:text-ink-900"}`
          }
        >
          <Icon className="h-4 w-4" />
          {label}
        </NavLink>
      ))}
    </nav>
  );
  const brand = (
    <div className="flex items-center gap-2.5 px-1">
      <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-ink-900 text-white">
        <Bot className="h-4.5 w-4.5" />
      </div>
      <div>
        <div className="text-sm font-semibold leading-tight">ForgeAI</div>
        <div className="text-[11px] leading-tight text-ink-500">The agent that builds agents</div>
      </div>
    </div>
  );
  return (
    <div className="flex h-full">
      <aside className="hidden w-60 shrink-0 flex-col justify-between border-r border-ink-200 bg-white p-4 lg:flex">
        <div className="space-y-6">
          {brand}
          {nav}
        </div>
        <Health />
      </aside>
      {open && (
        <div className="fixed inset-0 z-40 bg-ink-900/30 lg:hidden" onClick={() => setOpen(false)}>
          <aside className="flex h-full w-64 flex-col justify-between bg-white p-4" onClick={(e) => e.stopPropagation()}>
            <div className="space-y-6">
              <div className="flex items-center justify-between">
                {brand}
                <button className="btn-ghost px-2" onClick={() => setOpen(false)} aria-label="Close menu">
                  <X className="h-4 w-4" />
                </button>
              </div>
              {nav}
            </div>
            <Health />
          </aside>
        </div>
      )}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="flex items-center gap-3 border-b border-ink-200 bg-white px-4 py-3 lg:hidden">
          <button className="btn-ghost px-2" onClick={() => setOpen(true)} aria-label="Open menu">
            <Menu className="h-5 w-5" />
          </button>
          <span className="text-sm font-semibold">ForgeAI</span>
        </header>
        <main key={loc.pathname.split("/")[1]} className="flex-1 overflow-y-auto">
          <div className="mx-auto w-full max-w-7xl px-4 py-6 sm:px-6 lg:px-8 lg:py-8">
            <ErrorBoundary resetKey={loc.pathname}>
              <Outlet />
            </ErrorBoundary>
          </div>
        </main>
      </div>
    </div>
  );
}
