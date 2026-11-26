"""Atomic JSON persistence so a crash never leaves a half-written artifact."""
from __future__ import annotations

import json
import os
import tempfile
import time
from pathlib import Path

from pydantic import BaseModel


def _default(o):
    if isinstance(o, BaseModel):
        return o.model_dump()
    if isinstance(o, (set, frozenset)):
        return sorted(o)
    if isinstance(o, Path):
        return str(o)
    raise TypeError(f"not serialisable: {type(o)}")


def save_json(path: str | Path, data) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, BaseModel):
        data = data.model_dump()
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=".tmp_", suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2, ensure_ascii=False, default=_default)
        # On Windows the replace fails while another thread/process has the target
        # open for reading (e.g. a status poll) - retry briefly instead of crashing.
        for attempt in range(40):
            try:
                os.replace(tmp, path)
                break
            except PermissionError:
                if attempt == 39:
                    raise
                time.sleep(0.05)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return path


def load_json(path: str | Path, default=None):
    path = Path(path)
    if not path.exists():
        return default
    for attempt in range(40):
        try:
            with open(path, encoding="utf-8") as fh:
                return json.load(fh)
        except PermissionError:  # Windows: file is being replaced right now
            if attempt == 39:
                raise
            time.sleep(0.05)


def save_text(path: str | Path, text: str) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path
