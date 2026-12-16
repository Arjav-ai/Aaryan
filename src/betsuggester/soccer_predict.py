"""Write data/predictions_soccer.json: upcoming matches (full scoreline grid), player props, league outrights.

Usage: python -m betsuggester.soccer_predict
Run soccer_ingest first so results are up to date.
"""
import datetime as dt
import json
from pathlib import Path

import numpy as np
import pandas as pd

from . import espn
from . import evidence as EV
from . import preview as PV
from .model import fit_calibrated
from .soccer_ingest import CUPS as CUP_COMPS, LEAGUES as COMPETITIONS, RATINGS_ONLY, is_neutral
from .soccer_model import DOMESTIC_CUPS, TeamModel, load_matches
from .soccer_outrights import CUPS, LEAGUES as DOMESTIC, simulate, simulate_cup
from .soccer_props import FEATURES, LABELS, LINES, REQUIRED, STATS, add_features, load_player_games, regulars

OUT = Path("data/predictions_soccer.json")
DAYS_AHEAD = 7


def knockout_draw_done(league="uefa.champions") -> bool:
    """True once ESPN lists knockout-stage fixtures between named teams for this competition."""
    today = dt.datetime.now(dt.timezone.utc).date()
    for k in range(0, 8):
        ym = (pd.Timestamp(today) + pd.DateOffset(months=k)).strftime("%Y%m")
        for ev in espn.get(f"soccer/{league}/scoreboard", ttl=3600, dates=ym).get("events", []):
            if ev.get("season", {}).get("slug", "league-phase") != "league-phase":
                names = [c["team"]["displayName"] for c in ev["competitions"][0]["competitors"]]
                if not any("winner" in n.lower() or "tbd" in n.lower() or "/" in n for n in names):
                    return True
    return False


def upcoming(days=DAYS_AHEAD) -> list[dict]:
    today = dt.datetime.now(dt.timezone.utc).date()
    months = sorted({(today + dt.timedelta(days=d)).strftime("%Y%m") for d in range(days + 1)})
    out = []
    for lg, name in COMPETITIONS.items():
        for ym in months:
            for ev in espn.get(f"soccer/{lg}/scoreboard", ttl=3600, dates=ym).get("events", []):
                st = ev["status"]["type"]
                when = pd.Timestamp(ev["date"])
                if st["completed"] or st["state"] != "pre" or not (pd.Timestamp(today, tz="UTC") <= when < pd.Timestamp(today + dt.timedelta(days=days), tz="UTC")):
                    continue
                c = {x["homeAway"]: x["team"] for x in ev["competitions"][0]["competitors"]}
                if any(not c[s_].get("id") or "winner" in c[s_].get("displayName", "").lower() for s_ in ("home", "away")):
                    continue                                    # opponent not decided yet ("Winner of ...")
                out.append({"id": ev["id"], "league": lg, "league_name": name, "start": ev["date"], "date": ev["date"][:10],
                            "home_id": c["home"]["id"], "home": c["home"]["displayName"], "away_id": c["away"]["id"], "away": c["away"]["displayName"],
                            "neutral": bool(is_neutral(ev, lg)), "cup": lg in CUP_COMPS})
    return sorted(out, key=lambda m: m["start"])


def main():
    matches = load_matches()
    last = matches.date.max()
    games = upcoming()
    if not games:
        print("No upcoming football matches in the next week (international break?): publishing outrights only.")
    print(f"results through {last.date()}; {len(games)} matches in the next {DAYS_AHEAD} days")
    tm = TeamModel().fit(matches, asof=pd.Timestamp.today().normalize())

    kept = []
    for g in games:
        country = g["league"].split(".")[0] if g["league"] in DOMESTIC_CUPS else None
        kh, ka = tm.key(g["home_id"], country), tm.key(g["away_id"], country)
        low = [g[s_] for s_, k in (("home", kh), ("away", ka)) if k is None or str(k).startswith("LOW:")]
        if country and len(low) == 2:
            continue      # two lower-league sides the model cannot tell apart (tested: its chances were poor there)
        M = tm.score_matrix(g["home_id"], g["away_id"], g.get("neutral", False), country)
        g["xg_home"], g["xg_away"] = [round(x, 2) for x in tm.expected_goals(g["home_id"], g["away_id"], g.get("neutral", False), country)]
        g["grid"] = [[round(float(x), 5) for x in row] for row in M]   # grid[home goals][away goals]
        g["known"] = bool(g["home_id"] in tm.idx and g["away_id"] in tm.idx)
        yr = matches[matches.league == g["league"]]
        yr = yr[yr.season == yr.season.max()] if len(yr) else yr          # this season's teams in the competition
        comp = set(yr.home_id) | set(yr.away_id) or {g["home_id"], g["away_id"]}
        try:
            g["preview"] = PV.football(tm, g, comp, g["league_name"], country, n_matches=len(matches),
                                       since=matches.date.min().strftime("%B %Y"))
        except Exception as e:                    # the preview is extra: never lose the match over it
            print(f"  preview failed for {g['home']} v {g['away']}: {e!r}")
        if low:
            g["rough"] = f"{low[0]} plays in a lower league the model has no results for, so it is rated as a typical lower-league side: rougher chances."
        kept.append(g)
    games = kept

    # ---- evidence for the "Why this pick?" panel: each team's last five results (all competitions) and the last meetings ----
    comp_name = {**COMPETITIONS, **RATINGS_ONLY}
    tg = pd.DataFrame({"date": matches["date"], "home": matches["home_id"], "away": matches["away_id"],
                       "home_name": matches["home"], "away_name": matches["away"],
                       "hs": matches["home_goals"], "as_": matches["away_goals"],
                       # cup ties that went to extra time are stored at their 90-minute score (what bets settle on): say so
                       "comp": matches["league"].map(comp_name).fillna("") + np.where(matches["extra"].notna() & (matches["extra"] != ""), " (score after 90 min)", ""),
                       "neutral": matches["neutral"].fillna(0).astype(int) if "neutral" in matches else 0}).sort_values("date")
    for g in games:
        g["form"] = {"home": EV.team_form(tg, g["home_id"]), "away": EV.team_form(tg, g["away_id"])}
        g["h2h"] = EV.meetings(tg, g["home_id"], g["away_id"])

    # ---- player props (given the player plays) ----
    hist = load_player_games()
    by_team = {}
    for tid, grp in hist.sort_values("date").groupby("team_id"):
        by_team[tid] = grp
    rows = []
    for g in games:
        for tid, oid, home in ((g["home_id"], g["away_id"], 1), (g["away_id"], g["home_id"], 0)):
            grp = by_team.get(tid)
            if grp is None:
                continue
            recent = grp[grp.match_id.isin(list(dict.fromkeys(grp.match_id))[-5:])]
            for pid, p in recent.groupby("player_id"):
                rows.append({"match_id": f"UPC_{g['id']}", "league": g["league"], "date": pd.Timestamp(g["date"]), "team_id": tid,
                             "team": g["home"] if home else g["away"], "is_home": home, "player_id": pid, "player": p.player.iloc[-1],
                             "pos": None, "starter": np.nan, "sub_in": np.nan, "sub_out": np.nan, "shots": np.nan, "sot": np.nan, "goals": np.nan,
                             "assists": np.nan, "ga": np.nan, "fouls": np.nan, "fouled": np.nan, "yellow": np.nan, "saves": np.nan,
                             "home_id": g["home_id"], "away_id": g["away_id"], "home_goals": np.nan, "away_goals": np.nan,
                             "opp_id": oid, "team_goals": np.nan, "opp_goals": np.nan, "pos_c": np.nan, "_gid": g["id"]})
    upc = pd.DataFrame(rows)
    players = {}
    by_id = {g["id"]: g for g in games}
    for stat in (STATS if rows else []):
        feats = add_features(pd.concat([hist, upc], ignore_index=True), stat)
        past = feats[~feats.match_id.astype(str).str.startswith("UPC_")].dropna(subset=REQUIRED)
        past = regulars(past, stat)
        model = fit_calibrated(past, stat, FEATURES, LINES[stat])
        cand = feats[feats.match_id.astype(str).str.startswith("UPC_")]
        cand = regulars(cand, stat).dropna(subset=REQUIRED)
        if stat == "saves":
            # one keeper per team: the one who started its most recent match. "Started 10 of last 10" counts starts for any
            # club, so a keeper just loaned in and the one he replaced can both look like regulars.
            gk = past[(past.pos_code == 0) & (past.starter == 1)].sort_values("date").groupby("team_id").player_id.last()
            cand = cand[cand.player_id == cand.team_id.map(gk)]
        cand = cand.assign(mu=model.mean(cand))
        # each candidate's last five results, looked up once (a per-player filter on the whole history was the slow part)
        sub = hist[hist.player_id.isin(set(cand.player_id))].sort_values("date", kind="stable")
        last5 = {k: v[stat].tail(5).astype(int).tolist() for k, v in sub.groupby("player_id", sort=False)}
        byp = {k: v for k, v in sub.groupby("player_id", sort=False)}
        for _, r in cand.iterrows():
            key = (r["_gid"], r.player_id)
            p = players.setdefault(key, {"name": r.player, "team": r.team, "home": bool(r.is_home), "game": r["_gid"],
                                         "opp": (lambda g: g["away"] if g["home_id"] == r.team_id else g["home"])(by_id[r["_gid"]]),
                                         "tag": f"Started {int(round(r.start_rate10 * 10))} of last 10", "stats": {}})
            recent = last5.get(r.player_id, [])
            p["stats"][stat] = {"mu": round(float(r.mu), 3), "alpha": round(float(model.alpha), 4), "avg10": round(float(r.stat_avg10), 2), "last5": recent}
            if r.player_id in byp:   # plain history for the "Why this pick?" panel
                p["stats"][stat].update(EV.player_stat(byp[r.player_id], stat, EV.season_start(), lambda d, o=r.opp_id: d.opp_id == o, nd=2))
        print(f"{stat}: {len(cand)} players, alpha={model.alpha:.3f}")

    # ---- outrights ----
    season = int(matches.season.max())
    outrights = {}
    rng = np.random.default_rng(11)
    for lg, (name, nrel) in DOMESTIC.items():
        teams = simulate(lg, tm, matches, season, rng)
        outrights[lg] = {"name": name, "teams": teams, "markets": [
            {"key": "title", "label": "Win the league", "note": "League winner."},
            {"key": "top4", "label": "Top 4", "note": "Top 4 finish."},
            {"key": "relegated", "label": "Relegated", "note": f"Bottom {nrel} go down."}]}
        print(f"{name}: favourite {teams[0]['team']} {teams[0]['title']:.0%} to win the league")

    # European cups: league phase only. Trophy chances depend on knockout draws, so they are only given once those
    # draws have been made (nothing to show until ESPN lists knockout fixtures).
    for lg, (name, _) in CUPS.items():
        teams = simulate_cup(lg, tm, matches, season)
        knockout = knockout_draw_done(lg)
        outrights[lg] = {"name": name, "teams": teams, "markets": [
            {"key": "top8", "label": "Top 8", "note": "Top 8 skip the playoff and go straight to the last 16."},
            {"key": "playoff", "label": "Playoff (9-24)", "note": "Places 9 to 24 play off for the last 16. This middle band is the hardest to call: in testing the model did no better than a flat guess here."},
            {"key": "out", "label": "Out (25-36)", "note": "Bottom 12 are eliminated."}],
            "pending": ("The knockout draw has been made, but trophy chances for it have not been built yet: ask Claude."
                        if knockout else "Chances to win the trophy will be shown after the knockout draw. They depend on who is drawn against whom, which is not known yet.")}
        print(f"{name}: league phase only (knockout draw done: {knockout}); most likely top 8: {teams[0]['team']} {teams[0]['top8']:.0%}")

    result = {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), "data_through": str(last.date()),
              "stats": STATS, "labels": LABELS, "games": games,
              "players": sorted(players.values(), key=lambda p: (p["game"], p["team"], p["name"])), "outrights": outrights}
    OUT.write_text(json.dumps(result, separators=(",", ":")))
    print(f"wrote {OUT}: {len(games)} matches, {len(result['players'])} players, {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
