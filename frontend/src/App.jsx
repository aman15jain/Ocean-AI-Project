import { BrowserRouter, Link, Route, Routes } from "react-router-dom";
import AppLayout from "./layouts/AppLayout";
import { ToastProvider } from "./context/ToastContext";
import Dashboard from "./pages/Dashboard";
import CreateAgent from "./pages/CreateAgent";
import FactoryMonitor from "./pages/FactoryMonitor";
import AgentLibrary from "./pages/AgentLibrary";
import AgentDetails from "./pages/AgentDetails";
import EvaluationDashboard from "./pages/EvaluationDashboard";
import ChatPlayground from "./pages/ChatPlayground";
import Reports from "./pages/Reports";
import { EmptyState } from "./components/ui";

export default function App() {
  return (
    <ToastProvider>
      <BrowserRouter>
        <Routes>
          <Route element={<AppLayout />}>
            <Route index element={<Dashboard />} />
            <Route path="create" element={<CreateAgent />} />
            <Route path="factory" element={<FactoryMonitor />} />
            <Route path="factory/:id" element={<FactoryMonitor />} />
            <Route path="agents" element={<AgentLibrary />} />
            <Route path="agents/:id" element={<AgentDetails />} />
            <Route path="evaluations" element={<EvaluationDashboard />} />
            <Route path="evaluations/:id" element={<EvaluationDashboard />} />
            <Route path="chat" element={<ChatPlayground />} />
            <Route path="chat/:id" element={<ChatPlayground />} />
            <Route path="reports" element={<Reports />} />
            <Route path="reports/:id" element={<Reports />} />
            <Route
              path="*"
              element={
                <EmptyState
                  title="Page not found"
                  action={
                    <Link className="btn-primary" to="/">
                      Back to dashboard
                    </Link>
                  }
                />
              }
            />
          </Route>
        </Routes>
      </BrowserRouter>
    </ToastProvider>
  );
}
