"""Run both demonstrations end to end through the SAME generic factory and export
every artifact into demos/<demo>/artifacts/ for committing.

    python demos/run_demos.py            # both demos
    python demos/run_demos.py hr_assistant

Requires OPENROUTER_API_KEY (or another provider) in agentic-backend/.env.
Runs are unattended (questions answered with logged default assumptions and the
requirements auto-approved) - exactly the mode used for the unseen-brief review.
Demos run with PASS_THRESHOLD=1.0 so the optimizer attempts every remaining failure.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
AGENTIC = ROOT.parent / "agentic-backend"
DEMOS = ["hr_assistant", "procurement_assistant"]


def run(demo: str) -> None:
    folder = ROOT / demo
    run_id = f"demo-{demo.replace('_', '-')}"
    runs_dir = ROOT.parent / "storage" / "generated_agents"
    if (runs_dir / run_id).exists():
        shutil.rmtree(runs_dir / run_id)
    cmd = [sys.executable, "forge.py", "run", "--brief", str(folder / "brief.md"), "--docs", str(folder / "documents"), "--unattended", "--run-id", run_id]
    print(">>", " ".join(cmd))
    # Demos use a 100% target so the critic-optimizer loop works on EVERY remaining
    # failure (the factory default is 85%). Override with PASS_THRESHOLD=... if wanted.
    env = {**os.environ, "PASS_THRESHOLD": os.environ.get("PASS_THRESHOLD", "1.0")}
    subprocess.run(cmd, cwd=AGENTIC, check=True, env=env)
    dest = folder / "artifacts"
    subprocess.run([sys.executable, "forge.py", "export", run_id, str(dest)], cwd=AGENTIC, check=True)


if __name__ == "__main__":
    for d in sys.argv[1:] or DEMOS:
        run(d)
