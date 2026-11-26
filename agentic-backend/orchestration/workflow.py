"""Central orchestrator for the agent factory.

    documents -> intake (profile, draft, <=5 questions) -> [pause: answers]
             -> finalize requirements -> groundability guard -> [pause: human approval]
             -> generator (tool gate, prompt candidates) -> eval generator
             -> judge (+ prompt tournament) -> critic/optimizer loop (<=3) -> report

Every stage persists its outputs into the run folder before the next stage starts, so
a failed or interrupted run can be diagnosed from disk and resumed. The same code
path serves the CLI (synchronous) and the internal API (background threads).
"""
from __future__ import annotations

import logging
import re
import traceback
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from agents import critic_agent, generator_agent, groundability_agent, intake_agent
from config import settings
from evaluation.eval_generator import EvalGenerator
from evaluation.evaluator import run_eval
from evaluation.report import build_report, render_markdown
from evaluation.scoring import build_scorecard
from llm import BudgetExceeded, LLMClient, UsageTracker
from optimization.optimizer import Optimizer
from rag.document_loader import load_folder
from rag.retriever import KnowledgeBase
from runtime.agent_loader import load_agent
from runtime.chat_runner import ChatRunner
from schemas import AgentDefinition, ChangeLogEntry, EvalSet, GroundabilityReport, Requirements, Scorecard, now_iso
from utils.io import load_json, save_json, save_text
from .state import STAGES, RunState

log = logging.getLogger("forge.workflow")


def slugify(text: str, n: int = 40) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:n].strip("-") or "agent"


def new_run_id(brief: str) -> str:
    return f"{slugify(' '.join(brief.split()[:6]), 32)}-{datetime.now().strftime('%Y%m%d-%H%M%S')}"


class FactoryWorkflow:
    def __init__(self, run_dir: Path, state: RunState):
        self.dir = Path(run_dir)
        self.state = state
        self.tracker = UsageTracker(budget_tokens=settings.token_budget)
        prev = load_json(self.dir / "usage.json") or {}
        self.tracker.prompt_tokens = prev.get("prompt_tokens", 0)
        self.tracker.completion_tokens = prev.get("completion_tokens", 0)
        self.llm = LLMClient(self.tracker)

    # ------------------------------------------------------------------ lifecycle
    @classmethod
    def create(cls, brief: str, document_paths: list[str], unattended: bool = False, run_id: str | None = None, runs_dir: Path | None = None) -> "FactoryWorkflow":
        if not brief or len(brief.strip()) < 15:
            raise ValueError("The brief must be at least one meaningful sentence.")
        run_id = run_id or new_run_id(brief)
        if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_\-]{2,80}", run_id):
            raise ValueError("invalid run id")
        run_dir = (runs_dir or settings.runs_dir) / run_id
        run_dir.mkdir(parents=True, exist_ok=True)
        state = RunState(run_id=run_id, brief=brief.strip(), document_paths=[str(Path(p).resolve()) for p in document_paths], unattended=unattended)
        save_text(run_dir / "brief.md", brief.strip() + "\n")
        state.event(None, "run created")
        state.save(run_dir)
        return cls(run_dir, state)

    @classmethod
    def open(cls, run_id: str, runs_dir: Path | None = None) -> "FactoryWorkflow":
        run_dir = (runs_dir or settings.runs_dir) / run_id
        return cls(run_dir, RunState.load(run_dir))

    def _save(self):
        self.state.usage = self.tracker.snapshot()
        save_json(self.dir / "usage.json", self.state.usage)
        self.state.save(self.dir)

    def _artifact(self, key: str, rel: str, data) -> None:
        path = self.dir / rel
        if isinstance(data, str):
            save_text(path, data)
        else:
            save_json(path, data)
        self.state.artifacts[key] = rel

    @contextmanager
    def stage(self, name: str, detail: str = ""):
        st = self.state.stages[name]
        st.status, st.started_at, st.finished_at, st.detail = "running", now_iso(), None, detail
        self.state.current_stage = name
        self.state.status = "running"
        self.state.event(name, f"started{': ' + detail if detail else ''}")
        self._save()
        try:
            yield st
        except Exception as e:
            st.status, st.finished_at = "failed", now_iso()
            self.state.status = "failed"
            self.state.error = f"{name}: {type(e).__name__}: {e}"
            self.state.event(name, f"failed: {type(e).__name__}: {str(e)[:300]}")
            save_text(self.dir / "error.log", traceback.format_exc())
            self._save()
            raise
        else:
            if st.status == "running":
                st.status = "completed"
            st.finished_at = now_iso()
            self.state.event(name, f"{st.status}{': ' + st.detail if st.detail else ''}")
            self._save()

    def progress(self, stage: str, message: str):
        self.state.stages[stage].detail = message
        self.state.event(stage, message)
        self._save()

    # ------------------------------------------------------------------ helpers
    def _docs(self):
        docs = load_folder(self.state.document_paths)
        if not docs:
            raise ValueError("No readable documents (supported: PDF, DOCX, TXT, MD, CSV).")
        return docs

    def _req(self) -> Requirements:
        return Requirements.model_validate(load_json(self.dir / "requirements.json"))

    def _ground(self) -> GroundabilityReport:
        return GroundabilityReport.model_validate(load_json(self.dir / "groundability.json"))

    # ------------------------------------------------------------------ phase A
    def analyze(self) -> RunState:
        """Documents + intake draft + clarifying questions. Pauses unless unattended."""
        with self.stage("intake", "reading documents") as st:
            docs = self._docs()
            self._artifact("documents", "documents.json", [d.summary() for d in docs])
            self.progress("intake", f"profiling {len(docs)} document(s)")
            profiles = intake_agent.profile_documents(self.llm, docs)
            self._artifact("profiles", "document_profiles.json", profiles)
            draft, questions = intake_agent.draft_requirements(self.llm, self.state.brief, profiles)
            self._artifact("requirements_draft", "requirements_draft.json", draft)
            self.state.questions = questions
            self.state.agent_name = draft.get("agent_name")
            st.detail = f"{len(questions)} clarifying question(s)"
            if questions and not self.state.unattended:
                st.status = "waiting"
        if self.state.stages["intake"].status == "waiting":
            self.state.status = "awaiting_answers"
            self.state.event("intake", "waiting for the requester to answer clarifying questions")
            self._save()
            return self.state
        return self.submit_answers({})

    # ------------------------------------------------------------------ phase B
    def submit_answers(self, answers: dict[str, str] | None) -> RunState:
        with self.stage("intake", "finalising requirements") as st:
            draft = load_json(self.dir / "requirements_draft.json")
            qs = intake_agent.apply_answers(self.state.questions, answers)
            self.state.questions = qs
            req = intake_agent.finalize_requirements(self.llm, self.state.brief, draft, qs)
            self._artifact("requirements_pre_guard", "requirements_pre_guard.json", req)
            st.detail = f"{sum(q.answered_by == 'requester' for q in qs)} answered by requester, {sum(q.answered_by == 'default' for q in qs)} by default assumption"
        with self.stage("groundability", "checking topic coverage") as st:
            docs = self._docs()
            kb_params, retrieval = generator_agent.choose_kb_params(docs)
            save_json(self.dir / "kb_params.json", {"kb": kb_params, "retrieval": retrieval.model_dump()})
            kb = KnowledgeBase.build(docs, kb_params["chunk_size"], kb_params["chunk_overlap"], kb_params["embedding_model"])
            report = groundability_agent.assess(self.llm, req, kb, docs)
            req = groundability_agent.apply_to_requirements(req, report)
            self._artifact("groundability", "groundability.json", report)
            self._artifact("requirements", "requirements.json", req)
            self.state.agent_name = req.agent_name
            st.detail = report.summary
            if report.blocking:
                st.status = "failed"
                self.state.status = "failed"
                self.state.error = "Groundability guard: the documents support none of the requested topics. Refusing to build an agent that would hallucinate."
                self._save()
                return self.state
        if self.state.unattended:
            return self.approve(None, approver="unattended (auto-approved)")
        self.state.status = "awaiting_approval"
        self.state.event("groundability", "waiting for requirements approval (human checkpoint)")
        self._save()
        return self.state

    # ------------------------------------------------------------------ phase C
    def approve(self, edited: dict | None, approver: str = "requester") -> RunState:
        req = self._req()
        if edited:
            merged = {**req.model_dump(), **{k: v for k, v in edited.items() if k in Requirements.model_fields}}
            req = Requirements.model_validate(merged)
            self.state.event("groundability", "requirements edited by requester before approval")
        req.approved_by, req.approved_at = approver, now_iso()
        self._artifact("requirements", "requirements.json", req)
        self._save()
        return self.build()

    def build(self) -> RunState:
        req, ground = self._req(), self._ground()
        docs = self._docs()
        # ---------------- generation
        with self.stage("generation", "selecting tools and writing prompts") as st:
            kbp = load_json(self.dir / "kb_params.json")
            from schemas import RetrievalConfig

            kb_params, retrieval = kbp["kb"], RetrievalConfig.model_validate(kbp["retrieval"])
            tools, rejected = generator_agent.select_tools(self.llm, self.state.brief, req, docs)
            knowledge = generator_agent.copy_knowledge(docs, self.dir)
            n = settings.tournament_candidates if settings.prompt_tournament else 1
            prompts = generator_agent.generate_prompt_candidates(self.llm, req, ground, n)
            candidates = []
            for p in prompts:
                d = generator_agent.build_definition(self.state.run_id, req, ground, kb_params, retrieval, knowledge, tools, rejected, p)
                self._artifact(f"candidate_{p['variant']}", f"candidates/agent_{p['variant']}.json", d)
                candidates.append(d)
            st.detail = f"tools: {[t.name for t in tools] or 'none'}; rejected: {[r['tool'] for r in rejected]}; {len(candidates)} prompt candidate(s)"
        # ---------------- eval generation
        with self.stage("eval_generation", "writing and validating test cases") as st:
            agent0 = load_agent(definition=candidates[0], agent_dir=self.dir)
            evalset = EvalGenerator(self.llm, agent0, req, ground).generate()
            self._artifact("evals", "evals.json", evalset)
            gr = evalset.generation_report
            st.detail = f"{len(evalset.cases)} cases {gr['produced_mix']}; {gr['rejection_count']} proposals rejected by validation"
            if len(evalset.cases) < settings.min_eval_cases:
                self.state.event("eval_generation", f"WARNING: only {len(evalset.cases)} valid cases (< {settings.min_eval_cases}); continuing and reporting it")
        # ---------------- judging (+ tournament)
        with self.stage("judging", "running the eval set against the agent") as st:
            cards = []
            for d in candidates:
                self.progress("judging", f"evaluating candidate '{d.provenance.get('prompt_style')}' on {len(evalset.cases)} cases")
                runner = ChatRunner(load_agent(definition=d, agent_dir=self.dir), self.llm)
                results = run_eval(runner, self.llm, evalset.cases)
                cards.append(build_scorecard(results, 0, d.version, label=f"candidate:{d.provenance.get('prompt_style')}"))
            order = sorted(range(len(cards)), key=lambda i: (-cards[i].score, cards[i].failures_by_class.get("hallucination", 0), len(candidates[i].system_prompt)))
            win = order[0]
            tournament = None
            if len(candidates) > 1:
                tournament = {
                    "winner": candidates[win].provenance.get("prompt_style"),
                    "candidates": [
                        {"style": c.provenance.get("prompt_style"), "score": k.score, "passed": k.passed, "total": k.total, "failures_by_class": k.failures_by_class, "metrics": k.metrics, "prompt_chars": len(c.system_prompt)}
                        for c, k in zip(candidates, cards)
                    ],
                    "note": "All candidates share retrieval, tools and guardrails; only the role-specific prompt differs. Ties are broken by fewer hallucinations, then the shorter prompt.",
                }
                self._artifact("tournament", "tournament.json", tournament)
            best, card0 = candidates[win], cards[win]
            card0.label = "baseline"
            self._artifact("scorecard_0", "scorecards/iteration_0.json", card0)
            self._artifact("agent_v0", f"versions/agent_v{best.version}.json", best)
            self._artifact("agent", "agent.json", best)
            self.state.initial_score = card0.score
            st.detail = f"baseline score {card0.score}% ({card0.passed}/{card0.total})" + (f"; tournament winner '{tournament['winner']}'" if tournament else "")
        # ---------------- critic / optimizer loop
        with self.stage("optimization") as st:
            best, best_card, cards_hist, changes, stop = self._optimize(best, card0, evalset)
            st.detail = f"{len(cards_hist) - 1} iteration(s); {stop}"
        # ---------------- report
        with self.stage("report", "writing the quality report"):
            self._artifact("agent", "agent.json", best)
            self._artifact("scorecard_final", "scorecard_final.json", best_card)
            rep = build_report(best, req, ground, evalset, cards_hist, changes, tournament, self.tracker.snapshot(), self.llm, stop)
            self._artifact("report", "report.json", rep)
            self._artifact("report_md", "report.md", render_markdown(rep))
            self.state.final_score = best_card.score
        self.state.status = "completed"
        self.state.current_stage = None
        self.state.event(None, f"completed: final score {best_card.score}% (initial {card0.score}%)")
        self._save()
        return self.state

    # ------------------------------------------------------------------ optimizer loop
    def _optimize(self, best: AgentDefinition, card0: Scorecard, evalset: EvalSet):
        opt = Optimizer(self.llm, evalset.cases)
        best_card = card0
        cards_hist = [card0]
        changes: list[ChangeLogEntry] = []
        iteration_log = []
        no_gain_streak = 0
        stop = f"maximum iterations ({settings.max_iterations}) reached"
        tokens_per_eval = max(1, self.tracker.total_tokens // max(1, len(cards_hist)))
        for it in range(1, settings.max_iterations + 1):
            if best_card.score / 100 >= settings.pass_threshold:
                stop = f"pass threshold {int(settings.pass_threshold * 100)}% reached"
                break
            if best_card.failed == 0:
                stop = "no failing cases"
                break
            remaining = self.tracker.budget_tokens - self.tracker.total_tokens if self.tracker.budget_tokens else None
            if remaining is not None and remaining < tokens_per_eval:
                stop = f"token budget: {remaining} tokens left, an iteration costs ~{tokens_per_eval}"
                break
            self.progress("optimization", f"iteration {it}: diagnosing {best_card.failed} failure(s)")
            try:
                agent_best = load_agent(definition=best, agent_dir=self.dir)
                groups = critic_agent.group_failures(best_card.results)
                diagnoses = critic_agent.diagnose(self.llm, best, groups)
                new, its = opt.plan_and_apply(best, agent_best, best_card, it, diagnoses)
                effective = [c for c in its if c.fix_type != "none"]
                if not effective:
                    changes += its
                    iteration_log.append({"iteration": it, "score_before": best_card.score, "score_after": None, "accepted": False, "changes": [c.model_dump() for c in its], "note": "no applicable fix"})
                    stop = "no applicable targeted fix left for the remaining failures"
                    break
                self.progress("optimization", f"iteration {it}: applied {[c.fix_type for c in effective]}; re-running {len(evalset.cases)} cases")
                self._artifact(f"agent_v{new.version}", f"versions/agent_v{new.version}.json", new)
                t_before = self.tracker.total_tokens
                runner = ChatRunner(load_agent(definition=new, agent_dir=self.dir), self.llm)
                card = build_scorecard(run_eval(runner, self.llm, evalset.cases), it, new.version, label=", ".join(c.fix_type for c in effective))
                tokens_per_eval = max(tokens_per_eval, self.tracker.total_tokens - t_before)
            except BudgetExceeded as e:
                stop = f"token budget exhausted during iteration {it}: {e}"
                break
            passed_now = {r.case_id for r in card.results if r.passed}
            for c in its:
                c.score_after = card.score
                c.fixed_cases = [cid for cid in c.addressed_failures if cid in passed_now]
                c.still_failing = [cid for cid in c.addressed_failures if cid not in passed_now]
            broke = sorted({r.case_id for r in best_card.results if r.passed} - passed_now)
            accepted = card.score >= best_card.score
            for c in its:
                verdict = "accepted" if accepted else f"reverted (score dropped {best_card.score} -> {card.score})"
                c.outcome = (verdict + (f"; newly failing: {broke}" if broke else "") + ("; " + c.outcome if c.outcome else "")).strip("; ")
            changes += its
            self._artifact(f"scorecard_{it}", f"scorecards/iteration_{it}.json", card)
            cards_hist.append(card)
            iteration_log.append(
                {"iteration": it, "agent_version": new.version, "score_before": best_card.score, "score_after": card.score, "accepted": accepted, "newly_failing": broke, "changes": [c.model_dump() for c in its]}
            )
            self._artifact("iteration_log", "iteration_log.json", iteration_log)
            gain = card.score - best_card.score
            if accepted:
                best, best_card = new, card
                self._artifact("agent", "agent.json", best)
            no_gain_streak = 0 if gain > settings.min_iteration_gain else no_gain_streak + 1
            if no_gain_streak >= 2:
                stop = "early stop: two consecutive iterations without score gain (not paying for itself)"
                break
        else:
            if best_card.score / 100 >= settings.pass_threshold:
                stop = f"pass threshold {int(settings.pass_threshold * 100)}% reached"
        self._artifact("iteration_log", "iteration_log.json", iteration_log)
        self._artifact("change_log", "change_log.json", [c.model_dump() for c in changes])
        return best, best_card, cards_hist, changes, stop

    # ------------------------------------------------------------------ convenience
    def run_unattended(self) -> RunState:
        self.state.unattended = True
        self._save()
        return self.analyze()

    def resume(self) -> RunState:
        """Continue from the last persisted stage (used after crashes / restarts)."""
        s = self.state.stages
        self.state.error = None
        if s["intake"].status != "completed" and not (self.dir / "requirements_draft.json").exists():
            return self.analyze()
        if not (self.dir / "groundability.json").exists():
            return self.submit_answers({q.id: q.answer for q in self.state.questions if q.answered_by == "requester"})
        if not (self.dir / "requirements.json").exists() or load_json(self.dir / "requirements.json", {}).get("approved_by") is None:
            if self.state.unattended:
                return self.approve(None, approver="unattended (auto-approved)")
            self.state.status = "awaiting_approval"
            self._save()
            return self.state
        return self.build()


# ---------------------------------------------------------------------- regression
def regression(agent_dir: str | Path, new_documents: list[str]) -> dict:
    """Documents changed -> regenerate the agent on the new documents, re-run the OLD
    eval set and report which cases broke (and whether the documents explain it)."""
    from utils.textmatch import fact_score

    agent_dir = Path(agent_dir).resolve()
    old_def = AgentDefinition.model_validate(load_json(agent_dir / "agent.json"))
    req = Requirements.model_validate(load_json(agent_dir / "requirements.json"))
    evalset = EvalSet.model_validate(load_json(agent_dir / "evals.json"))
    old_card = Scorecard.model_validate(load_json(agent_dir / "scorecard_final.json"))
    ts = datetime.now().strftime("%Y%m%d-%H%M%S")
    out_dir = agent_dir / "regression" / ts
    out_dir.mkdir(parents=True, exist_ok=True)
    tracker = UsageTracker(budget_tokens=settings.token_budget)
    llm = LLMClient(tracker)
    docs = load_folder(new_documents)
    if not docs:
        raise ValueError("no readable documents")
    kb = KnowledgeBase.build(docs, old_def.knowledge_base.chunk_size, old_def.knowledge_base.chunk_overlap, old_def.knowledge_base.embedding_model)
    # re-check groundability against the new documents using the approved requirements
    req_all = req.model_copy(update={"must_answer_topics": req.must_answer_topics + [t for t in req.unsupported_topics if t not in req.must_answer_topics]})
    ground = groundability_agent.assess(llm, req_all, kb, docs)
    knowledge = generator_agent.copy_knowledge(docs, out_dir)
    tools, rejected = generator_agent.select_tools(llm, load_json(agent_dir / "state.json", {}).get("brief", req.purpose), req, docs)
    new_def = old_def.model_copy(deep=True)  # keep the tuned prompt/retrieval, regenerate knowledge-dependent parts
    new_def.version = old_def.version + 1
    new_def.knowledge_base.documents = knowledge
    new_def.tools, new_def.rejected_tools = tools, rejected
    new_def.policies.answer_topics = ground.supported + ground.partial
    new_def.policies.unsupported_topics = ground.unsupported
    new_def.system_prompt = generator_agent.render_system_prompt(new_def)
    save_json(out_dir / "agent.json", new_def)
    save_json(out_dir / "groundability.json", ground)
    runner = ChatRunner(load_agent(definition=new_def, agent_dir=out_dir), llm)
    card = build_scorecard(run_eval(runner, llm, evalset.cases), 0, new_def.version, label="regression")
    save_json(out_dir / "scorecard.json", card)
    old = {r.case_id: r.passed for r in old_card.results}
    all_text = "\n".join(d.text for d in docs)
    case_by_id = {c.id: c for c in evalset.cases}
    broke, fixed = [], []
    for r in card.results:
        was = old.get(r.case_id)
        if was and not r.passed:
            c = case_by_id[r.case_id]
            missing = [f for f in c.expected_facts if fact_score(f, all_text) < 0.7]
            cause = f"documents changed: expected fact(s) no longer in the documents: {missing}" if missing else "agent regression: expected facts still present in the documents"
            broke.append({"case_id": r.case_id, "question": r.question, "failure_class": r.failure_class, "reason": r.failure_reason, "cause": cause})
        elif was is False and r.passed:
            fixed.append(r.case_id)
    result = {
        "agent_id": old_def.agent_id,
        "old_score": old_card.score,
        "new_score": card.score,
        "broke": broke,
        "fixed": fixed,
        "groundability_changes": {"now_unsupported": ground.unsupported, "now_supported": ground.supported},
        "documents": [d.filename for d in docs],
        "usage": tracker.snapshot(),
        "out_dir": str(out_dir),
    }
    save_json(out_dir / "regression.json", result)
    md = [f"# Regression report - {old_def.agent_name}", "", f"Old score: {old_card.score}% -> new score: {card.score}%", "", "## Broke", ""]
    md += [f"- {b['case_id']}: {b['question']} - {b['failure_class']}: {b['cause']}" for b in broke] or ["- nothing broke"]
    md += ["", "## Newly passing", "", ", ".join(fixed) or "none"]
    save_text(out_dir / "regression.md", "\n".join(md) + "\n")
    return result


__all__ = ["FactoryWorkflow", "regression", "STAGES"]
