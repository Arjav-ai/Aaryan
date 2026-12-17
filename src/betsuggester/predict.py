"""Make predictions for upcoming NBA games and write data/predictions.json.

Usage: python -m betsuggester.predict
Needs: games already downloaded (betsuggester.ingest). Pulls the schedule and injury list from ESPN.
"""
import datetime as dt
import json
import re
import unicodedata
from pathlib import Path
from zoneinfo import ZoneInfo

import numpy as np
import pandas as pd
import requests

from .nba_injury_adjust import p_out
from . import nba_lineup as LU
from .odds import parse as parse_odds
from . import preview as PV
from .nba_game_model import SD_MARGIN, SD_TOTAL, GameModel, add_rest, load_games
from .features import (ABSENCE_WINDOW, FEATURES, ROTATION_MINUTES, absence_numbers, add_features,
                       load_player_games, rotation_snapshot)
from . import selfcorrect as SC
from . import evidence as EV
from .model import STATS, fit_calibrated

ESPN = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
OUT = Path("data/predictions.json")
# ESPN abbreviation -> Basketball-Reference abbreviation (only the ones that differ)
ESPN_TO_BBR = {"BKN": "BRK", "CHA": "CHO", "GS": "GSW", "NO": "NOP", "NY": "NYK", "PHX": "PHO", "SA": "SAS", "UTAH": "UTA", "WSH": "WAS"}
STAT_LABEL = {"pts": "Points", "reb": "Rebounds", "ast": "Assists", "fg3": "Threes", "pra": "Pts + reb + ast", "pr": "Pts + reb", "pa": "Pts + ast", "ra": "Reb + ast",
              "stl": "Steals", "blk": "Blocks", "tov": "Turnovers"}


def norm(name: str) -> str:
    """'Nikola Jokić Jr.' -> 'nikola jokic' so ESPN and Basketball-Reference names match."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[.']", "", s)
    return re.sub(r"\b(jr|sr|ii|iii|iv)\b", "", s).replace("-", " ").strip()


def get_json(url: str, **params) -> dict:
    r = requests.get(url, params=params, timeout=40, headers={"User-Agent": "Mozilla/5.0"})
    r.raise_for_status()
    return r.json()


def upcoming_games(days: int = 4) -> list[dict]:   # 4 days: quiet nights (2-3 games) would otherwise leave the page nearly empty
    today = dt.datetime.now(ZoneInfo("America/New_York")).date()
    games = []
    for d in range(days):
        day = today + dt.timedelta(days=d)
        for ev in get_json(f"{ESPN}/scoreboard", dates=day.strftime("%Y%m%d"))["events"]:
            if ev["status"]["type"]["state"] != "pre":
                continue  # already started or finished
            comp = ev["competitions"][0]["competitors"]
            side = {c["homeAway"]: c["team"]["abbreviation"] for c in comp}
            code = lambda a: ESPN_TO_BBR.get(a, a)
            b = parse_odds(ev["competitions"][0]) or {}
            games.append({"id": ev["id"], "start": ev["date"], "home": code(side["home"]), "away": code(side["away"]),
                          "date": pd.Timestamp(ev["date"]).tz_convert("America/New_York").date().isoformat(),
                          "_line": {"spread": (b.get("spread") or {}).get("line"), "total": (b.get("total") or {}).get("line"),
                                    "provider": b.get("provider")} if b.get("spread") else None})
    return games


def injury_list() -> dict[str, dict]:
    out = {}
    for team in get_json(f"{ESPN}/injuries")["injuries"]:
        for i in team["injuries"]:
            out[norm(i["athlete"]["displayName"])] = {"status": i["status"], "note": i.get("shortComment", "")}
    return out


def add_game_predictions(games):
    """Game-level model, three steps:
    1. team model: each team's usual strength from its results (attack, defence, home court, back-to-backs);
    2. line-up ratings: adjusted for the players available tonight (ESPN injury list), by their recent production
       and usual minutes (nba_lineup: margin miss 11.55 -> 11.17 points on 1,522 unseen games);
    3. bookmaker blend: when DraftKings has a line, the chances sit close to it, keeping a 15% share of our number
       (the line alone beat every blend in testing, and betting our disagreements with it lost money)."""
    injuries = injury_list()
    gg = add_rest(load_games())
    gm = GameModel().fit(gg, asof=pd.Timestamp.today().normalize())
    P = LU.prepare()
    last = {}
    for r in gg.itertuples(index=False):
        last[r.home] = last[r.away] = r.date
    for g in games:
        d = pd.Timestamp(g["date"])
        hb, ab = (int(t in last and (d - last[t]).days <= 1) for t in (g["home"], g["away"]))
        th, ta = gm.expected_points(g["home"], g["away"], hb, ab)
        team_m, team_t = th - ta, th + ta
        lu = LU.game(P, g["home"], g["away"], team_m, team_t, injuries, norm, p_out)
        lu_m, lu_t = (lu["m"], lu["t"]) if lu else (team_m, team_t)
        line = g.pop("_line", None)
        fm, ft, sdm, sdt = LU.blend(lu_m, lu_t, line)
        mh, ma = (ft + fm) / 2, (ft - fm) / 2
        notes = lu["notes"] if lu else []
        if line and line.get("spread") is not None and abs(lu_m + float(line["spread"])) >= LU.EARLY_GAP:
            gap = lu_m + float(line["spread"])            # our margin minus the bookmaker's (spread = home handicap)
            g["early"] = {"side": "home" if gap > 0 else "away", "line": float(line["spread"]), "model": round(lu_m, 1),
                          "gap": round(abs(gap), 1), "provider": line.get("provider") or "DraftKings"}
        g["nba"] = {"mu_home": round(mh, 1), "mu_away": round(ma, 1), "mu_margin": round(fm, 2), "mu_total": round(ft, 1),
                    "sd_margin": sdm, "sd_total": sdt, "home_b2b": hb, "away_b2b": ab,
                    "adj_margin": round(fm - team_m, 2), "adj_notes": notes,
                    "whatif": (lu or {}).get("whatif", {}), "model_margin": round(lu_m, 2), "model_total": round(lu_t, 1), "team_margin": round(team_m, 2),
                    "line_used": line, "w_model": LU.W_MODEL if line else 1.0}
        extras = []
        if lu:
            who = ", ".join(f"{n['player']} ({n['status']})" for n in notes[:4])
            dm_l = lu_m - team_m
            extras.append({"k": "Tonight's line-up", "dm": dm_l,
                           "txt": (f"Rates the players available tonight by their recent production and usual minutes. " +
                                   (f"Missing or doubtful: {who}. " if who else "No one important is listed out. ") +
                                   f"Moves the expected margin {abs(dm_l):.1f} points from the team ratings.")})
        if line:
            dm_b = fm - lu_m
            prov = line.get("provider") or "The bookmaker"
            prov_s = prov + ("'" if prov.endswith("s") else "'s")
            fav = lambda m: f"{g['home'] if m >= 0 else g['away']} by {abs(m):.1f}"
            extras.append({"k": f"{prov_s} line", "dm": dm_b,
                           "txt": f"{prov_s} spread has {fav(-float(line['spread']))}. It has been more accurate than our model, so the chances lean "
                                  f"{int(round((1 - LU.W_MODEL) * 100))}% on it. Our model alone: {fav(lu_m)}."})
        g["preview"] = PV.points_model(gm, g["home"], g["away"], hb, ab, sdm, 0.0, (),
                                       {"home": g.get("home_name") or g["home"], "away": g.get("away_name") or g["away"]}, "the NBA",
                                       method=PV.NBA_METHOD.format(n=len(gg), since=gg.date.min().strftime("%B %Y")), ignores=PV.NBA_IGNORES,
                                       extras=extras, exp=[round(mh, 1), round(ma, 1)])


def main():
    hist = load_player_games()
    games = upcoming_games()
    if games:
        add_game_predictions(games)
    if not games:
        from .model import LINE_OFFSETS
        print("No upcoming NBA games found right now: publishing an empty list.")
        OUT.parent.mkdir(parents=True, exist_ok=True)
        OUT.write_text(json.dumps({"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
                                   "data_through": str(hist.date.max().date()), "games": [], "labels": STAT_LABEL, "players": []}))
        return
    injuries = injury_list()
    names = (hist.drop_duplicates(["team", "is_home"]).assign(full=lambda d: np.where(d.is_home == 1, d.home_team, d.away_team))
             .set_index("team")["full"].to_dict())
    last_date = hist.date.max()
    print(f"history through {last_date.date()}; {len(games)} upcoming games")

    # Who is in each team's rotation right now (last 10 team games), and who among them is ruled out?
    first = add_features(hist, "pts")  # gives min_post10 / stat_post10 for the snapshot
    rows, teams_info = [], {}
    for g in games:
        for team, opp, home in ((g["home"], g["away"], 1), (g["away"], g["home"], 0)):
            tdf = first[first.team == team]
            recent = list(dict.fromkeys(tdf.game_id))[-ABSENCE_WINDOW:]
            tdf = tdf[tdf.game_id.isin(recent)].sort_values(["date", "game_id"])
            rot = rotation_snapshot(tdf[["player", "min_post10", "stat_post10"]].itertuples(index=False, name=None))
            out_names = {p for p in rot if injuries.get(norm(p), {}).get("status", "").lower().startswith("out")}
            absent = absence_numbers(rot, out_names)
            teams_info[(g["id"], team)] = {"out": sorted(out_names), **absent}
            for p, (mn, st) in rot.items():
                if p in out_names:
                    continue
                rows.append({"game_id": f"UPC_{g['id']}", "team": team, "is_home": home, "player": p, "minutes": np.nan,
                             "pts": np.nan, "reb": np.nan, "ast": np.nan, "fg3": np.nan, "stl": np.nan, "blk": np.nan, "tov": np.nan,
                             "date": pd.Timestamp(g["date"]), "season": 2027,
                             "home_team": names[g["home"]], "away_team": names[g["away"]],
                             "opp": names[opp], "_gid": g["id"]})
    upc = pd.DataFrame(rows)

    players = {}
    learned = {}
    since = hist[hist.season == hist.season.max()].date.min()      # this season's first game
    # each team's last five results and the last meetings of the two teams (regular season and playoffs)
    tg = load_games(regular_season_only=False).rename(columns={"home_pts": "hs", "away_pts": "as_"})
    tg = tg.assign(home_name=tg.home.map(names).fillna(tg.home), away_name=tg.away.map(names).fillna(tg.away)).sort_values("date")
    for g in games:
        g["form"] = {"home": EV.team_form(tg, g["home"]), "away": EV.team_form(tg, g["away"])}
        g["h2h"] = EV.meetings(tg, g["home"], g["away"])
    for stat in STATS:
        full = pd.concat([hist, upc], ignore_index=True)
        feats = add_features(full, stat)
        train = feats.dropna(subset=FEATURES)
        train = train[(train.games_prior >= 5) & (train.min_avg10 >= 15) & train.game_id.map(lambda x: not x.startswith("UPC_"))]
        model = fit_calibrated(train, stat)
        cand = feats[feats.game_id.str.startswith("UPC_")]
        cand = cand[(cand.games_prior >= 5) & (cand.min_avg10 >= 15)].dropna(subset=FEATURES)
        cand = cand.assign(mu=model.mean(cand))
        # self-correction: learn from the model's misses on games it had not seen, by cause (minutes / per minute)
        hold = train[train.date >= model.cut]
        learned[stat] = SC.learn(hold, model.reg0.predict(hold[model.features]), stat, model.alpha)
        last = train.sort_values(["date", "game_id"]).groupby("player").tail(1)
        lm, lq = SC.misses(last, model.reg0.predict(last[model.features]), stat)
        lastmap = {p: (d, a, b) for p, d, a, b in zip(last.player, last.date, lm, lq)}
        w = learned[stat]; forms = {}
        if w["on"]:
            mus = []
            for r in cand.itertuples(index=False):
                lg = lastmap.get(r.player)
                if lg is None or (r.date - lg[0]).days > SC.MAX_GAP_DAYS:
                    mus.append(r.mu); continue
                mus.append(r.mu * float(SC.factor(w["w_min"], w["w_rate"], lg[1], lg[2])))
                pct, why = SC.explain(lg[1], lg[2], w["w_min"], w["w_rate"])
                if pct:
                    forms[r.player] = [pct, why]
            cand = cand.assign(mu=mus)
        # each candidate's last five results, looked up once (a per-player filter on the whole history was the slow part)
        sub = hist[hist.player.isin(set(cand.player))].sort_values("date", kind="stable")
        last5 = {k: v[stat].tail(5).astype(int).tolist() for k, v in sub.groupby("player", sort=False)}
        byp = {k: v for k, v in sub.groupby("player", sort=False)}
        for _, r in cand.iterrows():
            key = (r["_gid"], r.player)
            p = players.setdefault(key, {
                "name": r.player, "team": r.team, "opp": next(x for x in (g["away"] if g["home"] == r.team else g["home"] for g in games if g["id"] == r["_gid"])),
                "home": bool(r.is_home), "game": r["_gid"], "minutes": round(float(r.min_avg10), 1), "stats": {}})
            recent = last5.get(r.player, [])
            p["stats"][stat] = {"mu": round(float(r.mu), 2), "alpha": round(float(model.alpha), 4),
                                "avg10": round(float(r.stat_avg10), 1), "last5": recent}
            if r.player in byp:      # evidence for the "Why this pick?" panel: plain history, not model output
                p["stats"][stat].update(EV.player_stat(byp[r.player], stat, since, lambda d, o=r.opp: d.opp == o))
            if r.player in forms:
                p["stats"][stat]["form"] = forms[r.player]      # [percent, why] from the self-correction
        print(f"{stat}: {len(cand)} players, spread alpha={model.alpha:.3f}, self-correction {learned[stat]}")

    for p in players.values():
        inj = injuries.get(norm(p["name"]))
        p["status"] = inj["status"] if inj else None
        p["note"] = inj["note"] if inj else None
        info = teams_info[(p["game"], p["team"])]
        p["teammates_out"] = info["out"]
        p["teammates_out_pts"] = round(info["out_stat"], 1)

    result = {
        "generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
        "data_through": str(last_date.date()),
        "games": [{**g, "home_name": names[g["home"]], "away_name": names[g["away"]],
                   "preview": PV.rename(g.get("preview"), {g["home"]: names[g["home"]], g["away"]: names[g["away"]]})} for g in games],
        "labels": STAT_LABEL, "stats": STATS, "selfcorrect": learned,
        "players": sorted(players.values(), key=lambda p: (p["game"], p["team"], -p["minutes"])),
    }
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(result, separators=(",", ":")))
    print(f"wrote {OUT}: {len(result['players'])} players in {len(games)} games")


if __name__ == "__main__":
    main()
