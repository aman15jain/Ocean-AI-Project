"""Agent Generator: requirements + documents -> declarative AgentDefinition.

* Retrieval parameters are derived deterministically from document statistics (explainable).
* Tools are proposed by the LLM but must pass three mechanical gates: registry membership,
  the tool's own precondition, and a verbatim requirement quote that is semantically
  related to the tool's purpose. Rejected proposals are recorded in the definition.
* The role-specific prompt is LLM-written (several candidates for the tournament); the
  grounding / refusal / security / output sections are a fixed, versioned template.
"""
from __future__ import annotations

import json
import re
import shutil
import statistics
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from pydantic import BaseModel, Field

from config import load_factory_policy, settings
from llm import LLMClient, prompt_hash, render, render_text
from rag.document_loader import LoadedDocument
from rag.embeddings import embed
from schemas import (
    AgentDefinition,
    GenerationConfig,
    GroundabilityReport,
    KnowledgeBaseConfig,
    KnowledgeDoc,
    Policies,
    PromptSections,
    Requirements,
    RetrievalConfig,
    ToolBinding,
)
from tools.registry import REGISTRY, registry_specs
from utils.textmatch import fact_score

OUTPUT_CONTRACT = {
    "type": "object",
    "required": ["answer", "sources", "confidence", "refused"],
    "properties": {
        "answer": {"type": "string", "description": "Answer text shown to the user"},
        "sources": {"type": "array", "items": {"type": "string"}, "description": "Passage ids used (doc#chunk)"},
        "confidence": {"type": "string", "enum": ["high", "medium", "low"]},
        "refused": {"type": "boolean"},
        "refusal_reason": {"type": "string"},
        "tool_calls": {"type": "array", "description": "Tools executed by the runtime (added by the runner)"},
    },
}

PROMPT_STYLES = [
    ("concise", "Concise and directive: short imperative rules, no explanations."),
    ("explanatory", "Explanatory: each rule states briefly WHY, with emphasis on conditions, exceptions and eligibility."),
    ("procedural", "Procedural checklist: a numbered step-by-step answering procedure the assistant follows for every question."),
]


# ------------------------------------------------------------- retrieval
_CODE_RE = re.compile(r"\b[A-Z]{1,5}[-_/]?\d{2,}[A-Z0-9-]*\b")


def choose_kb_params(docs: list[LoadedDocument]) -> tuple[dict, RetrievalConfig]:
    pol = load_factory_policy()["retrieval"]
    text_docs = [d for d in docs if d.doc_type != "csv"]
    paras = [len(p) for d in text_docs for p in re.split(r"\n\s*\n", d.text) if len(p.strip()) > 40]
    sentences = [len(s) for d in text_docs for s in re.split(r"(?<=[.!?])\s+", d.text) if len(s.strip()) > 20]
    median_para = int(statistics.median(paras)) if paras else 0
    median_sent = int(statistics.median(sentences)) if sentences else 120
    if paras and len(paras) >= 3 * max(1, len(text_docs)) and median_para <= 1200:
        target, basis = median_para * 2.5, f"median paragraph length {median_para} chars"
    else:  # no usable paragraph structure (e.g. flattened PDFs): size by sentences
        target, basis = median_sent * 6, f"no paragraph structure; median sentence {median_sent} chars"
    chunk_size = int(min(pol["max_chunk_size"], max(pol["min_chunk_size"], round(target / 50) * 50)))
    overlap = int(round(chunk_size * 0.15 / 10) * 10)
    has_csv = any(d.doc_type == "csv" for d in docs)
    code_hits = sum(len(_CODE_RE.findall(d.text[:20000])) for d in docs)
    strategy = "hybrid" if (has_csv or code_hits >= 10) else "dense"
    top_k = pol["default_top_k"] + (1 if len(docs) >= 3 else 0) + (1 if has_csv else 0)
    reasons = [
        f"{basis} -> chunk_size {chunk_size} with {overlap} overlap",
        f"{'CSV present' if has_csv else 'no CSV'}, {code_hits} identifier-like codes -> {strategy} retrieval",
        f"{len(docs)} documents -> top_k {top_k}",
    ]
    kb = {"chunk_size": chunk_size, "chunk_overlap": overlap, "embedding_model": settings.embedding_model, "rationale": "; ".join(reasons[:1])}
    rc = RetrievalConfig(strategy=strategy, top_k=top_k, min_relevance=pol["default_min_relevance"], rationale="; ".join(reasons[1:]))
    return kb, rc


# ------------------------------------------------------------- tools
class _ToolDecision(BaseModel):
    tool: str
    attach: bool = False
    requirement_quote: str = ""
    justification: str = ""


class _ToolDecisions(BaseModel):
    decisions: list[_ToolDecision] = Field(default_factory=list)


def select_tools(llm: LLMClient, brief: str, req: Requirements, docs: list[LoadedDocument]) -> tuple[list[ToolBinding], list[dict]]:
    ctx = {"documents": [{"filename": d.filename, "doc_type": d.doc_type} for d in docs]}
    req_text = json.dumps(req.model_dump(include={"purpose", "scope", "must_answer_topics", "capabilities"}), indent=1)
    system, user = render(
        "tool_selection",
        brief=brief.strip(),
        requirements=req_text,
        doc_types=", ".join(sorted({f"{d.filename} ({d.doc_type})" for d in docs})),
        registry=json.dumps([{k: s[k] for k in ("name", "description", "when_to_use")} for s in registry_specs()], indent=1),
    )
    decisions = llm.complete_json(system, user, _ToolDecisions, task="generator.tools", max_tokens=1200).decisions
    source_text = brief + "\n" + req_text
    attached, rejected = [], []
    seen = set()
    for d in decisions:
        name = d.tool.strip()
        if name in seen:
            continue
        seen.add(name)
        if not d.attach:
            rejected.append({"tool": name, "reason": f"not needed: {d.justification}", "proposed_by_llm": False})
            continue
        if name not in REGISTRY:
            rejected.append({"tool": name, "reason": "not in registry", "proposed_by_llm": True})
            continue
        tool = REGISTRY[name]
        ok, why = tool.precondition(ctx)
        if not ok:
            rejected.append({"tool": name, "reason": f"precondition failed: {why}", "proposed_by_llm": True})
            continue
        quote = d.requirement_quote.strip()
        if not quote or fact_score(quote, source_text) < 0.7:
            rejected.append({"tool": name, "reason": f"requirement quote not found in brief/requirements: '{quote[:80]}'", "proposed_by_llm": True})
            continue
        ql = quote.lower()
        cue = next((c for c in tool.intent_cues if c in ql), None)
        rel = float(embed([quote])[0] @ embed([tool.when_to_use + " " + tool.description])[0])
        if cue is None and rel < 0.35:
            rejected.append({"tool": name, "reason": f"quoted requirement does not express a need for this tool (no intent cue, similarity {rel:.2f})", "proposed_by_llm": True})
            continue
        attached.append(ToolBinding(name=name, justification=d.justification.strip(), requirement=quote))
    for name in REGISTRY:
        if name not in seen:
            rejected.append({"tool": name, "reason": "no decision returned - not attached (fail closed)", "proposed_by_llm": False})
    return attached, rejected


# ------------------------------------------------------------- prompt
class _PromptLLM(BaseModel):
    persona: str
    responsibilities: list[str] = Field(default_factory=list)
    instructions: list[str] = Field(default_factory=list)
    style: str = ""


def generate_prompt_candidates(llm: LLMClient, req: Requirements, ground: GroundabilityReport, n: int) -> list[dict]:
    req_json = json.dumps(
        req.model_dump(include={"agent_name", "purpose", "audience", "tone", "scope", "must_answer_topics", "must_refuse_topics", "capabilities"}),
        indent=1,
    )

    def one(style):
        key, desc = style
        system, user = render(
            "system_prompt_generation",
            style=desc,
            requirements=req_json,
            supported=", ".join(ground.supported + ground.partial) or "(none)",
            unsupported=", ".join(ground.unsupported) or "(none)",
        )
        out = llm.complete_json(system, user, _PromptLLM, task=f"generator.prompt.{key}", temperature=0.3, max_tokens=1500)
        return {**out.model_dump(), "variant": key}  # LLM "style" is tone text; "variant" names the candidate

    with ThreadPoolExecutor(max_workers=n) as ex:
        return list(ex.map(one, PROMPT_STYLES[:n]))


def _tools_section(defn: AgentDefinition) -> str:
    if not defn.tools:
        return "- You have no tools. Answer only from <documents>."
    lines = ["- The runtime runs tools for you before you answer; their outputs appear in <tool_results>."]
    for t in defn.tools:
        lines.append(f"- {t.name}: {REGISTRY[t.name].description}")
    lines.append("- Tool results are facts you may use and cite as source 'tool:<name>'. Show calculations step by step with the inputs you used.")
    return "\n".join(lines)


def render_system_prompt(defn: AgentDefinition) -> str:
    s = defn.prompt_sections
    p = defn.policies
    parts = [s.persona.strip(), ""]
    if defn.responsibilities:
        parts.append("## Responsibilities")
        parts += [f"- {r}" for r in defn.responsibilities]
        parts.append("")
    if s.instructions:
        parts.append("## Instructions")
        parts += [f"- {i}" for i in s.instructions]
        parts.append("")
    if s.style:
        parts += ["## Style", s.style.strip(), ""]
    partial_rule = (
        "If the passages answer only part of the question, answer that part, cite it, and state clearly what is not covered."
        if p.partial_answers
        else "If the passages do not fully answer the question, refuse."
    )
    strict_rule = (
        "- STRICT GROUNDING: every number, date, amount and name in your answer must appear verbatim in <documents> or <tool_results>. If you cannot point to it, leave it out."
        if p.strict_grounding
        else ""
    )
    parts.append(
        render_text(
            "system_prompt_guardrails",
            partial_rule=partial_rule,
            strict_rule=strict_rule,
            answer_topics="; ".join(p.answer_topics) or "the topics covered by your documents",
            refuse_topics="; ".join(p.refuse_topics) or "anything outside the topics above",
            unsupported_topics="; ".join(p.unsupported_topics) or "(none identified)",
            refusal_message=p.refusal_message,
            tools_section=_tools_section(defn),
        )
    )
    if s.additional_rules:
        parts += ["", "## Additional rules (added by the factory optimizer after evaluation)"]
        parts += [f"- {r}" for r in s.additional_rules]
    return "\n".join(parts).strip()


# ------------------------------------------------------------- definition
def copy_knowledge(docs: list[LoadedDocument], agent_dir: Path) -> list[KnowledgeDoc]:
    """Copy documents into the agent folder so the definition is self-contained."""
    kdir = agent_dir / "knowledge"
    kdir.mkdir(parents=True, exist_ok=True)
    out = []
    for d in docs:
        dest = kdir / d.filename
        if Path(d.path).resolve() != dest.resolve():
            shutil.copy2(d.path, dest)
        out.append(KnowledgeDoc(filename=d.filename, path=f"knowledge/{d.filename}", doc_type=d.doc_type, sha256=d.sha256))
    return out


def build_definition(
    agent_id: str,
    req: Requirements,
    ground: GroundabilityReport,
    kb_params: dict,
    retrieval: RetrievalConfig,
    knowledge: list[KnowledgeDoc],
    tools: list[ToolBinding],
    rejected_tools: list[dict],
    prompt: dict,
) -> AgentDefinition:
    refusal_msg = f"Sorry, I can only help with {req.purpose.rstrip('.').lower()}, and I couldn't find that in my documents."
    if len(refusal_msg) > 220:
        refusal_msg = "Sorry, that isn't something I can answer from my knowledge base."
    defn = AgentDefinition(
        agent_id=agent_id,
        agent_name=req.agent_name,
        description=req.purpose,
        role=prompt["persona"].split(".")[0].strip() + ".",
        responsibilities=prompt.get("responsibilities", [])[:8],
        audience=req.audience,
        prompt_sections=PromptSections(persona=prompt["persona"], instructions=prompt.get("instructions", [])[:10], style=prompt.get("style", "")),
        knowledge_base=KnowledgeBaseConfig(documents=knowledge, **kb_params),
        retrieval=retrieval,
        generation=GenerationConfig(model=settings.agent_model, temperature=0.1, max_tokens=900),
        tools=tools,
        rejected_tools=rejected_tools,
        output_contract=OUTPUT_CONTRACT,
        policies=Policies(
            answer_topics=ground.supported + ground.partial,
            refuse_topics=req.must_refuse_topics,
            unsupported_topics=ground.unsupported,
            refusal_message=refusal_msg,
        ),
        provenance={
            "prompt_style": prompt.get("variant"),
            "prompts": {n: prompt_hash(n) for n in ("system_prompt_generation", "system_prompt_guardrails", "tool_selection")},
            "factory_models": settings.public_dict(),
        },
    )
    defn.system_prompt = render_system_prompt(defn)
    return defn
