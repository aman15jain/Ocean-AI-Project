"""The only tools a generated agent can ever execute.

Agent definitions reference tools *by name*; the runtime resolves names through
this registry, so an agent JSON can never smuggle in executable code.
"""
from __future__ import annotations

from . import calculator, csv_lookup, date_tool, weather_api
from .base import Tool, ToolContext

REGISTRY: dict[str, Tool] = {t.name: t for t in (csv_lookup.TOOL, calculator.TOOL, weather_api.TOOL, date_tool.TOOL)}


def get_tool(name: str) -> Tool:
    if name not in REGISTRY:
        raise KeyError(f"tool '{name}' is not in the registry")
    return REGISTRY[name]


def registry_specs() -> list[dict]:
    return [t.spec() for t in REGISTRY.values()]


def execute(name: str, args: dict, ctx: ToolContext, allowed: list[str]) -> dict:
    """Run a tool only if it is registered AND attached to this agent."""
    if name not in allowed:
        return {"ok": False, "error": f"tool '{name}' is not attached to this agent"}
    if name not in REGISTRY:
        return {"ok": False, "error": f"tool '{name}' does not exist"}
    return REGISTRY[name].run(args, ctx)
