"""Keyless public weather API (open-meteo geocoding + forecast)."""
from __future__ import annotations

import httpx
from pydantic import BaseModel, Field

from .base import Tool, ToolContext


class WeatherInput(BaseModel):
    location: str = Field(..., min_length=2, max_length=100, description="City or place name, e.g. 'Rotterdam'")
    days: int = Field(3, ge=1, le=7)


def _run(inp: WeatherInput, ctx: ToolContext):
    with httpx.Client(timeout=15) as http:
        g = http.get("https://geocoding-api.open-meteo.com/v1/search", params={"name": inp.location, "count": 1})
        g.raise_for_status()
        results = g.json().get("results") or []
        if not results:
            raise ValueError(f"location '{inp.location}' not found")
        loc = results[0]
        f = http.get(
            "https://api.open-meteo.com/v1/forecast",
            params={
                "latitude": loc["latitude"],
                "longitude": loc["longitude"],
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,wind_speed_10m_max",
                "current": "temperature_2m,wind_speed_10m",
                "forecast_days": inp.days,
                "timezone": "auto",
            },
        )
        f.raise_for_status()
        data = f.json()
    return {
        "location": f"{loc.get('name')}, {loc.get('country', '')}".strip(", "),
        "current": data.get("current"),
        "daily": data.get("daily"),
        "source": "open-meteo.com",
    }


TOOL = Tool(
    name="weather_api",
    description="Live weather and up to 7-day forecast for a named location (open-meteo, no key).",
    when_to_use="The brief explicitly involves weather, sea/port conditions, forecasts, or outdoor planning that depends on live weather.",
    input_model=WeatherInput,
    output_description={"location": "string", "current": "object", "daily": "object", "source": "string"},
    fn=_run,
    intent_cues=("weather", "forecast", "temperature", "wind", "rain", "storm", "sea state", "wave", "climate", "conditions at"),
)
