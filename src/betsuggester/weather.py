"""Game-day weather for NFL / college games from Open-Meteo (free, no key): venue from the ESPN scoreboard, place -> coordinates
from Open-Meteo's geocoder, hourly weather at kick-off + 1 hour from the historical archive (finished games) or the forecast (upcoming).

Stored in table us_weather (game_id, indoor, temp_c, wind_kmh, precip_mm). Domes and closed roofs count as indoor (no weather).
Usage: python -m betsuggester.weather            (fills games that have no row yet)
"""
import datetime as dt
import json
import sys
import time
from functools import lru_cache

import requests

from . import espn
from .db import connect
from .us_ingest import LEAGUES

GEO = "https://geocoding-api.open-meteo.com/v1/search"
ARCHIVE = "https://archive-api.open-meteo.com/v1/archive"
FORECAST = "https://api.open-meteo.com/v1/forecast"
HOURLY = "temperature_2m,wind_speed_10m,precipitation"


def ensure_table(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS us_weather (game_id TEXT PRIMARY KEY, league TEXT, indoor INTEGER, temp_c REAL, wind_kmh REAL, precip_mm REAL, place TEXT)")


def _get(url, params, tries=5):
    for i in range(tries):
        time.sleep(1.5)                     # the free tier allows a few hundred calls a minute; long date ranges count as several
        try:
            r = requests.get(url, params=params, timeout=60)
            if r.status_code == 429:
                raise requests.RequestException("rate limited")
            return r.json()
        except (requests.RequestException, ValueError):
            if i == tries - 1:
                raise
            time.sleep(30 * (i + 1))


@lru_cache(maxsize=None)
def geocode(city: str, state: str | None, country: str | None):
    r = _get(GEO, {"name": city, "count": 10, "language": "en"}).get("results") or []
    if state:   # ESPN gives US states as 2-letter codes; Open-Meteo gives the full name in admin1 -> prefer US results, then any
        r = sorted(r, key=lambda x: (x.get("country_code") != "US",))
    if country and country not in ("USA", "United States"):
        r = sorted(r, key=lambda x: (x.get("country", "") != country,))
    return (r[0]["latitude"], r[0]["longitude"]) if r else None


def venues(league: str, seasons=None) -> dict:
    """game_id -> (kickoff UTC, indoor, city, state, country) from the weekly scoreboards."""
    cfg = LEAGUES[league]; out = {}
    for season in seasons or cfg["seasons"]:
        for week in cfg["weeks"]:
            sb = espn.get(cfg["path"] + "/scoreboard", ttl=1800, dates=str(season), seasontype=2, week=week, limit=400, **cfg["extra"])
            for ev in sb.get("events", []):
                comp = ev["competitions"][0]; v = comp.get("venue") or {}; a = v.get("address") or {}
                if a.get("city"):
                    out[str(ev["id"])] = (ev["date"], bool(v.get("indoor")), a.get("city"), a.get("state"), a.get("country"))
    return out


def fetch_hourly(lat, lon, start: dt.date, end: dt.date) -> dict:
    """{'YYYY-MM-DDTHH:00': (temp, wind, precip)} in UTC."""
    recent = end >= dt.date.today() - dt.timedelta(days=6)
    url, params = (FORECAST, {"past_days": 7, "forecast_days": 8}) if recent else (ARCHIVE, {"start_date": start.isoformat(), "end_date": end.isoformat()})
    j = _get(url, {"latitude": lat, "longitude": lon, "hourly": HOURLY, "timezone": "UTC", **params})
    h = j.get("hourly") or {}
    return {t: (a, b, c) for t, a, b, c in zip(h.get("time", []), h.get("temperature_2m", []), h.get("wind_speed_10m", []), h.get("precipitation", []))}


def fill(leagues=("nfl", "cfb"), refresh_upcoming=True):
    conn = connect(); ensure_table(conn)
    have = {r[0] for r in conn.execute("SELECT game_id FROM us_weather WHERE temp_c IS NOT NULL OR indoor=1")}
    for lg in leagues:
        vs = venues(lg)
        todo = {g: v for g, v in vs.items() if g not in have}
        by_place = {}
        for g, (ko, indoor, city, st, co) in todo.items():
            if indoor:
                with conn:
                    conn.execute("INSERT OR REPLACE INTO us_weather VALUES (?,?,?,?,?,?,?)", (g, lg, 1, None, None, None, f"{city}, {st or co}"))
                continue
            by_place.setdefault((city, st, co), []).append((g, ko))
        for (city, st, co), games in by_place.items():
            try:
                loc = geocode(city, st, co)
            except (requests.RequestException, ValueError) as e:
                print("geocode failed for", city, e, file=sys.stderr); continue
            if not loc:
                continue
            kos = [dt.datetime.fromisoformat(ko.replace("Z", "+00:00")) for _, ko in games]
            past = [k for k in kos if k.date() <= dt.date.today()] or kos
            hours = {}
            try:   # per season-sized chunk (one request per place for all its finished games; forecast for the rest)
                hours.update(fetch_hourly(*loc, min(kos).date(), max(past).date()))
                if max(kos).date() > dt.date.today() - dt.timedelta(days=6):
                    hours.update(fetch_hourly(*loc, dt.date.today(), dt.date.today() + dt.timedelta(days=7)))
            except (requests.RequestException, json.JSONDecodeError, ValueError) as e:
                print("weather failed for", city, e, file=sys.stderr); continue
            rows = []
            for (g, ko), k in zip(games, kos):
                w = hours.get((k + dt.timedelta(hours=1)).strftime("%Y-%m-%dT%H:00"))
                if w and w[0] is not None:
                    rows.append((g, lg, 0, w[0], w[1], w[2], f"{city}, {st or co}"))
            with conn:
                conn.executemany("INSERT OR REPLACE INTO us_weather VALUES (?,?,?,?,?,?,?)", rows)
        n = conn.execute("SELECT COUNT(*), SUM(indoor) FROM us_weather WHERE league=?", (lg,)).fetchone()
        print(f"{lg}: {n[0]} games with weather ({n[1] or 0} indoor)")


if __name__ == "__main__":
    fill()
