"""Safety checks on the refreshed data before anything is published.

Exit code 0 = safe to publish. Prints one line per sport. Usage: python -m betsuggester.check_outputs
"""
import datetime as dt
import json
import math
import sqlite3
import sys
from pathlib import Path

from .db import DB_PATH

MIN_ROWS = {"games": 1580, "player_games": 34000, "soccer_matches": 2500, "soccer_player_games": 79000, "us_games": 1500, "us_player_games": 85000, "tennis_matches": 19000}   # floors: today's counts
MAX_AGE_HOURS = 3


def age_hours(d):
    return (dt.datetime.now(dt.timezone.utc) - dt.datetime.fromisoformat(d["generated_at"] + ("+00:00" if "+" not in d["generated_at"] else ""))).total_seconds() / 3600


def check_players(d, min_players, problems):
    # scale with the number of games: a quiet week (end of season, 2 games) has few players and is not broken data;
    # at least 3 players per game, up to the usual minimum
    need = min(min_players, 3 * len(d["games"]))
    if len(d["players"]) < need:
        problems.append(f"only {len(d['players'])} players for {len(d['games'])} games (expected at least {need})")
    for p in d["players"]:
        for s, v in p["stats"].items():
            if not all(math.isfinite(x) for x in (v["mu"], v["alpha"], v["avg10"])) or v["mu"] < 0 or not 0 < v["alpha"] <= 1:
                problems.append(f"bad numbers for {p['name']} {s}"); return


PUBLISHED = ["predictions.json", "predictions_soccer.json", "predictions_nfl.json", "predictions_cfb.json", "predictions_tennis.json",
             "results.json", "live.json", "scorecard.json", "calibration.json", "prediction_log.json", "photos.json", "postgame.json"]


def strict_json_problems() -> list[str]:
    """Every file the page reads must be strict JSON: Python happily writes NaN/Infinity, browsers refuse the whole file."""
    out = []
    def reject(c):
        raise ValueError(f"contains {c}")
    for f in PUBLISHED:
        p = Path("data") / f
        if p.exists():
            try:
                json.loads(p.read_text(), parse_constant=reject)
            except ValueError as e:
                out.append(f"{f}: not readable by the page ({e})")
    return out


def main() -> int:
    bad = False
    for p in strict_json_problems():
        print("FILE PROBLEM:", p); bad = True
    conn = sqlite3.connect(DB_PATH)
    for t, floor in MIN_ROWS.items():
        n = conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
        if n < floor:
            print(f"DATABASE PROBLEM: {t} has {n} rows (expected at least {floor})"); bad = True
    for name, path, min_players in (("NBA", "data/predictions.json", 50), ("Football", "data/predictions_soccer.json", 200), ("NFL", "data/predictions_nfl.json", 40), ("College", "data/predictions_cfb.json", 100), ("Tennis", "data/predictions_tennis.json", 0)):
        problems = []
        try:
            d = json.loads(Path(path).read_text())
            age = age_hours(d)
            if d["games"] and name != "Tennis":
                check_players(d, min_players, problems)
            elif not d["games"]:
                print(f"  note: {name} has no upcoming games right now (break / off-season): that is fine")
            if name in ("NBA", "NFL", "College"):
                lo, hi, mx = {"NBA": (170, 270, 30), "NFL": (20, 80, 35), "College": (20, 110, 60)}[name]
                for g in d["games"]:
                    n = g.get("nba")
                    if name != "NBA" and n is None:
                        continue          # a team the model has not seen: props only
                    if not n or not all(math.isfinite(n[k]) for k in ("mu_home", "mu_away", "mu_margin", "mu_total")) or not (lo < n["mu_total"] < hi) or abs(n["mu_margin"]) > mx:
                        problems.append(f"bad game numbers for {g['away']} at {g['home']}"); break
            if name == "Football":
                for g in d["games"]:
                    if not 0.999 < sum(map(sum, g["grid"])) < 1.001:
                        problems.append(f"scoreline grid does not add to 100% for {g['home']} v {g['away']}"); break
                for lg, o in d["outrights"].items():
                    for m in o["markets"]:
                        tot = sum(t[m["key"]] for t in o["teams"])
                        if not any(abs(tot - k) < 0.1 for k in (1, 4, 2, 3, 8, 16, 12)):
                            problems.append(f"{o['name']} {m['label']} adds to {tot:.2f}")
            if name == "Tennis":
                for g in d["games"]:
                    n = g["nba"]
                    if not (0 < g["p_home"] < 1) or not all(math.isfinite(n[k]) for k in ("mu_total", "sd_total", "mu_margin", "sd_margin")) or not (8 < n["mu_total"] < 60) or n["sd_total"] <= 0:
                        problems.append(f"bad tennis numbers for {g['home']} v {g['away']}"); break
            status = "FRESH" if age <= MAX_AGE_HOURS else f"STALE ({age:.0f}h old: refresh did not produce new predictions)"
        except Exception as e:
            problems.append(f"unreadable: {e}"); status = "INVALID"
        if problems:
            status = "INVALID"; bad = True
        print(f"{name}: {status}" + (f" | {'; '.join(problems)}" if problems else ""))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
