"""Load ANY agent definition produced by the factory (or hand-edited) and its knowledge base."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from rag.document_loader import LoadedDocument, load_document
from rag.retriever import KnowledgeBase
from schemas import AgentDefinition
from tools.base import ToolContext
from tools.registry import REGISTRY
from utils.io import load_json


@dataclass
class LoadedAgent:
    definition: AgentDefinition
    agent_dir: Path
    documents: list[LoadedDocument]
    kb: KnowledgeBase
    tool_ctx: ToolContext

    @property
    def tool_names(self) -> list[str]:
        return [t.name for t in self.definition.tools]


def resolve_definition_path(path: str | Path) -> Path:
    p = Path(path)
    if p.is_dir():
        p = p / "agent.json"
    if not p.exists():
        raise FileNotFoundError(f"agent definition not found: {p}")
    return p


def load_agent(path: str | Path | None = None, definition: AgentDefinition | None = None, agent_dir: str | Path | None = None) -> LoadedAgent:
    if definition is None:
        def_path = resolve_definition_path(path)
        definition = AgentDefinition.model_validate(load_json(def_path))
        agent_dir = def_path.parent
    agent_dir = Path(agent_dir).resolve()
    unknown = [t.name for t in definition.tools if t.name not in REGISTRY]
    if unknown:
        raise ValueError(f"definition references unregistered tools: {unknown}")
    docs = []
    for kd in definition.knowledge_base.documents:
        p = (agent_dir / kd.path).resolve()
        if agent_dir not in p.parents:
            raise ValueError(f"knowledge path escapes the agent folder: {kd.path}")
        docs.append(load_document(p))
    kbc = definition.knowledge_base
    kb = KnowledgeBase.build(docs, kbc.chunk_size, kbc.chunk_overlap, kbc.embedding_model)
    tool_ctx = ToolContext(csv_files={d.filename: d.path for d in docs if d.doc_type == "csv"})
    return LoadedAgent(definition, agent_dir, docs, kb, tool_ctx)
