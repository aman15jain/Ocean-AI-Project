"""Current date plus simple date arithmetic (add days, difference between dates)."""
from __future__ import annotations

from datetime import date, datetime, timedelta

from pydantic import BaseModel, Field

from .base import Tool, ToolContext


class DateInput(BaseModel):
    operation: str = Field("today", pattern="^(today|add_days|diff_days)$")
    date: str | None = Field(None, description="ISO date YYYY-MM-DD (default today)")
    days: int | None = Field(None, ge=-3650, le=3650)
    other_date: str | None = Field(None, description="ISO date for diff_days")


def _parse(s: str | None) -> date:
    return date.fromisoformat(s) if s else date.today()


def _run(inp: DateInput, ctx: ToolContext):
    base = _parse(inp.date)
    if inp.operation == "today":
        now = datetime.now()
        return {"today": now.date().isoformat(), "weekday": now.strftime("%A"), "time": now.strftime("%H:%M")}
    if inp.operation == "add_days":
        if inp.days is None:
            raise ValueError("add_days needs 'days'")
        res = base + timedelta(days=inp.days)
        return {"from": base.isoformat(), "days": inp.days, "result": res.isoformat(), "weekday": res.strftime("%A")}
    other = _parse(inp.other_date)
    return {"from": base.isoformat(), "to": other.isoformat(), "days": (other - base).days}


TOOL = Tool(
    name="current_date",
    description="Returns today's date and does date arithmetic (add days, days between dates).",
    when_to_use="The brief requires reasoning relative to today: deadlines, lead times, delivery/expiry dates, notice periods "
    "counted from now. Not needed when answers are static facts.",
    input_model=DateInput,
    output_description={"today|result|days": "string|int"},
    fn=_run,
    intent_cues=("today", "date", "deadline", "days", "lead time", "when", "schedule", "expiry", "expire", "due", "calendar", "weeks", "counting from"),
)
