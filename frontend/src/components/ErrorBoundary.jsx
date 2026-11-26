import { Component } from "react";
import { AlertTriangle } from "lucide-react";

/** Turns a render crash into a visible, recoverable message instead of a blank page. */
export default class ErrorBoundary extends Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error("ForgeAI page crashed:", error, info?.componentStack);
  }

  componentDidUpdate(prev) {
    if (prev.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="card flex flex-col items-center gap-3 px-6 py-14 text-center">
        <AlertTriangle className="h-8 w-8 text-amber-600" />
        <div className="font-medium text-ink-900">This page hit an unexpected error</div>
        <pre className="mono max-w-full overflow-auto rounded-md bg-ink-50 px-3 py-2 text-left text-red-700">{String(this.state.error?.message || this.state.error)}</pre>
        <button className="btn-primary" onClick={() => this.setState({ error: null })}>
          Try again
        </button>
      </div>
    );
  }
}
