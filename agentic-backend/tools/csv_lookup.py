"""Structured lookup over the agent's own CSV documents (exact + fuzzy filtering)."""
from __future__ import annotations

from pydantic import BaseModel, Field

from rag.document_loader import load_csv_frame
from .base import Tool, ToolContext

_frames: dict[str, object] = {}


class CsvLookupInput(BaseModel):
    file: str | None = Field(None, description="CSV file name (optional if the agent has one CSV)")
    filters: dict[str, str] = Field(default_factory=dict, description="column -> value; case-insensitive substring match")
    query: str | None = Field(None, max_length=200, description="free text matched against every column")
    columns: list[str] | None = Field(None, description="columns to return (default: all)")
    limit: int = Field(10, ge=1, le=50)


def _frame(path: str):
    if path not in _frames:
        _frames[path] = load_csv_frame(path)
    return _frames[path]


def _run(inp: CsvLookupInput, ctx: ToolContext):
    if not ctx.csv_files:
        raise ValueError("this agent has no CSV knowledge source")
    if inp.file:
        # match by file name only - never by caller-supplied path
        name = inp.file.replace("\\", "/").split("/")[-1].lower()
        matches = [k for k in ctx.csv_files if k.lower() == name or k.lower().startswith(name)]
        if not matches:
            raise ValueError(f"unknown CSV '{inp.file}'. Available: {list(ctx.csv_files)}")
        fname = matches[0]
    else:
        fname = next(iter(ctx.csv_files))
    df = _frame(ctx.csv_files[fname])
    cols_lower = {c.lower(): c for c in df.columns}
    mask = None
    for col, val in (inp.filters or {}).items():
        real = cols_lower.get(col.lower().strip())
        if real is None:
            raise ValueError(f"unknown column '{col}'. Columns: {list(df.columns)}")
        m = df[real].str.lower().str.contains(str(val).lower().strip(), regex=False)
        mask = m if mask is None else (mask & m)
    out = df if mask is None else df[mask]
    if inp.query:
        terms = [t for t in inp.query.lower().split() if len(t) > 1]
        if terms:
            blob = out.apply(lambda r: " ".join(r.values.astype(str)).lower(), axis=1)
            score = blob.apply(lambda s: sum(t in s for t in terms))
            out = out[score > 0].assign(_score=score[score > 0]).sort_values("_score", ascending=False).drop(columns="_score")
    if inp.columns:
        keep = [cols_lower[c.lower()] for c in inp.columns if c.lower() in cols_lower]
        if keep:
            out = out[keep]
    total = int(len(out))
    rows = out.head(inp.limit).to_dict(orient="records")
    # attach the row numbers (1-based, matching document citations)
    idx = list(out.head(inp.limit).index)
    for r, i in zip(rows, idx):
        r["_row"] = int(i) + 1
    return {"file": fname, "columns": list(df.columns), "total_matches": total, "rows": rows}


def _pre(ctx: dict) -> tuple[bool, str]:
    has_csv = any(d.get("doc_type") == "csv" for d in ctx.get("documents", []))
    return (has_csv, "" if has_csv else "no CSV document in the knowledge base")


TOOL = Tool(
    name="csv_lookup",
    description="Filters rows of the agent's CSV documents by column values or free text and returns matching records.",
    when_to_use="The knowledge base contains tabular CSV data (catalogues, price lists, inventories, registers) that users "
    "will search by field values. Requires at least one CSV document.",
    input_model=CsvLookupInput,
    output_description={"file": "string", "columns": "string[]", "total_matches": "int", "rows": "object[]"},
    fn=_run,
    intent_cues=("catalog", "catalogue", "find", "search", "look up", "lookup", "list", "table", "inventory", "register", "record", "part", "item", "sku", "stock", "price list", "database", "filter", "row"),
    precondition=_pre,
)
