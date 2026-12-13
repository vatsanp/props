"""Kickoff forecasts for outdoor games, from Open-Meteo (free, no key).

One request covers every outdoor game: Open-Meteo takes comma-separated
coordinates and answers with one forecast per location. Only stadium
coordinates are sent. Each game gets the mean of the three hours from kickoff,
the same window the wind effect was fitted on (see props.py).
"""

from __future__ import annotations

from typing import Dict, List, Optional

from .. import stadiums
from . import http

FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
HOURLY = "wind_speed_10m,wind_gusts_10m,temperature_2m,precipitation"
#: Open-Meteo forecasts 16 days out at most; a week is all the build needs.
FORECAST_DAYS = 8
HOURS = 3


def forecast_games(games: List[dict], sess=None) -> Dict[str, dict]:
    """game id -> weather, for the given games. Domes and retractable roofs get
    {"roof": ...} and no forecast; unknown stadiums and games outside the
    forecast range get nothing. Raises if Open-Meteo cannot be reached."""
    out: Dict[str, dict] = {}
    wanted = []
    for game in games:
        stadium = stadiums.get(game.get("stadium_id"))
        if stadium is None or not game.get("kickoff"):
            continue
        if stadium.roof != "outdoor":
            out[game["id"]] = {"roof": stadium.roof}
            continue
        wanted.append((game, stadium))
    if not wanted:
        return out

    sess = sess or http.session()
    params = {
        "latitude": ",".join(f"{s.lat:.4f}" for _, s in wanted),
        "longitude": ",".join(f"{s.lon:.4f}" for _, s in wanted),
        "hourly": HOURLY,
        "wind_speed_unit": "mph",
        "temperature_unit": "fahrenheit",
        "precipitation_unit": "inch",
        "timezone": "UTC",
        "forecast_days": FORECAST_DAYS,
    }
    try:
        response = sess.get(FORECAST_URL, params=params, timeout=http.TIMEOUT)
        response.raise_for_status()
        body = response.json()
    except Exception as exc:  # noqa: BLE001 - the caller records it
        raise http.FetchError(f"Open-Meteo forecast failed: {exc}") from exc
    # One location answers with an object, several with a list.
    forecasts = body if isinstance(body, list) else [body]
    # No fetch time per game: it would rewrite schedule.json on every build.
    # The manifest's open_meteo source says when it was fetched.
    for (game, _), forecast in zip(wanted, forecasts):
        weather = at_kickoff(forecast.get("hourly") or {}, game["kickoff"])
        if weather is not None:
            out[game["id"]] = {**weather, "roof": "outdoor"}
    return out


def at_kickoff(hourly: dict, kickoff: str) -> Optional[dict]:
    """Mean of the HOURS hourly values from kickoff's hour, or None if the
    forecast does not reach it."""
    times = hourly.get("time") or []
    start = kickoff[:13] + ":00"  # "2026-12-13T18:00:00Z" -> "2026-12-13T18:00"
    if start not in times:
        return None
    i = times.index(start)

    def mean(key: str) -> Optional[float]:
        values = [v for v in (hourly.get(key) or [])[i:i + HOURS] if v is not None]
        return round(sum(values) / len(values), 1) if values else None

    wind = mean("wind_speed_10m")
    if wind is None:
        return None
    precip = [v for v in (hourly.get("precipitation") or [])[i:i + HOURS] if v is not None]
    return {
        "wind_mph": wind,
        "gust_mph": mean("wind_gusts_10m"),
        "temp_f": mean("temperature_2m"),
        "precip_in": round(sum(precip), 2) if precip else None,
    }
