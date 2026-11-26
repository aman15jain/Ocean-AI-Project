"""Tool contract shared by every registered tool."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Type

from pydantic import BaseModel, ValidationError


@dataclass
class ToolContext:
    """What a tool may touch at run time. Tools never get raw filesystem access:
    `csv_files` maps a *display name* to an absolute path the agent definition owns."""

    csv_files: dict[str, str] = field(default_factory=dict)


@dataclass
class Tool:
    name: str
    description: str
    when_to_use: str  # shown to the generator when it selects tools
    input_model: Type[BaseModel]
    output_description: dict
    fn: Callable[[BaseModel, ToolContext], Any]
    # Precondition over the factory context (documents, requirements). A tool whose
    # precondition fails can never be attached, whatever the LLM proposes.
    precondition: Callable[[dict], tuple[bool, str]] = lambda ctx: (True, "")
    # Domain-agnostic verbs/nouns that signal a need for this tool. The generator only
    # attaches a tool when the quoted requirement contains one of them (or is a strong
    # semantic match), so an LLM cannot justify a weather tool with "answer HR questions".
    intent_cues: tuple[str, ...] = ()

    def spec(self) -> dict:
        return {
            "name": self.name,
            "description": self.description,
            "when_to_use": self.when_to_use,
            "intent_cues": list(self.intent_cues),
            "input_schema": self.input_model.model_json_schema(),
            "output_schema": self.output_description,
        }

    def run(self, args: dict, ctx: ToolContext) -> dict:
        try:
            parsed = self.input_model.model_validate(args or {})
        except ValidationError as e:
            return {"ok": False, "error": f"invalid arguments: {e.errors()[:3]}"}
        try:
            return {"ok": True, "result": self.fn(parsed, ctx)}
        except Exception as e:  # tools must never crash the agent
            return {"ok": False, "error": f"{type(e).__name__}: {str(e)[:300]}"}
