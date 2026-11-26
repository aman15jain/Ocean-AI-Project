"""Groundability Guard: can the documents actually support each requested topic?

Retrieval gathers candidate evidence per topic, an LLM gives a verdict with verbatim
quotes, and every quote is verified mechanically against the retrieved passage. An LLM
verdict whose evidence cannot be verified is downgraded - the guard errs toward
"unsupported" because a refused question is recoverable and a hallucinated one is not.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor

from pydantic import BaseModel, Field

from config import load_factory_policy, settings
from llm import LLMClient, render
from rag.document_loader import LoadedDocument
from rag.retriever import KnowledgeBase
from schemas import Evidence, GroundabilityReport, Requirements, TopicVerdict
from utils.textmatch import quote_found


class _EvidenceLLM(BaseModel):
    chunk_id: str = ""
    quote: str = ""


class _VerdictLLM(BaseModel):
    topic: str
    status: str = "unsupported"
    evidence: list[_EvidenceLLM] = Field(default_factory=list)
    note: str = ""


class _VerdictsLLM(BaseModel):
    verdicts: list[_VerdictLLM] = Field(default_factory=list)


def _block(topics_hits: list[tuple[str, list]]) -> str:
    parts = []
    for i, (topic, hits) in enumerate(topics_hits, 1):
        parts.append(f"=== TOPIC {i}: {topic}")
        if not hits:
            parts.append("(no passages retrieved)")
        for h in hits:
            parts.append(f"[{h.chunk.chunk_id} | {h.chunk.filename} p.{h.chunk.page}]\n{h.chunk.text[:700]}")
    return "\n\n".join(parts)


def assess(llm: LLMClient, req: Requirements, kb: KnowledgeBase, docs: list[LoadedDocument]) -> GroundabilityReport:
    policy = load_factory_policy()["groundability"]
    topics = list(dict.fromkeys(req.must_answer_topics))
    k = policy["evidence_chunks_per_topic"]
    topic_hits = [(t, kb.search(f"{t}", top_k=k, strategy="hybrid")) for t in topics]
    by_id = {h.chunk.chunk_id: h for _, hits in topic_hits for h in hits}

    # batch topics to keep prompts small for small models
    batches = [topic_hits[i : i + 5] for i in range(0, len(topic_hits), 5)]

    def judge(batch):
        system, user = render("groundability_analysis", topics_block=_block(batch))
        return llm.complete_json(system, user, _VerdictsLLM, task="groundability", max_tokens=1800).verdicts

    with ThreadPoolExecutor(max_workers=settings.llm_max_concurrency) as ex:
        llm_verdicts = [v for vs in ex.map(judge, batches) for v in vs]

    def find_llm(topic: str) -> _VerdictLLM | None:
        tl = topic.lower().strip()
        for v in llm_verdicts:
            if v.topic.lower().strip() == tl:
                return v
        for v in llm_verdicts:  # tolerate small rewording
            if tl in v.topic.lower() or v.topic.lower() in tl:
                return v
        return None

    verdicts: list[TopicVerdict] = []
    for topic, hits in topic_hits:
        best_rel = max((h.relevance for h in hits), default=0.0)
        lv = find_llm(topic)
        llm_status = (lv.status.lower().strip() if lv else "missing")
        evidence: list[Evidence] = []
        for ev in (lv.evidence if lv else []):
            hit = by_id.get(ev.chunk_id.strip())
            # the quote may cite a passage of another topic in the same batch; search all retrieved
            candidates = [hit] if hit else [h for _, hs in topic_hits for h in hs]
            verified_hit = next((c for c in candidates if quote_found(ev.quote, c.chunk.text, policy["quote_match_threshold"])), None)
            src = verified_hit or hit
            evidence.append(
                Evidence(
                    chunk_id=src.chunk.chunk_id if src else ev.chunk_id,
                    document=src.chunk.filename if src else "?",
                    page=src.chunk.page if src else None,
                    quote=ev.quote[:300],
                    verified=verified_hit is not None,
                )
            )
        verified = any(e.verified for e in evidence)
        note = lv.note if lv else "Guard returned no verdict for this topic; treated as unsupported."
        if llm_status == "supported" and verified:
            status = "supported"
        elif llm_status in ("supported", "partial") and verified:
            status = "partial"
        elif llm_status in ("supported", "partial"):
            status = "partial" if best_rel >= 0.35 else "unsupported"
            note = f"{note} [guard: evidence quote could not be verified in the documents - downgraded from '{llm_status}']"
        else:
            status = "unsupported"
        verdicts.append(
            TopicVerdict(topic=topic, status=status, llm_status=llm_status, evidence=evidence, best_relevance=round(best_rel, 3), note=note.strip())
        )

    supported = [v.topic for v in verdicts if v.status == "supported"]
    partial = [v.topic for v in verdicts if v.status == "partial"]
    unsupported = [v.topic for v in verdicts if v.status == "unsupported"]
    injection = [{"document": d.filename, "snippets": d.injection_flags} for d in docs if d.injection_flags]
    blocking = len(topics) > 0 and not supported and not partial
    summary = (
        f"{len(supported)} of {len(topics)} requested topics are supported by the documents, "
        f"{len(partial)} partially, {len(unsupported)} not at all."
    )
    if unsupported:
        summary += " Unsupported topics will be refused by the agent instead of answered: " + "; ".join(unsupported) + "."
    if blocking:
        summary += " BLOCKING: the documents support none of the requested topics."
    if injection:
        summary += f" WARNING: {len(injection)} document(s) contain instruction-like text treated as untrusted data."
    return GroundabilityReport(
        topics=verdicts, supported=supported, partial=partial, unsupported=unsupported, blocking=blocking, summary=summary, injection_warnings=injection
    )


def apply_to_requirements(req: Requirements, report: GroundabilityReport) -> Requirements:
    """Move unsupported topics out of must-answer and into refuse/unsupported lists."""
    unsupported = set(report.unsupported)
    return req.model_copy(
        update={
            "must_answer_topics": [t for t in req.must_answer_topics if t not in unsupported],
            "unsupported_topics": list(dict.fromkeys(req.unsupported_topics + report.unsupported)),
        }
    )
