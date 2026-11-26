"""Loader for externalised prompt templates in `agentic-backend/prompts/`.

Templates are Markdown files. A file is split into a SYSTEM and a USER part by the
markers `### SYSTEM` and `### USER`. Placeholders use `{{name}}` so JSON examples
inside the prompt never collide with formatting.
"""
from __future__ import annotations

import hashlib
import re
from functools import lru_cache

from config import AGENTIC_ROOT

PROMPT_DIR = AGENTIC_ROOT / "prompts"
_PLACEHOLDER = re.compile(r"\{\{\s*([a-zA-Z0-9_]+)\s*\}\}")


@lru_cache(maxsize=64)
def _load(name: str) -> tuple[str, str, str]:
    path = PROMPT_DIR / f"{name}.md"
    text = path.read_text(encoding="utf-8")
    digest = hashlib.sha256(text.encode()).hexdigest()[:12]
    if "### USER" not in text:
        raise ValueError(f"Prompt {name} has no '### USER' section")
    sys_part, user_part = text.split("### USER", 1)
    sys_part = sys_part.replace("### SYSTEM", "", 1).strip()
    return sys_part, user_part.strip(), digest


def render(name: str, **values) -> tuple[str, str]:
    """Return (system, user) for prompt `name` with placeholders filled.

    Missing placeholders raise immediately - a silently unfilled prompt is a bug.
    """
    sys_t, user_t, _ = _load(name)

    def sub(template: str) -> str:
        def repl(m):
            key = m.group(1)
            if key not in values:
                raise KeyError(f"Prompt '{name}' needs value for '{key}'")
            return str(values[key])

        return _PLACEHOLDER.sub(repl, template)

    return sub(sys_t), sub(user_t)


@lru_cache(maxsize=16)
def _load_text(name: str) -> str:
    return (PROMPT_DIR / f"{name}.md").read_text(encoding="utf-8")


def render_text(name: str, **values) -> str:
    """Render a single-part template (no SYSTEM/USER split), e.g. prompt fragments."""
    template = _load_text(name)

    def repl(m):
        key = m.group(1)
        if key not in values:
            raise KeyError(f"Template '{name}' needs value for '{key}'")
        return str(values[key])

    return _PLACEHOLDER.sub(repl, template).strip()


def prompt_hash(name: str) -> str:
    if (PROMPT_DIR / f"{name}.md").exists() and "### USER" not in _load_text(name):
        return hashlib.sha256(_load_text(name).encode()).hexdigest()[:12]
    return _load(name)[2]


def list_prompts() -> list[str]:
    return sorted(p.stem for p in PROMPT_DIR.glob("*.md"))
