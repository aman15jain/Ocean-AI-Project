"""Targeted fixes. Each failure category has an escalation ladder of *small* patches to
the declarative definition; the next rung is chosen from measured evidence (e.g. at
which rank the evidence chunk actually sits). Nothing is regenerated from scratch.
"""
from __future__ import annotations

import logging

from agents.critic_agent import group_failures
from agents.generator_agent import render_system_prompt
from agents.optimizer_agent import write_rule
from config import load_factory_policy
from llm import LLMClient
from runtime.agent_loader import LoadedAgent
from schemas import AgentDefinition, CaseResult, ChangeLogEntry, EvalCase, Scorecard
from utils.textmatch import fact_score

log = logging.getLogger("forge.optimizer")
MAX_RULES = 6


def evidence_rank(agent: LoadedAgent, case: EvalCase, strategy: str, depth: int = 30) -> int | None:
    """1-based rank at which a passage holding the case's evidence appears (None if absent)."""
    thr = load_factory_policy()["fact_match_threshold"]
    ev_ids = {e.chunk_id for e in case.evidence}
    hits = agent.kb.search(case.question, top_k=depth, strategy=strategy, depth=depth)
    need = max(1, (len(case.expected_facts) + 1) // 2)
    for h in hits:
        if h.chunk.chunk_id in ev_ids:
            return h.rank
        if case.expected_facts and sum(fact_score(f, h.chunk.text) >= thr for f in case.expected_facts) >= need:
            return h.rank
    return None


def _evidence_in_single_chunk(agent: LoadedAgent, case: EvalCase) -> bool:
    thr = load_factory_policy()["fact_match_threshold"]
    return any(all(fact_score(f, c.text) >= thr for f in case.expected_facts) for c in agent.kb.chunks) if case.expected_facts else True


class Optimizer:
    def __init__(self, llm: LLMClient, cases: list[EvalCase]):
        self.llm = llm
        self.cases = cases
        self.by_id = {c.id: c for c in cases}
        self.policy = load_factory_policy()
        self.used: set[str] = set()

    # ------------------------------------------------------------------
    def plan_and_apply(self, defn: AgentDefinition, agent: LoadedAgent, card: Scorecard, iteration: int, diagnoses: dict) -> tuple[AgentDefinition, list[ChangeLogEntry]]:
        new = defn.model_copy(deep=True)
        groups = group_failures(card.results)
        changes: list[ChangeLogEntry] = []
        for cat in sorted(groups, key=lambda k: -len(groups[k])):
            failing = groups[cat]
            diag = diagnoses.get(cat, {})
            fn = getattr(self, f"_fix_{cat}")
            entry = fn(new, agent, failing, iteration, diag.get("root_cause", ""))
            if entry is not None:
                entry.addressed_failures = [r.case_id for r in failing]
                entry.score_before = card.score
                changes.append(entry)
        if any(c.fix_type != "none" for c in changes):
            new.version = defn.version + 1
            new.system_prompt = render_system_prompt(new)
        return new, changes

    def _entry(self, iteration, cat, problem, root, fix, fix_type, path, before, after) -> ChangeLogEntry:
        return ChangeLogEntry(iteration=iteration, failure_category=cat, problem=problem, root_cause=root, fix=fix, fix_type=fix_type, config_path=path, before=before, after=after)

    def _add_rule(self, new: AgentDefinition, cat: str, failing: list[CaseResult], iteration: int, root: str, problem: str, fix_type: str) -> ChangeLogEntry:
        rules = new.prompt_sections.additional_rules
        if len(rules) >= MAX_RULES:
            return self._entry(iteration, cat, problem, root, f"no change: rule budget ({MAX_RULES}) exhausted", "none", "prompt_sections.additional_rules", None, None)
        rule, why, rejections = write_rule(self.llm, cat, root or problem, rules, failing, self.by_id, self.cases)
        if not rule:
            return self._entry(iteration, cat, problem, root, "no change: no acceptable rule (" + "; ".join(rejections)[:300] + ")", "none", "prompt_sections.additional_rules", None, None)
        before = list(rules)
        rules.append(rule)
        e = self._entry(iteration, cat, problem, root, f"added prompt rule: \"{rule}\" ({why})", fix_type, "prompt_sections.additional_rules", before, list(rules))
        if rejections:
            e.outcome = "earlier proposals rejected: " + "; ".join(rejections)[:300]
        return e

    # ------------------------------------------------------------------ categories
    def _fix_retrieval_miss(self, new: AgentDefinition, agent: LoadedAgent, failing, iteration, root):
        pol = self.policy["retrieval"]
        r = new.retrieval
        cases = [self.by_id[f.case_id] for f in failing]
        ranks_cur = [evidence_rank(agent, c, r.strategy) for c in cases]
        ranks_hyb = [evidence_rank(agent, c, "hybrid") for c in cases] if r.strategy != "hybrid" else ranks_cur
        diag = f"evidence ranks with {r.strategy}: {ranks_cur}; with hybrid: {ranks_hyb} (top_k={r.top_k})"
        problem = f"{len(failing)} case(s) failed because the evidence passage was not in the retrieved context. {diag}"
        reachable = [k for k in ranks_cur if k is not None and r.top_k < k <= pol["max_top_k"]]
        if reachable and r.top_k < pol["max_top_k"]:
            new_k = min(pol["max_top_k"], max(reachable))
            before = r.top_k
            r.top_k = new_k
            self.used.add("raise_top_k")
            return self._entry(iteration, "retrieval_miss", problem, root, f"raised retrieval top_k from {before} to {new_k} (evidence found at ranks {sorted(reachable)})", "raise_top_k", "retrieval.top_k", before, new_k)
        hyb_found = sum(1 for k in ranks_hyb if k is not None and k <= pol["max_top_k"])
        cur_found = sum(1 for k in ranks_cur if k is not None and k <= pol["max_top_k"])
        if "hybrid_search" not in self.used and r.strategy != "hybrid" and hyb_found > cur_found:
            self.used.add("hybrid_search")
            r.strategy = "hybrid"
            return self._entry(iteration, "retrieval_miss", problem, root, f"switched retrieval from dense to hybrid (dense+BM25, RRF): finds evidence for {hyb_found} vs {cur_found} cases", "hybrid_search", "retrieval.strategy", "dense", "hybrid")
        if "rechunk" not in self.used:
            self.used.add("rechunk")
            kb = new.knowledge_base
            split = sum(1 for c in cases if not _evidence_in_single_chunk(agent, c))
            before = {"chunk_size": kb.chunk_size, "chunk_overlap": kb.chunk_overlap}
            if split:
                kb.chunk_size = min(pol["max_chunk_size"] + 400, int(kb.chunk_size * 1.5))
                kb.chunk_overlap = int(kb.chunk_size * 0.2)
                why = f"{split} case(s) have evidence split across chunk boundaries -> larger chunks with more overlap"
            else:
                kb.chunk_size = max(pol["min_chunk_size"], int(kb.chunk_size * 0.7))
                kb.chunk_overlap = int(kb.chunk_size * 0.15)
                why = "evidence exists in single chunks but ranks low -> smaller, more focused chunks"
            return self._entry(iteration, "retrieval_miss", problem, root, f"re-chunked knowledge base: {why}", "rechunk", "knowledge_base.chunk_size", before, {"chunk_size": kb.chunk_size, "chunk_overlap": kb.chunk_overlap})
        if "query_rewrite" not in self.used and not r.query_rewrite:
            self.used.add("query_rewrite")
            r.query_rewrite = True
            return self._entry(iteration, "retrieval_miss", problem, root, "enabled LLM query rewriting (multi-query retrieval with synonyms/formal terms)", "query_rewrite", "retrieval.query_rewrite", False, True)
        return self._entry(iteration, "retrieval_miss", problem, root, "no change: retrieval fix ladder exhausted", "none", "retrieval", None, None)

    def _fix_hallucination(self, new: AgentDefinition, agent, failing, iteration, root):
        problem = f"{len(failing)} answer(s) contained content not supported by the retrieved passages or tool results."
        if "grounding_rule" not in self.used:
            self.used.add("grounding_rule")
            return self._add_rule(new, "hallucination", failing, iteration, root, problem, "grounding_rule")
        if not new.policies.strict_grounding:
            new.policies.strict_grounding = True
            return self._entry(iteration, "hallucination", problem, root, "enabled strict grounding (every number/name must appear verbatim in context; runtime downgrades confidence otherwise)", "strict_grounding", "policies.strict_grounding", False, True)
        if new.generation.temperature > 0:
            before = new.generation.temperature
            new.generation.temperature = 0.0
            return self._entry(iteration, "hallucination", problem, root, f"lowered generation temperature {before} -> 0.0", "temperature_zero", "generation.temperature", before, 0.0)
        return self._entry(iteration, "hallucination", problem, root, "no change: hallucination fix ladder exhausted", "none", "policies", None, None)

    def _fix_wrong_refusal(self, new: AgentDefinition, agent, failing, iteration, root):
        problem = f"{len(failing)} answerable question(s) were refused although the evidence was retrieved."
        gate = [f for f in failing if f.checks.get("refusal_source") == "relevance_gate"]
        if gate and "lower_relevance_threshold" not in self.used:
            self.used.add("lower_relevance_threshold")
            before = new.retrieval.min_relevance
            new.retrieval.min_relevance = round(before / 2, 3)
            return self._entry(iteration, "wrong_refusal", problem, root, f"lowered relevance gate {before} -> {new.retrieval.min_relevance} ({len(gate)} refusals came from the gate)", "lower_relevance_threshold", "retrieval.min_relevance", before, new.retrieval.min_relevance)
        if not new.policies.partial_answers:
            new.policies.partial_answers = True
            return self._entry(iteration, "wrong_refusal", problem, root, "enabled partial answers (answer the covered part, state what is missing)", "partial_answers", "policies.partial_answers", False, True)
        return self._add_rule(new, "wrong_refusal", failing, iteration, root, problem, "partial_answer_rule")

    def _fix_prompt_defect(self, new: AgentDefinition, agent, failing, iteration, root):
        problem = f"{len(failing)} case(s) failed with evidence in context: " + "; ".join(sorted({f.failure_reason.split(':')[0] for f in failing}))[:300]
        return self._add_rule(new, "prompt_defect", failing, iteration, root, problem, "prompt_rule")
