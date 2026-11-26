"""Optimizer (LLM part): writes one targeted prompt rule, which is then checked for
answer leakage and size before it may be applied."""
from __future__ import annotations

from pydantic import BaseModel

from llm import LLMClient, LLMError, render
from schemas import CaseResult, EvalCase
from utils.textmatch import fact_score, numbers


class _Rule(BaseModel):
    rule: str
    rationale: str = ""


def leak_check(rule: str, cases: list[EvalCase]) -> str | None:
    """Return a reason if the rule leaks test answers (overfitting to the eval set)."""
    rule_nums = {n for n in numbers(rule) if not (n.is_integer() and n <= 3)}
    for c in cases:
        for f in c.expected_facts:
            fnums = {n for n in numbers(f) if not (n.is_integer() and n <= 3)}
            if fnums and fnums & rule_nums:
                return f"contains number(s) {sorted(fnums & rule_nums)} from expected answer of {c.id}"
            if len(f.split()) >= 3 and fact_score(f, rule) >= 0.85:
                return f"contains expected fact of {c.id}: '{f[:60]}'"
    if len(rule.split()) > 70:
        return "rule too long (> 70 words)"
    return None


def write_rule(llm: LLMClient, category: str, root_cause: str, existing: list[str], failing: list[CaseResult], cases_by_id: dict[str, EvalCase], all_cases: list[EvalCase]) -> tuple[str | None, str, list[str]]:
    """Returns (rule or None, rationale, rejection log)."""
    examples = []
    for r in failing[:5]:
        c = cases_by_id[r.case_id]
        expected = "refuse" if c.expected_behavior == "refuse" else ("correct the false premise" if c.expected_behavior == "correct_premise" else "answer with the facts from the documents")
        did = "refused" if r.refused else f"answered: {r.answer[:200]!r}"
        examples.append(f"- Q: {r.question[:200]} -> {did} -> expected: {expected}. Signal: {r.failure_reason}")
    rejections = []
    feedback = ""
    for _ in range(2):
        system, user = render(
            "optimization_rule",
            category=category,
            root_cause=root_cause + feedback,
            existing_rules="\n".join(f"- {r}" for r in existing) or "(none)",
            examples="\n".join(examples),
        )
        try:
            out = llm.complete_json(system, user, _Rule, task="optimizer.rule", temperature=0.2, max_tokens=300)
        except LLMError as e:
            rejections.append(f"LLM error: {e}")
            return None, "", rejections
        rule = out.rule.strip()
        why = leak_check(rule, all_cases)
        if not rule:
            why = "empty rule"
        if why is None and any(fact_score(rule, ex) >= 0.9 for ex in existing):
            why = "duplicates an existing rule"
        if why is None:
            return rule, out.rationale, rejections
        rejections.append(f"rejected rule '{rule[:120]}': {why}")
        feedback = f"\n(Previous attempt was rejected: {why}. Write a general rule without specifics.)"
    return None, "", rejections
