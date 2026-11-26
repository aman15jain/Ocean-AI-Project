"""ForgeAI command line.

  python forge.py run --brief brief.txt --docs path/to/folder [--unattended] [--run-id ID]
  python forge.py chat <run_id | path/to/agent_dir>
  python forge.py resume <run_id>
  python forge.py regress <run_id> --docs path/to/new_folder
  python forge.py list
  python forge.py export <run_id> <dest_dir>      # copy all artifacts (for committing demos)

Interactive mode asks the clarifying questions and the requirements approval in the
terminal; --unattended answers them with logged default assumptions.
"""
from __future__ import annotations

import argparse
import json
import logging
import shutil
import sys
from pathlib import Path

from config import settings


def _print_state(state):
    print(f"\n[{state.status}] run {state.run_id}")
    for name, st in state.stages.items():
        print(f"  {name:16s} {st.status:10s} {st.detail[:110]}")
    if state.error:
        print(f"  ERROR: {state.error}")


def _ask_questions(wf):
    print("\nClarifying questions (press Enter to accept the default assumption):")
    answers = {}
    for q in wf.state.questions:
        print(f"\n{q.id}. {q.question}\n   (why: {q.why})\n   default: {q.default_assumption}")
        a = input("   > ").strip()
        if a:
            answers[q.id] = a
    return answers


def _approve(wf):
    req = json.loads((wf.dir / "requirements.json").read_text(encoding="utf-8"))
    ground = json.loads((wf.dir / "groundability.json").read_text(encoding="utf-8"))
    print("\n=== Requirements ===")
    for k in ("agent_name", "purpose", "audience", "tone", "scope", "must_answer_topics", "must_refuse_topics", "unsupported_topics", "capabilities"):
        print(f"{k}: {req.get(k)}")
    print("\n=== Groundability ===\n" + ground["summary"])
    for t in ground["topics"]:
        print(f"  - {t['topic']}: {t['status']}")
    print(f"\nEdit {wf.dir / 'requirements.json'} now if you want changes.")
    a = input("Approve and build the agent? [Y/n] ").strip().lower()
    if a.startswith("n"):
        print("Not approved - run `python forge.py resume <run_id>` after editing.")
        sys.exit(0)
    edited = json.loads((wf.dir / "requirements.json").read_text(encoding="utf-8"))
    return edited


def cmd_run(args):
    from orchestration.workflow import FactoryWorkflow

    brief = Path(args.brief).read_text(encoding="utf-8") if Path(args.brief).exists() else args.brief
    wf = FactoryWorkflow.create(brief, args.docs, unattended=args.unattended, run_id=args.run_id)
    print(f"Run folder: {wf.dir}")
    state = wf.analyze()
    if state.status == "awaiting_answers":
        state = wf.submit_answers(_ask_questions(wf))
    if state.status == "awaiting_approval":
        state = wf.approve(_approve(wf))
    _print_state(state)
    if (wf.dir / "report.md").exists():
        print(f"\nReport: {wf.dir / 'report.md'}")


def cmd_resume(args):
    from orchestration.workflow import FactoryWorkflow

    wf = FactoryWorkflow.open(args.run_id)
    state = wf.resume()
    if state.status == "awaiting_approval":
        state = wf.approve(_approve(wf))
    _print_state(state)


def cmd_chat(args):
    from llm import LLMClient
    from runtime.agent_loader import load_agent
    from runtime.chat_runner import ChatRunner

    target = Path(args.agent)
    if not target.exists():
        target = settings.runs_dir / args.agent
    agent = load_agent(target)
    runner = ChatRunner(agent, LLMClient(use_cache=False))
    d = agent.definition
    print(f"{d.agent_name} (v{d.version}) - tools: {[t.name for t in d.tools] or 'none'}. Type 'exit' to quit.")
    history = []
    while True:
        try:
            q = input("\nyou> ").strip()
        except (EOFError, KeyboardInterrupt):
            break
        if q.lower() in ("exit", "quit"):
            break
        if not q:
            continue
        out = runner.answer(q, history)
        print(f"\nagent> {out['answer']}")
        meta = f"confidence={out['confidence']} refused={out['refused']}"
        if out.get("sources"):
            meta += " sources=" + ", ".join(f"{s['document']}{' p.' + str(s['page']) if s.get('page') else ''}" for s in out["sources"])
        if out.get("tool_calls"):
            meta += " tools=" + ", ".join(t["tool"] for t in out["tool_calls"])
        if out.get("grounding_warnings"):
            meta += f" warnings={out['grounding_warnings']}"
        print(f"       [{meta}]")
        history += [{"role": "user", "content": q}, {"role": "assistant", "content": out["answer"]}]


def cmd_regress(args):
    from orchestration.workflow import regression

    res = regression(settings.runs_dir / args.run_id, args.docs)
    print(json.dumps({k: res[k] for k in ("old_score", "new_score", "broke", "fixed", "out_dir")}, indent=2))


def cmd_list(args):
    from orchestration.state import RunState

    for d in sorted(settings.runs_dir.iterdir()) if settings.runs_dir.exists() else []:
        if (d / "state.json").exists():
            s = RunState.load(d)
            print(f"{s.run_id:55s} {s.status:18s} initial={s.initial_score} final={s.final_score}")


def cmd_export(args):
    src = settings.runs_dir / args.run_id
    dest = Path(args.dest)
    if dest.exists():
        shutil.rmtree(dest)
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns(".tmp_*"))
    print(f"exported {src} -> {dest}")


def main():
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    p = argparse.ArgumentParser(description="ForgeAI - the agent that builds agents")
    sub = p.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run")
    r.add_argument("--brief", required=True, help="brief text or path to a file with it")
    r.add_argument("--docs", required=True, nargs="+", help="document folder(s) or files")
    r.add_argument("--unattended", action="store_true")
    r.add_argument("--run-id")
    r.set_defaults(fn=cmd_run)
    c = sub.add_parser("chat")
    c.add_argument("agent")
    c.set_defaults(fn=cmd_chat)
    rs = sub.add_parser("resume")
    rs.add_argument("run_id")
    rs.set_defaults(fn=cmd_resume)
    rg = sub.add_parser("regress")
    rg.add_argument("run_id")
    rg.add_argument("--docs", required=True, nargs="+")
    rg.set_defaults(fn=cmd_regress)
    sub.add_parser("list").set_defaults(fn=cmd_list)
    e = sub.add_parser("export")
    e.add_argument("run_id")
    e.add_argument("dest")
    e.set_defaults(fn=cmd_export)
    args = p.parse_args()
    args.fn(args)


if __name__ == "__main__":
    main()
