"""Predictions for upcoming NFL / college football games -> data/predictions_nfl.json, data/predictions_cfb.json.

Usage: python -m betsuggester.us_predict [nfl|cfb ...]
Same file shape the NBA page already reads: games (with a score model for moneyline / spread / total) and players
(each with the stats they could be bet on, expected value and spread, and their last five games).
"""
import datetime as dt
import json
import sys
import unicodedata
from pathlib import Path

import numpy as np
import pandas as pd

from . import espn
from . import us_model as M
from . import evidence as EV
from . import preview as PV
from .odds import parse as parse_odds
from .us_ingest import LEAGUES

TAG = {"pass_yds": "Quarterback", "pass_td": "Quarterback", "pass_att": "Quarterback", "rush_yds": "Ball carrier", "rush_att": "Ball carrier", "rec_yds": "Receiver", "rec": "Receiver", "rr_yds": "Ball carrier", "td": "Ball carrier"}
# how many players per team are offered for each kind of prop
# Tested out of sample (choose on the earlier half of games, score on the later half): scaling anytime-touchdown chances by the team's
# bookmaker-implied points gained +0.007 (NFL) / +0.009 (college) log-loss, borderline; the same idea for yards and attempts gained nothing reliable.
SCRIPT_TD_POWER = 1.0
TOP = {"pass_yds": 1, "rush_yds": 4, "rec_yds": 6, "td": 8}


def norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()
    return "".join(c for c in s if c.isalnum() or c == " ").replace(" jr", "").replace(" sr", "").replace(" iii", "").replace(" ii", "").strip()


def upcoming(league: str, days: int = 8) -> list[dict]:
    cfg = LEAGUES[league]; out, seen = [], set()
    today = dt.datetime.now(dt.timezone.utc).date()
    for d in range(-1, days):
        day = today + dt.timedelta(days=d)
        try:
            sb = espn.get(cfg["path"] + "/scoreboard", ttl=0, dates=day.strftime("%Y%m%d"), limit=400, **cfg["extra"])
        except Exception as e:
            print(f"  scoreboard {day}: skipped ({e})"); continue
        for ev in sb.get("events", []):
            if ev["status"]["type"]["state"] != "pre" or ev["id"] in seen:
                continue
            seen.add(ev["id"])
            side = {c["homeAway"]: c["team"] for c in ev["competitions"][0]["competitors"]}
            book = parse_odds(ev["competitions"][0])
            out.append({"book": book, "id": ev["id"], "start": ev["date"], "date": ev["date"][:10], "home_id": side["home"]["id"], "away_id": side["away"]["id"],
                        "home": side["home"].get("abbreviation", ""), "away": side["away"].get("abbreviation", ""),
                        "home_name": side["home"]["displayName"], "away_name": side["away"]["displayName"]})
    return sorted(out, key=lambda g: g["start"])


def injuries(league: str) -> dict:
    if league != "nfl":
        return {}
    out = {}
    try:
        for tm in espn.get("football/nfl/injuries", ttl=0).get("injuries", []):
            for i in tm.get("injuries", []):
                out[norm(i["athlete"]["displayName"])] = {"status": i.get("status", ""), "note": i.get("shortComment", "")}
    except Exception as e:
        print("  injuries: skipped", e)
    return out


def main(league: str):
    g, p = M.load(league)
    asof = pd.Timestamp(dt.datetime.now(dt.timezone.utc).date())
    games = upcoming(league)
    out = Path(f"data/predictions_{league}.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    meta = {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), "data_through": str(g.date.max().date()),
            "labels": M.STATS, "stats": M.STAT_ORDER}
    if not games:
        print(f"{league}: no upcoming games found; publishing an empty list")
        out.write_text(json.dumps({**meta, "games": [], "players": []})); return
    gm = M.fit_games(g, asof, **M.GAME_FIT[league])
    pj = M.Projector(g, p, league=league)
    inj = injuries(league)
    names = p.drop_duplicates("player_id", keep="last").set_index("player_id")["player"].to_dict()
    cutoff = {t: sorted(d)[-4:][0] for t, d in pj.team_dates.items()}
    lg_implied = float((g.dropna(subset=["spread", "total"]).total / 2).mean()) if g["total"].notna().any() else None   # average points a team is expected to score
    cand = {}
    for r in p[p.date >= p.team_id.map(cutoff)].itertuples(index=False):
        cand.setdefault(r.team_id, set()).add(r.player_id)
    # evidence for the "Why this pick?" panel: the same role-filtered games the model uses, with the opponent of each
    pg = p.merge(g[["game_id", "home_id", "away_id"]], on="game_id")
    pg = pg.assign(opp_id=np.where(pg.team_id == pg.home_id, pg.away_id, pg.home_id))
    pg = pg[pg.date < asof].sort_values("date", kind="stable")
    byrole = {stat: {pid: d for pid, d in pg[pg[rc] >= thr].groupby("player_id", sort=False)} for stat, (rc, thr) in pj.role.items()}
    done = g[g.home_pts.notna() & g.away_pts.notna() & (g.date < asof)]
    tg = pd.DataFrame({"date": done.date, "home": done.home_id, "away": done.away_id, "home_name": done.home, "away_name": done.away,
                       "hs": done.home_pts, "as_": done.away_pts, "neutral": done.neutral.fillna(0).astype(int)}).sort_values("date")
    since = EV.season_start()
    out_games, out_players, skipped = [], [], 0
    for gm_ in games:
        try:
            mh, ma = gm.expected_points(gm_["home_id"], gm_["away_id"])
            gm_["nba"] = {"mu_home": round(mh, 1), "mu_away": round(ma, 1), "mu_margin": round(mh - ma, 2), "mu_total": round(mh + ma, 1),
                          "sd_margin": M.SD_MARGIN[league], "sd_total": M.SD_TOTAL[league], "home_b2b": 0, "away_b2b": 0, "adj_margin": 0, "adj_notes": []}
            hl = M.GAME_FIT[league]["half_life"]
            gm_["preview"] = PV.points_model(gm, gm_["home_id"], gm_["away_id"], 0, 0, M.SD_MARGIN[league], names={"home": gm_.get("home_name") or gm_["home"], "away": gm_.get("away_name") or gm_["away"]},
                                             league="the NFL" if league == "nfl" else "college football",
                                             method=PV.NFL_METHOD.format(n=len(done), since=done.date.min().strftime("%B %Y"), hl=f"{round(hl / 30)} months"),
                                             ignores=PV.NFL_IGNORES if league == "nfl" else PV.CFB_IGNORES)
        except KeyError:
            gm_["nba"] = None; skipped += 1            # a team the model has never seen (e.g. a small-college opponent): props only
        gm_["form"] = {"home": EV.team_form(tg, gm_["home_id"]), "away": EV.team_form(tg, gm_["away_id"])}
        gm_["h2h"] = EV.meetings(tg, gm_["home_id"], gm_["away_id"])
        b = gm_.get("book")
        team_implied = {}
        if b and b.get("spread") and b.get("total"):
            h = b["spread"]["line"]; tot = b["total"]["line"]
            team_implied = {gm_["home_id"]: tot / 2 - h / 2, gm_["away_id"]: tot / 2 + h / 2}
        for team, opp, home, tabbr, oabbr in ((gm_["home_id"], gm_["away_id"], True, gm_["home"], gm_["away"]), (gm_["away_id"], gm_["home_id"], False, gm_["away"], gm_["home"])):
            cur = {}
            script = (team_implied[team] / lg_implied) ** SCRIPT_TD_POWER if team in team_implied and lg_implied else None
            for pid in cand.get(team, ()):
                nm = names.get(pid, "")
                st = inj.get(norm(nm), {}).get("status", "")
                if st.lower().startswith("out"):
                    continue
                for stat in M.STAT_ORDER:
                    res = pj.project(pid, stat, team, opp, asof)
                    if res:
                        mu = res[0]
                        if stat == "td" and script is not None:        # touchdowns follow the points the bookmaker expects from this team
                            mu *= script
                        cur.setdefault(pid, {})[stat] = mu
            chosen = set()
            for key, k in TOP.items():
                ranked = sorted((pid for pid in cur if key in cur[pid]), key=lambda x: -cur[x][key])[:k]
                chosen.update(ranked)
            for pid in chosen:
                stats = {}
                for stat, mu in cur[pid].items():
                    if stat in ("pass_td", "pass_att") and "pass_yds" not in cur[pid]:
                        continue
                    arr = pj.series[stat][pid]; arr = arr[arr[:, 0] < asof]
                    vals = [int(v) for v in arr[:, 1]]
                    stats[stat] = {"mu": round(float(mu), 2), "alpha": M.ALPHA[league][stat], "avg10": round(float(np.mean(vals[-8:])), 1), "last5": vals[-5:]}
                    if pid in byrole[stat]:
                        stats[stat].update(EV.player_stat(byrole[stat][pid], stat, since, lambda d, o=opp: d.opp_id == o))
                if not stats:
                    continue
                main = max(stats, key=lambda s: stats[s]["mu"] / max(pj.lg[s], 1e-9) if s in ("pass_yds", "rush_yds", "rec_yds") else 0)
                inf = inj.get(norm(names[pid]), {})
                out_players.append({"name": names[pid], "team": tabbr, "opp": oabbr, "home": home, "game": gm_["id"], "minutes": None, "tag": TAG[main],
                                    "stats": stats, "status": (inf.get("status") or None), "note": (inf.get("note") or None), "teammates_out": [], "teammates_out_pts": 0})
        out_games.append(gm_)
    out.write_text(json.dumps({**meta, "games": out_games, "players": out_players}, separators=(",", ":")))
    print(f"wrote {out}: {len(out_games)} games ({skipped} without a score model), {len(out_players)} players, {out.stat().st_size // 1024} KB")


if __name__ == "__main__":
    for lg in sys.argv[1:] or ["nfl", "cfb"]:
        main(lg)
