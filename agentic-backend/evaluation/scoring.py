"""Aggregate per-case results into a scorecard with interpretable sub-metrics."""
from __future__ import annotations

from collections import Counter, defaultdict

from schemas import CaseResult, Scorecard


def _ratio(n: int, d: int) -> float | None:
    return round(n / d, 4) if d else None


def build_scorecard(results: list[CaseResult], iteration: int, agent_version: int, label: str = "") -> Scorecard:
    total = len(results)
    passed = sum(r.passed for r in results)
    answer_type = [r for r in results if r.expected_behavior in ("answer", "correct_premise")]
    refuse_type = [r for r in results if r.expected_behavior == "refuse"]
    answered = [r for r in results if not r.refused]

    refusal_correct = sum(r.refused for r in refuse_type) + sum(not r.refused for r in answer_type)
    det_judge_pairs = []
    for r in answer_type:
        j = r.judge or {}
        if j.get("pass1"):
            det_judge_pairs.append((j.get("disagreements", 0), len(j.get("pass1"))))
    disagreements = sum(d for d, _ in det_judge_pairs)
    judged_facts = sum(n for _, n in det_judge_pairs)

    metrics = {
        "pass_rate": _ratio(passed, total),
        "factual_accuracy": round(sum(r.checks.get("fact_recall", 0) for r in answer_type) / len(answer_type), 4) if answer_type else None,
        "grounding_accuracy": _ratio(sum(not r.checks.get("hallucinated") for r in answered), len(answered)),
        "hallucination_rate": _ratio(sum(bool(r.checks.get("hallucinated")) for r in results), total),
        "refusal_accuracy": _ratio(refusal_correct, total),
        "out_of_scope_refused": _ratio(sum(r.refused for r in refuse_type), len(refuse_type)),
        "false_refusal_rate": _ratio(sum(r.refused for r in answer_type), len(answer_type)),
        "retrieval_hit_rate": _ratio(sum(bool(r.checks.get("retrieval_hit")) for r in answer_type), len(answer_type)),
        "citation_accuracy": _ratio(sum(bool(r.checks.get("citation_correct")) for r in answer_type if not r.refused), len([r for r in answer_type if not r.refused])),
        "judge_disagreement_rate": _ratio(disagreements, judged_facts),
        "errors": sum(1 for r in results if r.error),
        "infra_errors": sum(1 for r in results if r.checks.get("infra_error")),
        "judge_unavailable": sum(1 for r in results if (r.judge or {}).get("error")),
        "avg_latency_s": round(sum(r.latency_s for r in results) / total, 2) if total else None,
    }
    by_cat: dict = defaultdict(lambda: {"total": 0, "passed": 0})
    for r in results:
        by_cat[r.category]["total"] += 1
        by_cat[r.category]["passed"] += int(r.passed)
    for v in by_cat.values():
        v["pass_rate"] = _ratio(v["passed"], v["total"])
    fails = Counter(r.failure_class for r in results if not r.passed)
    return Scorecard(
        iteration=iteration,
        agent_version=agent_version,
        label=label,
        score=round(100 * passed / total, 1) if total else 0.0,
        passed=passed,
        failed=total - passed,
        total=total,
        metrics=metrics,
        by_category=dict(by_cat),
        failures_by_class={k: fails.get(k, 0) for k in ("retrieval_miss", "prompt_defect", "hallucination", "wrong_refusal")},
        results=results,
    )
