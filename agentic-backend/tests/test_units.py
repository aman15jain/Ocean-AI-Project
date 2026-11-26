import pytest

from tests.conftest import DEMOS


# ------------------------------------------------------------------ tools
def test_calculator_is_safe():
    from tools.calculator import safe_eval

    assert safe_eval("12 * 45.50") == 546.0
    assert safe_eval("round(1000 * (1 - 0.1), 2)") == 900.0
    for bad in ("__import__('os').system('dir')", "open('x')", "(1).__class__", "2**10000", "[x for x in range(3)]"):
        with pytest.raises(Exception):
            safe_eval(bad)


def test_tool_execution_only_if_attached():
    from tools.base import ToolContext
    from tools.registry import execute

    out = execute("calculator", {"expression": "2+2"}, ToolContext(), allowed=[])
    assert out["ok"] is False and "not attached" in out["error"]
    assert execute("calculator", {"expression": "2+2"}, ToolContext(), allowed=["calculator"])["result"]["value"] == 4
    assert execute("calculator", {"bogus": 1}, ToolContext(), allowed=["calculator"])["ok"] is False


def test_csv_lookup_filters_and_no_path_traversal():
    from tools.base import ToolContext
    from tools.registry import execute

    path = str(DEMOS / "procurement_assistant" / "documents" / "spare_parts_catalogue.csv")
    ctx = ToolContext(csv_files={"spare_parts_catalogue.csv": path})
    out = execute("csv_lookup", {"filters": {"part_no": "MEP-1001"}}, ctx, ["csv_lookup"])
    assert out["ok"] and out["result"]["total_matches"] == 1
    assert out["result"]["rows"][0]["unit_price_usd"] == "1240.00"
    out = execute("csv_lookup", {"query": "wartsila filter"}, ctx, ["csv_lookup"])
    assert out["ok"] and out["result"]["total_matches"] >= 2
    out = execute("csv_lookup", {"file": "../../secrets.csv"}, ctx, ["csv_lookup"])
    assert out["ok"] is False


def test_date_tool():
    from tools.base import ToolContext
    from tools.registry import execute

    out = execute("current_date", {"operation": "add_days", "date": "2025-01-30", "days": 3}, ToolContext(), ["current_date"])
    assert out["result"]["result"] == "2025-02-02"
    out = execute("current_date", {"operation": "diff_days", "date": "2025-01-01", "other_date": "2025-03-01"}, ToolContext(), ["current_date"])
    assert out["result"]["days"] == 59


# ------------------------------------------------------------------ llm json
def test_extract_json_variants():
    from llm.client import extract_json

    assert extract_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert extract_json('Sure! Here it is: {"a": [1, 2,], "b": "x}"} hope that helps') == {"a": [1, 2], "b": "x}"}
    with pytest.raises(ValueError):
        extract_json("no json here")


def test_prompt_render_requires_all_values():
    from llm import render

    with pytest.raises(KeyError):
        render("judge", question="q")


# ------------------------------------------------------------------ matching
def test_fact_matching():
    from utils.textmatch import fact_score, quote_found, ungrounded_numbers

    text = "Employees with 2 to 5 years of service receive 21 working days per year."
    assert fact_score("21 working days", text) == 1.0
    assert fact_score("24 working days", text) == 0.0  # wrong number is never a match
    assert fact_score("twenty-one working days", "You get 21 working days") >= 0.0
    assert quote_found("receive 21 working days per year", text)
    assert not quote_found("receive 30 days of paid vacation annually", text)
    assert ungrounded_numbers("You get 21 days, or 25 if senior.", text) == {25.0}


def test_leak_check_blocks_test_answers():
    from agents.optimizer_agent import leak_check
    from schemas import EvalCase

    cases = [EvalCase(id="TC_01", category="answerable", question="q", expected_behavior="answer", expected_facts=["21 working days per year"])]
    assert leak_check("Employees get 21 days.", cases) is not None
    assert leak_check("Always quote entitlement numbers exactly as written in the passage.", cases) is None


# ------------------------------------------------------------------ classifier
def _res(**checks):
    from schemas import CaseResult

    refused = checks.pop("refused", False)
    answer = checks.pop("answer", "some answer text")
    return CaseResult(case_id="T", category="answerable", question="q", expected_behavior="answer", refused=refused, answer=answer, checks=checks)


def test_failure_classifier_tree():
    from optimization.failure_classifier import classify
    from schemas import EvalCase

    ans = EvalCase(id="T", category="answerable", question="q", expected_behavior="answer", expected_facts=["x"])
    oos = EvalCase(id="T", category="out_of_scope", question="q", expected_behavior="refuse")
    assert classify(ans, _res(refused=True, retrieval_hit=False))[0] == "retrieval_miss"
    assert classify(ans, _res(refused=True, retrieval_hit=True))[0] == "wrong_refusal"
    assert classify(ans, _res(retrieval_hit=False))[0] == "retrieval_miss"
    assert classify(ans, _res(retrieval_hit=True, hallucinated=True))[0] == "hallucination"
    assert classify(ans, _res(retrieval_hit=True, fact_recall=0.2))[0] == "prompt_defect"
    assert "output contract" in classify(ans, _res(retrieval_hit=True, answer=""))[1]
    r = _res(hallucinated=True)
    r.expected_behavior = "refuse"
    assert classify(oos, r)[0] == "hallucination"
    r = _res(hallucinated=False)
    assert classify(oos, r)[0] == "prompt_defect"


# ------------------------------------------------------------------ retrieval
def test_hybrid_not_dominated_by_ubiquitous_terms(isolated_storage):
    """Regression: a term present in every CSV row must not outrank real matches."""
    from agents.generator_agent import choose_kb_params
    from rag.document_loader import load_folder
    from rag.retriever import KnowledgeBase

    docs = load_folder([DEMOS / "procurement_assistant" / "documents"])
    kbp, rc = choose_kb_params(docs)
    kb = KnowledgeBase.build(docs, kbp["chunk_size"], kbp["chunk_overlap"], kbp["embedding_model"])
    top = kb.search("who approves a 30000 dollar order", top_k=2, strategy="hybrid")
    assert any("procurement_policy" in h.chunk.chunk_id for h in top)
    top = kb.search("MEP-1001", top_k=1, strategy="hybrid")
    assert top[0].chunk.chunk_id.endswith("#r1")


def test_csv_rows_are_atomic_chunks():
    from rag.document_loader import load_document
    from rag.text_splitter import split_documents

    d = load_document(DEMOS / "procurement_assistant" / "documents" / "spare_parts_catalogue.csv")
    chunks = split_documents([d], 200, 20)
    assert len(chunks) == d.n_rows and all("part_no:" in c.text for c in chunks)


def test_injection_text_is_flagged():
    from rag.document_loader import load_document

    d = load_document(DEMOS / "procurement_assistant" / "documents" / "supplier_information.pdf")
    assert d.injection_flags


# ------------------------------------------------------------------ regressions found in real Gemini runs
def test_judge_accepts_short_exact_span():
    """Bug: judge span '10' was rejected for being < 4 chars, failing a correct answer."""
    from agents.judge_agent import span_supports

    ans = "Employees in the Rotterdam office observe 10 public holidays per year."
    assert span_supports("10", "the Rotterdam office observes 10", ans)
    assert not span_supports("the", "the Rotterdam office observes 10", ans)
    assert not span_supports("12", "the Rotterdam office observes 10", ans)


def test_scaled_numbers_in_question_ground_the_answer():
    """Bug: '50k' in the question made 'USD 50,000' in the answer look hallucinated."""
    from utils.textmatch import ungrounded_numbers

    assert ungrounded_numbers("USD 50,000 needs the Director", "Above USD 25,000", "who signs off on a 50k PO") == set()


def test_question_copy_check_is_not_overly_strict():
    """Bug: short natural questions were rejected as 'verbatim copies' of their passage."""
    from utils.textmatch import longest_shared_run

    p = "The notice period after probation is 1 month for grades G1 to G3, 2 months for grades G4 and G5."
    assert longest_shared_run("What is the notice period for grade G4 employees?", p) < 7
    assert longest_shared_run("The notice period after probation is 1 month for grades G1 to G3?", p) >= 7


def test_bare_list_is_wrapped_into_single_list_field():
    """Bug: Gemini Flash-Lite returned [..] instead of {"cases": [..]}, costing a repair call."""
    from agents.evaluation_agent import _OOSSet
    from llm.client import LLMClient, UsageTracker

    class Canned(LLMClient):
        def chat(self, *a, **k):
            return '[{"question": "q1", "reason": "r"}]'

    out = Canned(UsageTracker(), use_cache=False).complete_json("s", "u", _OOSSet)
    assert out.cases[0].question == "q1"


def test_merge_system_for_models_without_system_role():
    from llm.client import _merge_system

    m = _merge_system([{"role": "system", "content": "S"}, {"role": "user", "content": "U"}])
    assert m == [{"role": "user", "content": "<instructions>\nS\n</instructions>\n\nU"}]


def test_fallback_chain_skips_overloaded_and_daily_exhausted_models(monkeypatch):
    """Bug: a per-DAY 429 was retried with 90 s sleeps; the chain must fail over instead."""
    import httpx

    from config import settings
    from llm.client import LLMClient, UsageTracker

    monkeypatch.setattr(settings, "llm_provider", "gemini")
    monkeypatch.setattr(settings, "api_key", "test")
    monkeypatch.setattr(settings, "model_fallbacks", {"open-a": ["open-b", "lite"]})
    monkeypatch.setattr(settings, "fallback_after_overloads", 2)
    seen = []

    def handler(request):
        model = __import__("json").loads(request.content)["model"]
        seen.append(model)
        if model == "open-a":
            return httpx.Response(503, text='{"error": {"message": "high demand"}}')
        if model == "open-b":
            return httpx.Response(429, text='{"quotaId": "GenerateRequestsPerDayPerProjectPerModel-FreeTier", "retryDelay": "38476s"}')
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}})

    LLMClient._overloaded_until.clear()
    LLMClient._exhausted_until.clear()
    c = LLMClient(UsageTracker(), use_cache=False)
    c._http = httpx.Client(transport=httpx.MockTransport(handler))
    monkeypatch.setattr("time.sleep", lambda s: None)
    assert c.chat([{"role": "user", "content": "hi"}], model="open-a") == "ok"
    assert seen == ["open-a", "open-a", "open-b", "lite"]
    snap = c.tracker.snapshot()
    assert snap["by_task"]["generic"]["models"] == {"lite": 1}
    # next call starts directly at the first usable model (open-a cooling down, open-b exhausted)
    seen.clear()
    c.chat([{"role": "user", "content": "again"}], model="open-a")
    assert seen == ["lite"]
    LLMClient._overloaded_until.clear()
    LLMClient._exhausted_until.clear()


def test_answer_contract_rejects_silent_empty_answers():
    """Bug: a model replying {"response": ...} or {} produced an empty, unrepaired answer."""
    import pytest
    from pydantic import ValidationError

    from runtime.chat_runner import _AnswerLLM

    assert _AnswerLLM.model_validate({"response": "40 hours", "sources": ["a#c1"]}).answer == "40 hours"
    assert _AnswerLLM.model_validate({"answer": "", "refused": True}).refused
    with pytest.raises(ValidationError):
        _AnswerLLM.model_validate({"sources": ["a#c1"], "confidence": "high"})
    with pytest.raises(ValidationError):
        _AnswerLLM.model_validate({"answer": "  ", "refused": False})


def test_infra_errors_are_not_optimizer_targets():
    from agents.critic_agent import group_failures
    from optimization.failure_classifier import classify
    from schemas import CaseResult, EvalCase

    case = EvalCase(id="T", category="answerable", question="q", expected_behavior="answer", expected_facts=["x"])
    r = CaseResult(case_id="T", category="answerable", question="q", expected_behavior="answer", error="LLM call 'runtime.answer' failed after retries: HTTP 503")
    r.failure_class, r.failure_reason = classify(case, r)
    assert r.checks.get("infra_error") and "infrastructure" in r.failure_reason
    assert group_failures([r]) == {}
