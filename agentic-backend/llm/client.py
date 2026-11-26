"""Provider-agnostic LLM client.

* Talks to any OpenAI-compatible `/chat/completions` endpoint (OpenRouter by default).
* Retries with exponential backoff on timeouts, 429 and 5xx (honours Retry-After).
* Tracks token usage / latency per task and enforces a run-level token budget.
* `complete_json` never trusts the model: it extracts JSON, validates it against a
  Pydantic schema, and sends a repair turn with the validation error on failure.
* Optional on-disk cache keyed by (model, messages, temperature) so re-running a
  stage with identical inputs is reproducible and free.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Type, TypeVar

import httpx
from pydantic import BaseModel, ValidationError

from config import settings

log = logging.getLogger("forge.llm")
T = TypeVar("T", bound=BaseModel)


class LLMError(RuntimeError):
    pass


class BudgetExceeded(LLMError):
    pass


@dataclass
class UsageTracker:
    """Thread-safe token / call / latency accounting for one factory run."""

    budget_tokens: int = 0  # 0 = unlimited
    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0
    cache_hits: int = 0
    latency_s: float = 0.0
    by_task: dict = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def total_tokens(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def check(self) -> None:
        if self.budget_tokens and self.total_tokens >= self.budget_tokens:
            raise BudgetExceeded(
                f"Token budget exhausted ({self.total_tokens}/{self.budget_tokens})"
            )

    fallbacks: dict = field(default_factory=dict)

    def record(self, task: str, prompt: int, completion: int, latency: float, cached: bool, model: str | None = None) -> None:
        with self._lock:
            self.calls += 1
            if cached:
                self.cache_hits += 1
            self.prompt_tokens += prompt
            self.completion_tokens += completion
            self.latency_s += latency
            t = self.by_task.setdefault(task, {"calls": 0, "tokens": 0, "latency_s": 0.0, "models": {}})
            t["calls"] += 1
            t["tokens"] += prompt + completion
            t["latency_s"] = round(t["latency_s"] + latency, 3)
            if model:  # which model ACTUALLY answered (after any fallback)
                t.setdefault("models", {})
                t["models"][model] = t["models"].get(model, 0) + 1

    def record_fallback(self, src: str, dst: str) -> None:
        with self._lock:
            k = f"{src} -> {dst}"
            self.fallbacks[k] = self.fallbacks.get(k, 0) + 1

    def snapshot(self) -> dict:
        with self._lock:
            return {
                "calls": self.calls,
                "cache_hits": self.cache_hits,
                "prompt_tokens": self.prompt_tokens,
                "completion_tokens": self.completion_tokens,
                "total_tokens": self.total_tokens,
                "budget_tokens": self.budget_tokens,
                "latency_s": round(self.latency_s, 2),
                "by_task": json.loads(json.dumps(self.by_task)),
                "model_fallbacks": dict(self.fallbacks),
            }


# --------------------------------------------------------------------------
# JSON helpers
# --------------------------------------------------------------------------
_FENCE_RE = re.compile(r"```(?:json)?\s*(.*?)```", re.DOTALL | re.IGNORECASE)


def extract_json(text: str) -> Any:
    """Best-effort extraction of the first JSON object/array in `text`.

    Raises ValueError when nothing parseable is found. Never `eval`s anything.
    """
    if text is None:
        raise ValueError("empty response")
    candidates = []
    for m in _FENCE_RE.finditer(text):
        candidates.append(m.group(1).strip())
    candidates.append(text.strip())
    for cand in candidates:
        try:
            return json.loads(cand)
        except json.JSONDecodeError:
            pass
        span = _balanced_span(cand)
        if span:
            snippet = span
            for attempt in (snippet, _soft_repair(snippet)):
                try:
                    return json.loads(attempt)
                except json.JSONDecodeError:
                    continue
    raise ValueError("no valid JSON found in model output")


def _balanced_span(text: str) -> str | None:
    """Return the first balanced {...} or [...] span, aware of strings."""
    start = None
    stack = []
    in_str = False
    esc = False
    for i, ch in enumerate(text):
        if start is None:
            if ch in "{[":
                start = i
                stack.append(ch)
            continue
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch in "{[":
            stack.append(ch)
        elif ch in "}]":
            if not stack:
                return None
            stack.pop()
            if not stack:
                return text[start : i + 1]
    return None


def _soft_repair(s: str) -> str:
    """Fix the most common small-model JSON mistakes (trailing commas, smart quotes)."""
    s = s.replace("“", '"').replace("”", '"').replace("’", "'")
    s = re.sub(r",\s*([}\]])", r"\1", s)
    return s


# --------------------------------------------------------------------------
# Client
# --------------------------------------------------------------------------
_SYSTEM_UNSUPPORTED = ("developer instruction", "system instruction", "system role", "system_instruction", "role 'system'", "system messages")
_RETRY_DELAY_RE = re.compile(r'retry(?:delay"?\s*:\s*"|\s+in\s+)(\d+(?:\.\d+)?)\s*s', re.IGNORECASE)


def _merge_system(messages: list[dict]) -> list[dict]:
    """Fold system messages into the first user turn (for models without a system role)."""
    system = "\n\n".join(m["content"] for m in messages if m["role"] == "system")
    rest = [dict(m) for m in messages if m["role"] != "system"]
    if system and rest and rest[0]["role"] == "user":
        rest[0]["content"] = f"<instructions>\n{system}\n</instructions>\n\n{rest[0]['content']}"
    elif system:
        rest.insert(0, {"role": "user", "content": system})
    return rest


def _retry_wait(resp: httpx.Response, attempt: int) -> float:
    """Honour Retry-After headers and Gemini-style `retryDelay` hints in the body."""
    ra = resp.headers.get("retry-after")
    if ra and ra.replace(".", "").isdigit():
        return min(90.0, float(ra) + 0.5)
    m = _RETRY_DELAY_RE.search(resp.text or "")
    if m:
        return min(90.0, float(m.group(1)) + 1.0)
    return float(min(60, 2 ** attempt * 2))


def _quota_delay(resp: httpx.Response) -> float:
    m = _RETRY_DELAY_RE.search(resp.text or "")
    return float(m.group(1)) if m else 3600.0


def _is_daily_quota(resp: httpx.Response) -> bool:
    """429 caused by a per-day quota (retrying in seconds is pointless)."""
    body = resp.text or ""
    return "perday" in body.lower().replace("_", "") or _quota_delay(resp) > 600


class LLMClient:
    _semaphore = threading.BoundedSemaphore(max(1, settings.llm_max_concurrency))
    _no_system_models: set[str] = set()
    _overloaded_until: dict[str, float] = {}
    _exhausted_until: dict[str, float] = {}  # models whose DAILY quota is used up

    def __init__(self, tracker: UsageTracker | None = None, *, use_cache: bool | None = None):
        self.tracker = tracker or UsageTracker(budget_tokens=0)
        self.use_cache = settings.llm_cache if use_cache is None else use_cache
        self.base_url = settings.llm_base_url.rstrip("/")
        self.api_key = settings.api_key
        self._http = httpx.Client(timeout=httpx.Timeout(settings.llm_timeout_s, connect=15.0))

    # -- low level --------------------------------------------------------
    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h["Authorization"] = f"Bearer {self.api_key}"
        if settings.llm_provider == "openrouter":
            h["X-Title"] = "ForgeAI Agent Factory"
        return h

    def _cache_path(self, key: str):
        d = settings.cache_dir
        d.mkdir(parents=True, exist_ok=True)
        return d / f"{key}.json"

    def chat(
        self,
        messages: list[dict],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 1500,
        task: str = "generic",
        json_mode: bool = False,
    ) -> str:
        model = model or settings.factory_model
        self.tracker.check()
        payload: dict[str, Any] = {
            "model": model,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode and settings.llm_provider in {"openrouter", "openai", "gemini"}:
            payload["response_format"] = {"type": "json_object"}
        if settings.llm_provider == "gemini" and model.startswith("gemini-2.5"):
            # 2.5 models "think" by default and thinking tokens count against
            # max_tokens, which truncates/empties short JSON answers.
            payload["reasoning_effort"] = "none"
        if model in self._no_system_models:
            payload["messages"] = _merge_system(messages)

        key = hashlib.sha256(
            json.dumps({k: payload[k] for k in ("model", "messages", "temperature", "max_tokens")}, sort_keys=True).encode()
        ).hexdigest()[:40]
        if self.use_cache:
            p = self._cache_path(key)
            if p.exists():
                try:
                    data = json.loads(p.read_text(encoding="utf-8"))
                    self.tracker.record(task, 0, 0, 0.0, cached=True, model=model)
                    return data["content"]
                except Exception:  # corrupt cache entry -> ignore
                    pass

        if not self.api_key and settings.llm_provider in {"openrouter", "gemini", "openai"}:
            raise LLMError(f"No API key for provider '{settings.llm_provider}'. Set it in agentic-backend/.env (see .env.example).")

        last_err: Exception | None = None
        attempt = 0
        adaptations = 0  # 400-driven payload fixes do not consume retry attempts
        overloads = 0
        chain = [model] + [m for m in settings.model_fallbacks.get(model, []) if m != model]

        def usable(m: str) -> bool:
            now = time.time()
            return self._exhausted_until.get(m, 0) <= now and self._overloaded_until.get(m, 0) <= now

        def next_model(after: str) -> str | None:
            rest = chain[chain.index(after) + 1 :] if after in chain else []
            return next((m for m in rest if self._exhausted_until.get(m, 0) <= time.time()), None)

        start = next((m for m in chain if usable(m)), None) or next((m for m in chain if self._exhausted_until.get(m, 0) <= time.time()), None)
        if start is None:
            raise LLMError(f"all models for '{task}' are out of daily quota: {chain}")
        if start != model:  # primary cooling down / exhausted
            payload["model"] = start
            self.tracker.record_fallback(model, start)
        while attempt <= settings.llm_max_retries:
            t0 = time.time()
            try:
                with self._semaphore:
                    resp = self._http.post(f"{self.base_url}/chat/completions", headers=self._headers(), json=payload)
                latency = time.time() - t0
                if resp.status_code == 400 and adaptations < 4:
                    body = resp.text.lower()
                    adaptations += 1
                    if any(s in body for s in _SYSTEM_UNSUPPORTED) and any(m["role"] == "system" for m in payload["messages"]):
                        # e.g. Gemma on the Gemini API: no system role -> fold it into the user turn
                        self._no_system_models.add(model)
                        payload["messages"] = _merge_system(payload["messages"])
                        continue
                    if "response_format" in payload:  # model rejects JSON mode
                        payload.pop("response_format")
                        continue
                    if "reasoning_effort" in payload:
                        payload.pop("reasoning_effort")
                        continue
                current = payload["model"]
                if resp.status_code == 429 and _is_daily_quota(resp):
                    # a per-DAY quota will not recover in seconds: never sleep on it, fail over now
                    # re-probe after at most 20 min: the provider's retry hint proved unreliable (quota came back early)
                    self._exhausted_until[current] = time.time() + min(_quota_delay(resp), 1200.0)
                    nxt = next_model(current)
                    log.warning("LLM %s: %s daily quota exhausted%s", task, current, f", switching to {nxt}" if nxt else "")
                    if nxt is None:
                        raise LLMError(f"daily quota exhausted for {current} and no fallback left ({chain})")
                    payload["model"] = nxt
                    self.tracker.record_fallback(model, nxt)
                    continue
                if resp.status_code in (503, 529) and next_model(current):
                    overloads += 1
                    if overloads >= settings.fallback_after_overloads:
                        # provider overloaded: move down the fallback chain, cool this model down
                        nxt = next_model(current)
                        log.warning("LLM %s: %s overloaded, falling back to %s", task, current, nxt)
                        self._overloaded_until[current] = time.time() + settings.fallback_cooldown_s
                        payload["model"] = nxt
                        self.tracker.record_fallback(model, nxt)
                        overloads = 0
                        continue
                if resp.status_code in (408, 409, 425, 429) or resp.status_code >= 500:
                    wait = _retry_wait(resp, attempt)
                    log.warning("LLM %s HTTP %s (attempt %d) - waiting %.1fs", task, resp.status_code, attempt + 1, wait)
                    last_err = LLMError(f"HTTP {resp.status_code}: {resp.text[:200]}")
                    attempt += 1
                    time.sleep(wait)
                    continue
                if resp.status_code >= 400:
                    raise LLMError(f"HTTP {resp.status_code}: {resp.text[:300]}")
                data = resp.json()
                if isinstance(data, list):  # some gateways wrap the response
                    data = data[0] if data else {}
                if "error" in data:
                    last_err = LLMError(str(data["error"])[:300])
                    attempt += 1
                    time.sleep(min(30, 2 ** attempt))
                    continue
                choices = data.get("choices") or []
                content = (choices[0].get("message", {}) or {}).get("content") if choices else None
                if not content:
                    finish = choices[0].get("finish_reason") if choices else None
                    last_err = LLMError(f"empty completion (finish_reason={finish})")
                    if finish == "length" and payload["max_tokens"] < 8000:
                        payload["max_tokens"] = payload["max_tokens"] * 2
                    attempt += 1
                    time.sleep(min(30, 2 ** attempt))
                    continue
                usage = data.get("usage") or {}
                self.tracker.record(
                    task,
                    int(usage.get("prompt_tokens", 0) or 0),
                    int(usage.get("completion_tokens", 0) or 0),
                    latency,
                    cached=False,
                    model=payload["model"],
                )
                if self.use_cache and payload["model"] == model:  # never cache a fallback answer under the primary's key
                    try:
                        self._cache_path(key).write_text(json.dumps({"model": model, "content": content}), encoding="utf-8")
                    except OSError:
                        pass
                return content
            except (httpx.TimeoutException, httpx.TransportError) as e:
                last_err = e
                wait = min(60, 2 ** attempt * 2)
                log.warning("LLM %s transport error %s (attempt %d) - waiting %.1fs", task, type(e).__name__, attempt + 1, wait)
                attempt += 1
                time.sleep(wait)
        raise LLMError(f"LLM call '{task}' failed after retries: {last_err}")

    # -- structured --------------------------------------------------------
    def complete_json(
        self,
        system: str,
        user: str,
        schema: Type[T],
        *,
        model: str | None = None,
        temperature: float = 0.0,
        max_tokens: int = 2000,
        task: str = "generic",
        repair_attempts: int = 2,
    ) -> T:
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        last_error = ""
        for attempt in range(repair_attempts + 1):
            raw = self.chat(messages, model=model, temperature=temperature, max_tokens=max_tokens, task=task, json_mode=True)
            try:
                obj = extract_json(raw)
                if isinstance(obj, list):
                    # small models often return the bare list instead of {"cases": [...]}:
                    # wrap it when the schema has exactly one list field
                    list_fields = [n for n, f in schema.model_fields.items() if getattr(f.annotation, "__origin__", None) is list]
                    if len(list_fields) == 1:
                        obj = {list_fields[0]: obj}
                return schema.model_validate(obj)
            except (ValueError, ValidationError) as e:
                last_error = str(e)[:800]
                log.info("JSON validation failed for %s (attempt %d): %s", task, attempt + 1, last_error[:200])
                messages = messages[:2] + [
                    {"role": "assistant", "content": raw[:6000]},
                    {
                        "role": "user",
                        "content": "Your previous reply was not valid against the required JSON schema.\n"
                        f"Error: {last_error}\n"
                        "Reply again with ONLY the corrected JSON object, no prose, no code fences.",
                    },
                ]
                # repair turns must not be served from cache with the same key
                temperature = min(0.3, temperature + 0.1)
        raise LLMError(f"Could not obtain valid JSON for task '{task}': {last_error}")

    def close(self) -> None:
        self._http.close()
