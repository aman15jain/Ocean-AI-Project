"""Central, environment-driven configuration for the agentic backend.

Nothing here is specific to any demo: every knob is generic and can be
overridden through environment variables or a `.env` file.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path

try:  # optional dependency
    from dotenv import load_dotenv
except ImportError:  # pragma: no cover
    load_dotenv = None

AGENTIC_ROOT = Path(__file__).resolve().parent.parent
PROJECT_ROOT = AGENTIC_ROOT.parent

if load_dotenv:
    # agentic-backend/.env wins, then the project-root .env
    load_dotenv(AGENTIC_ROOT / ".env")
    load_dotenv(PROJECT_ROOT / ".env")


def _env(name: str, default: str) -> str:
    return os.getenv(name, default)


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, default))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, default))
    except ValueError:
        return default


def _env_bool(name: str, default: bool) -> bool:
    return os.getenv(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


_DEFAULT_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "gemini": "https://generativelanguage.googleapis.com/v1beta/openai",
    "openai": "https://api.openai.com/v1",
    "ollama": "http://localhost:11434/v1",
}


def _provider_key(provider: str) -> str:
    """Provider-specific key first, then the generic LLM_API_KEY."""
    specific = {"openrouter": "OPENROUTER_API_KEY", "gemini": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY"}.get(provider)
    return (os.getenv(specific, "") if specific else "").strip() or os.getenv("LLM_API_KEY", "").strip()


def _parse_fallbacks(spec: str) -> dict:
    out = {}
    for pair in spec.split(","):
        if "=" in pair:  # "primary=fallback1|fallback2" -> ordered chain
            a, b = pair.split("=", 1)
            chain = [m.strip() for m in b.split("|") if m.strip()]
            if a.strip() and chain:
                out[a.strip()] = chain
    return out


@dataclass
class Settings:
    # ---- LLM provider -------------------------------------------------
    # Any OpenAI-compatible chat-completions endpoint works: OpenRouter (default),
    # a local Ollama / vLLM / LM Studio server, etc.
    llm_provider: str = field(default_factory=lambda: _env("LLM_PROVIDER", "openrouter").strip().lower())
    llm_base_url: str = field(default_factory=lambda: _env("LLM_BASE_URL", "") or _DEFAULT_BASE_URLS.get(_env("LLM_PROVIDER", "openrouter").strip().lower(), ""))
    api_key: str = field(default_factory=lambda: _provider_key(_env("LLM_PROVIDER", "openrouter").strip().lower()))
    # Model used by the factory stages (intake, generation, eval-gen, critic)
    factory_model: str = field(default_factory=lambda: _env("FACTORY_MODEL", "meta-llama/llama-3.3-70b-instruct"))
    # Model the *generated agent* runs on
    agent_model: str = field(default_factory=lambda: _env("AGENT_MODEL", "meta-llama/llama-3.3-70b-instruct"))
    # Judge must be a different model family than the agent (self-preference defence)
    judge_model: str = field(default_factory=lambda: _env("JUDGE_MODEL", "qwen/qwen-2.5-72b-instruct"))
    llm_timeout_s: float = field(default_factory=lambda: _env_float("LLM_TIMEOUT_S", 90.0))
    llm_max_retries: int = field(default_factory=lambda: _env_int("LLM_MAX_RETRIES", 4))
    llm_max_concurrency: int = field(default_factory=lambda: _env_int("LLM_MAX_CONCURRENCY", 4))
    # "primary=fallback,primary2=fallback2": used when the primary keeps returning 503/overloaded
    model_fallbacks: dict = field(default_factory=lambda: _parse_fallbacks(_env("MODEL_FALLBACKS", "")))
    fallback_cooldown_s: float = field(default_factory=lambda: _env_float("FALLBACK_COOLDOWN_S", 45.0))
    fallback_after_overloads: int = field(default_factory=lambda: max(1, _env_int("FALLBACK_AFTER_OVERLOADS", 3)))
    llm_cache: bool = field(default_factory=lambda: _env_bool("LLM_CACHE", True))

    # ---- Embeddings / vector store -----------------------------------
    embedding_model: str = field(default_factory=lambda: _env("EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2"))
    vector_backend: str = field(default_factory=lambda: _env("VECTOR_BACKEND", "chroma"))  # chroma | numpy

    # ---- Storage -------------------------------------------------------
    storage_root: Path = field(default_factory=lambda: Path(_env("FORGE_STORAGE", str(PROJECT_ROOT / "storage"))).resolve())

    # ---- Factory policy ------------------------------------------------
    pass_threshold: float = field(default_factory=lambda: _env_float("PASS_THRESHOLD", 0.85))
    max_iterations: int = field(default_factory=lambda: min(3, _env_int("MAX_ITERATIONS", 3)))  # hard cap 3
    min_eval_cases: int = field(default_factory=lambda: max(20, _env_int("MIN_EVAL_CASES", 24)))
    max_clarifying_questions: int = field(default_factory=lambda: min(5, _env_int("MAX_QUESTIONS", 5)))
    token_budget: int = field(default_factory=lambda: _env_int("TOKEN_BUDGET", 1_500_000))
    min_iteration_gain: float = field(default_factory=lambda: _env_float("MIN_ITERATION_GAIN", 0.0))
    prompt_tournament: bool = field(default_factory=lambda: _env_bool("PROMPT_TOURNAMENT", True))
    tournament_candidates: int = field(default_factory=lambda: max(2, min(3, _env_int("TOURNAMENT_CANDIDATES", 2))))

    # ---- Internal service ---------------------------------------------
    service_host: str = field(default_factory=lambda: _env("AGENTIC_HOST", "127.0.0.1"))
    service_port: int = field(default_factory=lambda: _env_int("AGENTIC_PORT", 8001))
    internal_token: str = field(default_factory=lambda: _env("AGENTIC_INTERNAL_TOKEN", ""))

    @property
    def runs_dir(self) -> Path:
        return self.storage_root / "generated_agents"

    @property
    def vector_dir(self) -> Path:
        return self.storage_root / "vector_db"

    @property
    def cache_dir(self) -> Path:
        return self.storage_root / "llm_cache"

    def public_dict(self) -> dict:
        """Settings safe to persist in artifacts (never includes secrets)."""
        return {
            "llm_provider": self.llm_provider,
            "factory_model": self.factory_model,
            "agent_model": self.agent_model,
            "judge_model": self.judge_model,
            "model_fallbacks": self.model_fallbacks,
            "embedding_model": self.embedding_model,
            "vector_backend": self.vector_backend,
            "pass_threshold": self.pass_threshold,
            "max_iterations": self.max_iterations,
            "min_eval_cases": self.min_eval_cases,
            "token_budget": self.token_budget,
            "prompt_tournament": self.prompt_tournament,
        }


settings = Settings()


def load_factory_policy() -> dict:
    """Generic factory defaults (eval mix, retrieval ladders). Not demo specific."""
    path = AGENTIC_ROOT / "config" / "factory_policy.json"
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)
