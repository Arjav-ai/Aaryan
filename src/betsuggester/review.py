"""Monthly review: where the model's predictions went wrong, broken down by situation.

REPORT ONLY: nothing here changes a prediction. It reads the prediction log (every pre-game number the page showed)
and the finished games in the database, then asks, for each situation (home or away, back-to-back, how big the
expectation was, league, position, started or came off the bench, ...), whether the results were consistently higher
or lower than predicted. A situation is only flagged when it differs from the rest of that stat (or of all stats) by more
than luck explains (z >= 3 on at least 150 predictions) and by at least 3%. A stat that runs high or low overall is
flagged on its own line, so the situations inside it are not all flagged for repeating the same miss.

Two windows: the last 30 days (refreshed every day, shown on the Model tab) and each finished calendar month (saved
once in the prediction log under "reviews", so the months can be compared later).
"""
import datetime as dt
import math
from collections import defaultdict

import numpy as np
import pandas as pd
from scipy import stats

MIN_N, Z_FLAG, MIN_REL = 150, 3.0, 0.03
NBA_STATS = ["pts", "reb", "ast", "fg3", "stl", "blk", "tov"]
COMBOS = {"pra": ("pts", "reb", "ast"), "pr": ("pts", "reb"), "pa": ("pts", "ast"), "ra": ("reb", "ast")}
SOC_STATS = ["shots", "sot", "goals", "assists", "fouls", "fouled", "yellow", "saves"]
STAT_NAMES = {"pts": "Points", "reb": "Rebounds", "ast": "Assists", "fg3": "Threes", "pra": "Pts + reb + ast", "pr": "Pts + reb",
              "pa": "Pts + ast", "ra": "Reb + ast", "stl": "Steals", "blk": "Blocks", "tov": "Turnovers", "shots": "Shots",
              "sot": "Shots on target", "goals": "Goals", "assists": "Assists", "ga": "Goals + assists", "fouls": "Fouls committed",
              "fouled": "Fouls won", "yellow": "Yellow card", "saves": "Saves"}
# Dimensions known before the game can be used to predict; the others only explain misses afterwards.
BEFORE = {"Where", "Rest", "Expected", "League", "Position", "Favourite"}


def lname(code):
    from .soccer_ingest import LEAGUES
    return LEAGUES.get(code, code or "Unknown")


def pos_group(p):
    p = p.upper() if isinstance(p, str) else ""
    if p.startswith("G"):
        return "Goalkeeper"
    if "B" in p or p.startswith("CD"):
        return "Defender"
    if "M" in p:
        return "Midfielder"
    return "Forward" if p else "Unknown"


def context(conn):
    """key -> finished game with each player's stats plus the situation, for NBA and football (soccer)."""
    idx = {}
    g = pd.read_sql_query("""SELECT g.game_id, g.date, g.home_pts, g.away_pts, hp.team AS home, ap.team AS away FROM games g
        JOIN (SELECT DISTINCT game_id, team FROM player_games WHERE is_home = 1) hp USING (game_id)
        JOIN (SELECT DISTINCT game_id, team FROM player_games WHERE is_home = 0) ap USING (game_id)""", conn)
    played = defaultdict(set)
    for r in g.itertuples(index=False):
        played[r.home].add(r.date); played[r.away].add(r.date)
    prev = lambda team, d: (pd.Timestamp(d) - pd.Timedelta(days=1)).strftime("%Y-%m-%d") in played[team]
    pl = pd.read_sql_query("SELECT game_id, player, is_home, minutes, pts, reb, ast, fg3, stl, blk, tov FROM player_games", conn)
    by = {k: x for k, x in pl.groupby("game_id")}
    for r in g.itertuples(index=False):
        p = by.get(r.game_id)
        players = {}
        if p is not None:
            for x in p.itertuples():
                v = {s: float(getattr(x, s)) for s in NBA_STATS}
                for c, parts in COMBOS.items():
                    v[c] = sum(v[s] for s in parts)
                players[x.player] = {"v": v, "home": bool(x.is_home), "min": float(x.minutes or 0)}
        idx[f"nba|{r.date}|{r.home}"] = {"hp": r.home_pts, "ap": r.away_pts, "players": players,
                                         "b2b_h": prev(r.home, r.date), "b2b_a": prev(r.away, r.date)}
    g = pd.read_sql_query("SELECT match_id, league, home_goals, away_goals FROM soccer_matches", conn)
    pl = pd.read_sql_query("SELECT match_id, player, is_home, pos, starter, " + ", ".join(SOC_STATS) + " FROM soccer_player_games", conn)
    by = {k: x for k, x in pl.groupby("match_id")}
    for r in g.itertuples(index=False):
        p = by.get(r.match_id)
        players = {}
        if p is not None:
            for x in p.itertuples():
                v = {s: float(getattr(x, s) or 0) for s in SOC_STATS}
                v["ga"] = v["goals"] + v["assists"]
                players[x.player] = {"v": v, "home": bool(x.is_home), "pos": pos_group(x.pos), "starter": bool(x.starter)}
        idx[f"football|{r.match_id}"] = {"hp": r.home_goals, "ap": r.away_goals, "league": r.league, "players": players}
    return idx


def nb_sf(mu, alpha, line):
    """P(value > line) for the negative binomial the page uses (variance mu + alpha mu^2)."""
    if alpha <= 1e-9:
        return float(stats.poisson.sf(math.floor(line), mu))
    n = 1 / alpha
    return float(stats.nbinom.sf(math.floor(line), n, n / (n + mu)))


def _cell(rs):
    """rs: list of (mu, var, y, p_over, over). Gap between what happened and what was expected."""
    mu = sum(r[0] for r in rs); var = sum(r[1] for r in rs); y = sum(r[2] for r in rs)
    po = sum(r[3] for r in rs); o = sum(r[4] for r in rs); n = len(rs)
    pv = sum(r[3] * (1 - r[3]) for r in rs)
    return {"n": n, "exp": round(mu / n, 3), "act": round(y / n, 3), "rel": round(y / mu - 1, 3) if mu > 0 else 0.0,
            "z": round((y - mu) / math.sqrt(var), 1) if var > 0 else 0.0,
            "said": round(po / n, 3), "happened": round(o / n, 3), "z_over": round((o - po) / math.sqrt(pv), 1) if pv > 0 else 0.0}


def _bands(recs):
    """Expected-size band per stat: bottom, middle and top third of that stat's expectations in the window."""
    cut = {}
    for st in {r["stat"] for r in recs}:
        mus = np.array([r["mu"] for r in recs if r["stat"] == st])
        cut[st] = np.quantile(mus, [1 / 3, 2 / 3]) if len(mus) >= 30 else None
    for r in recs:
        c = cut.get(r["stat"])
        r["seg"]["Expected"] = "Unknown" if c is None else ("Low" if r["mu"] <= c[0] else ("High" if r["mu"] > c[1] else "Middle"))


def _excess(c, rs, k):
    """How far a group sits from its baseline ratio k (actual / expected over the whole stat, or over everything):
    a group is only interesting if it differs from the rest, not if it repeats an overall miss."""
    mu = sum(r[0] for r in rs); var = sum(r[1] for r in rs); y = sum(r[2] for r in rs)
    c["base"] = round(k - 1, 3)
    c["xrel"] = round((y / mu) / k - 1, 3) if mu > 0 and k > 0 else 0.0
    c["xz"] = round((y - k * mu) / math.sqrt(var * max(k, 1e-6)), 1) if var > 0 else 0.0
    return c


def _flag(c):
    return c["n"] >= MIN_N and abs(c["xz"]) >= Z_FLAG and abs(c["xrel"]) >= MIN_REL


def _ratio(rs):
    mu = sum(r[0] for r in rs)
    return sum(r[2] for r in rs) / mu if mu > 0 else 1.0


def _props_report(recs, dims):
    out = {"n": len(recs), "dims": [], "findings": []}
    if not recs:
        return out
    _bands(recs)
    k_all = _ratio([r["t"] for r in recs])
    k_stat = {st: _ratio([r["t"] for r in recs if r["stat"] == st]) for st in {r["stat"] for r in recs}}
    for dim in dims:
        groups = defaultdict(list)
        for r in recs:
            if dim in r["seg"]:
                groups[r["seg"][dim]].append(r["t"])
        rows = []
        for v, rs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
            c = _excess(_cell(rs), rs, k_all); c["v"] = v; rows.append(c)
        if len(rows) > 1:
            out["dims"].append({"dim": dim, "before": dim in BEFORE, "rows": rows})
    cells = []
    for d in out["dims"]:                              # all stats together, per situation, against all stats together
        for c in d["rows"]:
            if _flag(c):
                cells.append({**c, "stat": "Every stat", "dim": d["dim"], "before": d["before"]})
    for st in k_stat:                                  # a whole stat running high or low
        rs = [r["t"] for r in recs if r["stat"] == st]
        c = _cell(rs)
        if len(rs) >= MIN_N and abs(c["z"]) >= Z_FLAG and abs(c["rel"]) >= MIN_REL:
            c.update({"stat": STAT_NAMES.get(st, st), "dim": "Stat", "v": STAT_NAMES.get(st, st), "before": True, "base": 0.0, "xrel": c["rel"], "xz": c["z"]})
            cells.append(c)
    for dim in dims:                                   # one stat in one situation, against that stat overall
        groups, nv = defaultdict(list), defaultdict(set)
        for r in recs:
            v = r["seg"].get(dim)
            if v is not None:
                groups[(r["stat"], v)].append(r["t"]); nv[r["stat"]].add(v)
        for (st, v), rs in groups.items():
            if len(nv[st]) < 2:
                continue
            c = _excess(_cell(rs), rs, k_stat[st])
            if _flag(c):
                c.update({"stat": STAT_NAMES.get(st, st), "dim": dim, "v": v, "before": dim in BEFORE})
                cells.append(c)
    cells.sort(key=lambda c: -abs(c["xz"]))
    seen, top = set(), []
    for c in cells:                                    # one line per stat/dimension pair, strongest value first
        key = (c["stat"], c["dim"])
        if key in seen:
            continue
        seen.add(key); top.append(c)
    out["findings"] = top[:10]
    return out


def _rec(stat, mu, alpha, y, seg):
    var = mu + alpha * mu * mu
    line = math.floor(mu) + 0.5
    p = nb_sf(mu, alpha, line)
    return {"stat": stat, "mu": mu, "seg": seg, "t": (mu, var, y, p, 1.0 if y > line else 0.0)}


def build(log, ctx, start, end):
    """The review for games starting in [start, end) (ISO dates)."""
    rep = {"from": start, "to": end, "sports": {}}
    for sport in ("nba", "football"):
        recs, games, dnp, listed, subs = [], [], 0, 0, defaultdict(list)
        for key, e in log["games"].items():
            if e["sport"] != sport or not (start <= (e.get("date") or e["start"][:10]) < end):
                continue
            c = ctx.get(f"nba|{e['date']}|{e['home']}" if sport == "nba" else f"football|{e['id']}")
            if not c or not c["players"]:
                continue
            hp, ap = float(c["hp"]), float(c["ap"])
            if sport == "nba":
                rest = "Both rested" if not (c["b2b_h"] or c["b2b_a"]) else ("Home on a back-to-back" if c["b2b_h"] and not c["b2b_a"] else ("Away on a back-to-back" if c["b2b_a"] and not c["b2b_h"] else "Both on a back-to-back"))
                fav = max(e["p_home"], 1 - e["p_home"])
                games.append({"p": e["p_home"], "y": 1.0 if hp > ap else 0.0, "pf": fav, "yf": 1.0 if (hp > ap) == (e["p_home"] >= .5) else 0.0, "seg": {"Rest": rest, "Favourite": "Close (under 60%)" if fav < .6 else ("Clear (60-75%)" if fav < .75 else "Big (75%+)")},
                              "tot": (e["mu_total"], e.get("sd_total", 19.0) ** 2, hp + ap)})
            else:
                games.append({"p": e["p_home"], "pd": e.get("p_draw"), "y": 1.0 if hp > ap else 0.0, "draw": 1.0 if hp == ap else 0.0,
                              "seg": {"League": lname(c.get("league"))}, "tot": (e["mu_total"], e["mu_total"], hp + ap)})
            names = set()
            for name, stat, mu, alpha in log["props"].get(key, []):
                if mu is None or mu <= 0:
                    continue
                names.add(name)
                pv = c["players"].get(name)
                if pv is None or stat not in pv["v"]:
                    continue
                y = pv["v"][stat]
                if sport == "nba":
                    seg = {"Where": "Home" if pv["home"] else "Away",
                           "Rest": "Back-to-back" if (c["b2b_h"] if pv["home"] else c["b2b_a"]) else "Rested",
                           "Final margin": "Blowout (15+)" if abs(hp - ap) >= 15 else "Not a blowout"}
                else:
                    seg = {"Where": "Home" if pv["home"] else "Away", "League": lname(c.get("league")), "Position": pv["pos"],
                           "Started": "Started" if pv["starter"] else "Came off the bench"}
                    subs[(stat, pv["starter"])].append((mu, y))
                recs.append(_rec(stat, float(mu), float(alpha), y, seg))
            listed += len(names); dnp += sum(1 for n in names if n not in c["players"])
        if not games:
            continue
        dims = ["Where", "Rest", "Expected", "Final margin"] if sport == "nba" else ["Where", "League", "Position", "Expected", "Started"]
        s = {"games_n": len(games), "props": _props_report(recs, dims), "dnp": {"listed": listed, "did_not_play": dnp}}
        # game winner: said vs happened, by situation
        gd = []
        for dim in sorted({d for g in games for d in g["seg"]}):
            groups = defaultdict(list)
            for g in games:
                groups[g["seg"][dim]].append(g)
            rows = []
            for v, gs in sorted(groups.items(), key=lambda kv: -len(kv[1])):
                if len(gs) < 5:
                    continue
                fv = dim == "Favourite"                # said/happened for the favourite winning; otherwise for the home side
                row = {"v": v, "n": len(gs), "who": "favourite" if fv else "home",
                       "said": round(float(np.mean([g["pf" if fv else "p"] for g in gs])), 3), "happened": round(float(np.mean([g["yf" if fv else "y"] for g in gs])), 3)}
                if sport == "football" and all(g.get("pd") is not None for g in gs):
                    row["said_draw"] = round(float(np.mean([g["pd"] for g in gs])), 3); row["happened_draw"] = round(float(np.mean([g["draw"] for g in gs])), 3)
                rows.append(row)
            if rows:
                gd.append({"dim": dim, "rows": rows})
        s["games"] = gd
        mu = sum(g["tot"][0] for g in games); var = sum(g["tot"][1] for g in games); act = sum(g["tot"][2] for g in games)
        s["totals"] = {"n": len(games), "exp": round(mu / len(games), 2), "act": round(act / len(games), 2), "z": round((act - mu) / math.sqrt(var), 1) if var > 0 else 0.0}
        if sport == "football":                        # what a substitute appearance was worth, for the line-up check's 30% rule
            out = {}
            for st in ("shots", "sot", "fouls", "fouled"):
                a, b = subs.get((st, True), []), subs.get((st, False), [])
                if len(a) >= 50 and len(b) >= 30 and sum(m for m, _ in a) > 0 and sum(m for m, _ in b) > 0:
                    ra, rb = sum(y for _, y in a) / sum(m for m, _ in a), sum(y for _, y in b) / sum(m for m, _ in b)
                    out[st] = {"starters": round(ra, 3), "subs": round(rb, 3), "sub_worth": round(rb / ra, 3) if ra > 0 else None, "n_starts": len(a), "n_subs": len(b)}
            s["subs"] = out
        rep["sports"][sport] = s
    return rep


def months_to_snapshot(log, today):
    """Finished calendar months with logged games and no saved review yet."""
    have = set((log.get("reviews") or {}).keys())
    months = sorted({(e.get("date") or e["start"][:10])[:7] for e in log["games"].values()})
    cur = today.strftime("%Y-%m")
    return [m for m in months if m < cur and m not in have]


def month_bounds(m):
    y, mo = int(m[:4]), int(m[5:7])
    nxt = f"{y + 1}-01-01" if mo == 12 else f"{y}-{mo + 1:02d}-01"
    return f"{m}-01", nxt


def run(log, conn, today=None):
    """Returns (rolling 30-day review, history of monthly reviews) and adds any newly finished month to log["reviews"]."""
    today = today or dt.date.today()
    ctx = context(conn)
    end = (today + dt.timedelta(days=1)).isoformat()
    rolling = build(log, ctx, (today - dt.timedelta(days=30)).isoformat(), end)
    rolling["days"] = 30
    log.setdefault("reviews", {})
    for m in months_to_snapshot(log, today):
        a, b = month_bounds(m)
        log["reviews"][m] = build(log, ctx, a, b)
    return rolling, log["reviews"]
