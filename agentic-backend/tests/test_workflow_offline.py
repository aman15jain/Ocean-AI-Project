"""End-to-end factory run with the scripted FakeLLM (no network).

Checks the orchestration contract, not model quality: every stage runs, artifacts are
persisted, <=5 questions, the groundability guard removes the unsupported topic, the
tool gate rejects an irrelevant tool, >=20 validated cases, <=3 iterations, every
change is logged and the report never claims more than was measured.
"""
import shutil

import pytest

from tests.conftest import DEMOS
from tests.fake_llm import FakeLLM


def _run(isolated_storage, demo, brief, broken=False, monkeypatch=None):
    from orchestration import workflow as wf_mod

    docs = isolated_storage / "uploads" / demo
    shutil.copytree(DEMOS / demo / "documents", docs)
    wf = wf_mod.FactoryWorkflow.create(brief, [str(docs)], unattended=True, run_id=f"test-{demo}")
    wf.llm = FakeLLM(broken_agent=broken)
    wf.tracker = wf.llm.tracker
    return wf, wf.analyze()


HR_BRIEF = "I need an assistant that answers HR policy questions for shore staff about leave, attendance and benefits, and salary bands."
PROC_BRIEF = "Procurement assistant: find spare parts in our catalogue and calculate order totals for a given quantity, and explain policy."


def test_hr_run_end_to_end(isolated_storage):
    from schemas import AgentDefinition, EvalSet, GroundabilityReport, Requirements
    from utils.io import load_json

    wf, state = _run(isolated_storage, "hr_assistant", HR_BRIEF)
    assert state.status == "completed", state.error
    d = wf.dir
    for f in ("requirements.json", "groundability.json", "agent.json", "evals.json", "scorecards/iteration_0.json", "iteration_log.json", "report.json", "report.md", "state.json"):
        assert (d / f).exists(), f
    assert len(state.questions) <= 5  # FakeLLM proposed 7
    req = Requirements.model_validate(load_json(d / "requirements.json"))
    ground = GroundabilityReport.model_validate(load_json(d / "groundability.json"))
    assert "salary bands" in ground.unsupported and "salary bands" not in req.must_answer_topics
    agent = AgentDefinition.model_validate(load_json(d / "agent.json"))
    assert [t.name for t in agent.tools] == []  # HR needs no tools
    assert any(r["tool"] == "weather_api" for r in agent.rejected_tools)  # bogus proposal rejected by gate
    assert "salary bands" in agent.system_prompt
    evals = EvalSet.model_validate(load_json(d / "evals.json"))
    assert len(evals.cases) >= 20
    cats = {c.category for c in evals.cases}
    assert {"answerable", "out_of_scope", "multi_doc", "boundary"} <= cats
    rej = evals.generation_report["rejected_proposals"]
    assert any("reuses the passage" in r["reason"] for r in rej)  # rule-application validator works
    assert all(c.expected_facts for c in evals.cases if c.expected_behavior != "refuse")
    rep = load_json(d / "report.json")
    assert rep["final_score"] <= 100 and len(rep["iterations"]) <= 4
    assert rep["caveats"]


def test_optimizer_loop_applies_targeted_fix(isolated_storage):
    """A broken agent (vague answers) must trigger prompt-defect fixes that are logged."""
    from utils.io import load_json

    wf, state = _run(isolated_storage, "hr_assistant", HR_BRIEF, broken=True)
    assert state.status == "completed", state.error
    log = load_json(wf.dir / "iteration_log.json")
    assert 1 <= len(log) <= 3
    first = log[0]
    assert first["changes"], "every iteration logs its changes"
    ch = first["changes"][0]
    for key in ("failure_category", "problem", "fix", "score_before", "score_after", "addressed_failures"):
        assert key in ch
    assert ch["failure_category"] in ("retrieval_miss", "prompt_defect", "hallucination", "wrong_refusal")
    rep = load_json(wf.dir / "report.json")
    assert rep["final_score"] >= rep["initial_score"]  # regressions are reverted
    assert (wf.dir / "versions" / "agent_v1.json").exists()  # previous versions preserved


def test_procurement_tools_selected(isolated_storage):
    from schemas import AgentDefinition, EvalSet
    from utils.io import load_json

    wf, state = _run(isolated_storage, "procurement_assistant", PROC_BRIEF)
    assert state.status == "completed", state.error
    agent = AgentDefinition.model_validate(load_json(wf.dir / "agent.json"))
    names = {t.name for t in agent.tools}
    assert names == {"csv_lookup", "calculator"}
    evals = EvalSet.model_validate(load_json(wf.dir / "evals.json"))
    tool_cases = [c for c in evals.cases if c.category == "tool"]
    assert tool_cases and all("calculator" in c.expected_tools for c in tool_cases)


def test_interactive_pauses(isolated_storage):
    from orchestration import workflow as wf_mod

    docs = isolated_storage / "uploads" / "hr"
    shutil.copytree(DEMOS / "hr_assistant" / "documents", docs)
    wf = wf_mod.FactoryWorkflow.create(HR_BRIEF, [str(docs)], unattended=False, run_id="test-interactive")
    wf.llm = FakeLLM()
    s = wf.analyze()
    assert s.status == "awaiting_answers" and 0 < len(s.questions) <= 5
    s = wf.submit_answers({"Q1": "Only Mumbai office"})
    assert s.status == "awaiting_approval"
    assert s.questions[0].answered_by == "requester" and s.questions[1].answered_by == "default"
    s = wf.approve({"tone": "friendly"})
    assert s.status == "completed"
