"""Write data/postgame.json: a match report for every finished game the page predicted in the last DAYS days.

For each game: the final team stats (ESPN box score), what the model expected before the start, and plain-language
reasons why each team and the most surprising players did better or worse than expected. Reasons are built only from
numbers in the box score and the player's own recent games (minutes, shots, targets, foul trouble, shooting, game
script); nothing is guessed.

Usage: python -m betsuggester.postgame
"""
import datetime as dt
import json
import math
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd

from . import espn, football_story
from . import football_xg as fx
from .db import connect

OUT = Path("data/postgame.json")
DAYS = 14
GOALS_PER_SOT = 0.33          # goals per shot on target over all matches with shot data (soccer_model fit, Dec 2026)
PATH = {"nba": "basketball/nba", "nfl": "football/nfl", "cfb": "football/college-football"}
SD_MARGIN = {"nba": 13.5, "nfl": 13.5, "cfb": 16.5}        # used only for log entries saved before mu_margin was logged
# spread of a player's stat around its expectation, as sd = sqrt(phi * expected); used to rank surprises
PHI = {"pts": 2.5, "reb": 1.6, "ast": 1.6, "fg3": 1.3, "shots": 1.3, "sot": 1.1, "goals": 1.0, "assists": 1.0,
       "pass_yds": 18, "rush_yds": 14, "rec_yds": 14, "rec": 1.4, "pass_td": 1.0, "td": 1.0, "rush_att": 2.0}
MAIN = {"nba": ("pts", "reb", "ast", "fg3"), "football": ("goals", "shots", "sot", "assists"),
        "nfl": ("pass_yds", "rush_yds", "rec_yds", "rec", "td"), "cfb": ("pass_yds", "rush_yds", "rec_yds", "rec", "td")}
LABEL = {"pts": "Points", "reb": "Rebounds", "ast": "Assists", "fg3": "Threes", "shots": "Shots", "sot": "Shots on target",
         "goals": "Goals", "assists": "Assists", "pass_yds": "Passing yards", "rush_yds": "Rushing yards",
         "rec_yds": "Receiving yards", "rec": "Catches", "td": "Touchdowns"}


def _minute(clock: str) -> int:
    try:
        return int(str(clock).split("'")[0])
    except ValueError:
        return 90


def norm(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(s)) if not unicodedata.combining(c)).lower().replace(".", "").strip()


def num(v):
    try:
        return float(str(v).replace("%", "").replace("+", ""))
    except ValueError:
        return None


def pct(made_att: str):
    try:
        m, a = (int(x) for x in str(made_att).replace("/", "-").split("-")[:2])
        return m, a
    except ValueError:
        return None, None


def summary(path: str, event: str) -> dict | None:
    """ESPN box score, re-downloaded if the saved copy was taken before the final whistle."""
    try:
        return espn.final_summary(path, event)
    except Exception as e:                      # one missing box score must not stop the other reports
        print(f"  no box score for {path} {event}: {e}")
        return None


def team_stats(d: dict, home_abbr_or_id: dict) -> dict:
    """{'home': {name: displayValue}, 'away': {...}} from the box score."""
    out = {}
    comp = d.get("header", {}).get("competitions", [{}])[0]
    side_of = {str(c["team"]["id"]): c.get("homeAway") for c in comp.get("competitors", [])}
    for t in d.get("boxscore", {}).get("teams", []):
        sd = t.get("homeAway") or side_of.get(str(t["team"]["id"]))
        if sd:
            st = {}
            for s in t.get("statistics", []):
                st.setdefault(s["name"], s.get("displayValue"))
            out[sd] = st
    return out


def solve_xg(p_home, p_draw, total):
    """Split the expected total goals between the teams so a Poisson model gives the logged home-minus-away chance."""
    target = p_home - (1 - p_home - p_draw)
    pois = lambda lam: [math.exp(-lam) * lam ** k / math.factorial(k) for k in range(11)]
    lo, hi = 0.02, 0.98
    for _ in range(40):
        s = (lo + hi) / 2
        a, b = pois(total * s), pois(total * (1 - s))
        diff = sum(a[i] * b[j] for i in range(11) for j in range(11) if i > j) - sum(a[i] * b[j] for i in range(11) for j in range(11) if i < j)
        lo, hi = (s, hi) if diff < target else (lo, s)
    return total * s, total * (1 - s)


def expected(sport: str, lg: dict) -> dict:
    e = {"p_home": lg.get("p_home")}
    if lg.get("p_draw") is not None:
        e["p_draw"] = lg["p_draw"]
    if lg.get("p_home") is not None:
        e["p_away"] = round(1 - lg["p_home"] - lg.get("p_draw", 0), 4)
    if sport == "football" and lg.get("mu_total"):
        h, a = (lg["xg_home"], lg["xg_away"]) if lg.get("xg_home") is not None else solve_xg(lg["p_home"], lg["p_draw"], lg["mu_total"])
        e["home"], e["away"] = round(h, 2), round(a, 2)
    elif sport in SD_MARGIN and lg.get("mu_total"):
        mm = lg.get("mu_margin")
        if mm is None and lg.get("p_home") is not None:
            p = min(max(lg["p_home"], 0.01), 0.99)
            mm = SD_MARGIN[sport] * _ppf(p)
        if mm is not None:
            e["home"], e["away"] = round((lg["mu_total"] + mm) / 2, 1), round((lg["mu_total"] - mm) / 2, 1)
    return e


def _ppf(p):                                  # inverse normal by bisection (no scipy needed here)
    lo, hi = -6.0, 6.0
    for _ in range(60):
        m = (lo + hi) / 2
        lo, hi = (m, hi) if 0.5 * math.erfc(-m / math.sqrt(2)) < p else (lo, m)
    return (lo + hi) / 2


def fmt(x, nd=1):
    x = round(float(x), nd)
    return str(int(x)) if x == int(x) else str(x)


def headline(sport, x, e, names):
    hs, as_ = x["hs"], x["as"]
    if x.get("void"):
        return "Not completed (retirement or walkover), so bets on it are void."
    res = "home" if hs > as_ else "away" if as_ > hs else "draw"
    if e.get("p_home") is None:
        return ""
    pr = {"home": e["p_home"], "away": e.get("p_away", 1 - e["p_home"]), "draw": e.get("p_draw", 0)}
    fav = max(("home", "away"), key=lambda s: pr[s])
    if res == "draw":
        return f"A draw, which the model gave {round(pr['draw'] * 100)}%. {names[fav]} were favourites at {round(pr[fav] * 100)}%."
    if res == fav:
        return f"{names[res]} won as the model expected ({round(pr[res] * 100)}% before the start)."
    return f"Upset: {names[res]} won with only a {round(pr[res] * 100)}% chance before the start; {names[fav]} were {round(pr[fav] * 100)}%."


# ------------------------------------------------------------------ football
FB_ROWS = [("possessionPct", "Possession %", 0), ("totalShots", "Shots", 1), ("shotsOnTarget", "Shots on target", 1),
           ("_xgs", "Goals expected from shots on target", 1), ("wonCorners", "Corners", 1), ("saves", "Goalkeeper saves", 0),
           ("totalPasses", "Passes", 0), ("passPct", "Pass completion %", 0), ("foulsCommitted", "Fouls", -1),
           ("yellowCards", "Yellow cards", -1), ("redCards", "Red cards", -1), ("offsides", "Offsides", -1)]


def football_report(x, lg, conn):
    d = summary(f"soccer/{x['league']}", x["key"])
    if not d:
        return None
    ts = team_stats(d, {})
    if not ts.get("home") or not ts.get("away"):
        return None
    names = {"home": x["home"], "away": x["away"]}
    goals = {"home": x["hs"], "away": x["as"]}
    for sd in ("home", "away"):
        sot = num(ts[sd].get("shotsOnTarget")) or 0
        ts[sd]["_xgs"] = f"{sot * GOALS_PER_SOT:.2f}"
        for k in ("passPct",):
            v = num(ts[sd].get(k))
            if v is not None and v <= 1:
                ts[sd][k] = str(round(v * 100))
        v = num(ts[sd].get("possessionPct"))
        if v is not None:
            ts[sd]["possessionPct"] = str(round(v))
    rows = [[lab, ts["home"].get(k, ""), ts["away"].get(k, ""), better] for k, lab, better in FB_ROWS
            if ts["home"].get(k) not in (None, "") and ts["away"].get(k) not in (None, "")]
    # events: goals, own goals, penalties, red cards
    evs, og, pens, reds = [], {"home": 0, "away": 0}, {"home": 0, "away": 0}, {"home": 0, "away": 0}
    tid = {}
    for c in d.get("header", {}).get("competitions", [{}])[0].get("competitors", []):
        tid[c["team"].get("displayName")] = c.get("homeAway")
    for ev in d.get("keyEvents", []):
        t = ev.get("type", {}).get("type", "")
        if not ("goal" in t or "red" in t or "penalty" in t):
            continue
        sd = tid.get((ev.get("team") or {}).get("displayName"))
        who = [p["athlete"]["displayName"] for p in ev.get("participants", []) if p.get("athlete")]
        kind = "Own goal" if t == "own-goal" else "Penalty" if "penalty" in t and "goal" in t else "Missed penalty" if "penalty" in t \
            else "Red card" if "red" in t else "Goal"
        evs.append([ev.get("clock", {}).get("displayValue", ""), sd, kind, who[0] if who else "", who[1] if len(who) > 1 and kind == "Goal" else ""])
        if sd:
            if kind == "Own goal":
                og[sd] += 1                       # credited to the team that benefited
            elif kind == "Penalty":
                pens[sd] += 1
            elif kind == "Red card":
                reds[sd] += 1
    e = expected("football", lg) if lg else {}
    on_min, off_min = {}, {}
    for ev in d.get("keyEvents", []):
        if ev.get("type", {}).get("type") == "substitution":
            who = [p["athlete"]["displayName"] for p in ev.get("participants", []) if p.get("athlete")]
            if len(who) == 2:
                on_min[norm(who[0])] = off_min[norm(who[1])] = ev.get("clock", {}).get("displayValue", "")
    sub_on_fx = {fx.norm(w): c for w, c in ((ev["participants"][0]["athlete"]["displayName"], ev.get("clock", {}).get("displayValue", ""))
                 for ev in d.get("keyEvents", []) if ev.get("type", {}).get("type") == "substitution" and len(ev.get("participants", [])) == 2)}
    try:
        an = football_story.analyse(d, x, e, [(ev[0], ev[1], ev[3]) for ev in evs if ev[2] == "Red card" and ev[1]], sub_on_fx)
    except Exception as ex:                       # the shot analysis is extra: the basic report must still be written
        print(f"  shot analysis failed for {x['key']}: {ex!r}")
        an = None
    if an:
        rows = [r for r in rows if r[0] != "Goals expected from shots on target"]
        rows.insert(3, ["Expected goals (xG)", f"{an['xg']['home']:.2f}", f"{an['xg']['away']:.2f}", 1])
    team = {}
    for sd, op in (("home", "away"), ("away", "home")):
        r = []
        xs, sot, sh = float(ts[sd]["_xgs"]), num(ts[sd].get("shotsOnTarget")) or 0, num(ts[sd].get("totalShots")) or 0
        osh = num(ts[op].get("totalShots")) or 0
        won = goals[sd] > goals[op]
        if an:
            r += an["team"][sd]
        elif e.get(sd) is not None:
            r.append(f"Model expected {fmt(e[sd], 2)} goals; they scored {goals[sd]} and conceded {goals[op]} (model expected {fmt(e[op], 2)}).")
        if not an:
            r.append(f"Took {int(sh)} shots to {int(osh)}, {int(sot)} on target. That many shots on target usually brings about {xs:.1f} goals.")
        if an:
            pass
        elif sh >= 2 * max(osh, 1) and sh - osh >= 6 and not won:
            r.append(f"Dominated the chances ({int(sh)} shots to {int(osh)}) but did not win. Football is low-scoring: in 1,917 matches in our data where one side out-shot the other this heavily, that side failed to win 41% of the time.")
        elif osh >= 2 * max(sh, 1) and osh - sh >= 6 and won:
            r.append(f"Won despite being out-shot {int(osh)} to {int(sh)}: they made the most of few chances.")
        finishing = goals[sd] - og[sd] - xs
        if an:
            pass
        elif finishing >= 1:
            r.append(f"Clinical finishing: {goals[sd] - og[sd]} goals from chances usually worth about {xs:.1f}.")
        elif finishing <= -1:
            r.append(f"Wasteful or met a good goalkeeper: {goals[sd] - og[sd]} goal{'s' if goals[sd] - og[sd] != 1 else ''} from chances usually worth about {xs:.1f} ({ts[op].get('saves', '?')} saves by the other keeper).")
        if og[sd]:
            r.append(f"Helped by {og[sd]} own goal{'s' if og[sd] > 1 else ''} by the opponents: not a chance they created.")
        if pens[sd]:
            r.append(f"Scored {pens[sd]} penalt{'ies' if pens[sd] > 1 else 'y'}.")
        if reds[sd]:
            mins = [ev[0] for ev in evs if ev[1] == sd and ev[2] == "Red card"]
            r.append(f"Had a player sent off ({', '.join(mins)}) and played with 10.")
        if reds[op]:
            r.append("Played against 10 men after an opponent's red card.")
        pos = num(ts[sd].get("possessionPct"))
        if pos is not None and pos >= 60:
            r.append(f"Had the ball {round(pos)}% of the time.")
        if an and e.get(sd) is not None:        # verdict on the chances created and allowed, not the scoreline alone
            att, dfn = an["xg"][sd] - e[sd], e[op] - an["xg"][op]
            v = "over" if goals[sd] - e[sd] >= 1 or (att + dfn >= 0.8 and goals[sd] >= goals[op]) else \
                "under" if goals[sd] - e[sd] <= -1 or (att + dfn <= -0.8 and goals[sd] <= goals[op]) else "par"
        elif e.get(sd) is not None:
            v = "over" if goals[sd] - e[sd] >= 1 else "under" if goals[sd] - e[sd] <= -1 else "par"
        else:
            v = "par"
        team[sd] = {"verdict": v, "reasons": r}
    # players
    ps = pd.read_sql_query("SELECT player, is_home, starter, sub_in, sub_out, shots, sot, goals, assists, fouls, yellow FROM soccer_player_games WHERE match_id=?",
                           conn, params=(str(x["key"]),))
    redp = {norm(ev[3]) for ev in evs if ev[2] == "Red card"}
    box = {norm(r.player): r for r in ps.itertuples(index=False)}

    def reasons(p, b, stat):
        out = []
        if b is None:
            return ["Did not play (not in the line-up or on the bench all game)."]
        if not b.starter:
            out.append(f"Started on the bench and came on at {on_min[norm(p)]}." if norm(p) in on_min else "Started on the bench.")
        elif norm(p) in off_min and _minute(off_min[norm(p)]) < 70:
            out.append(f"Was taken off at {off_min[norm(p)]}.")
        if norm(p) in redp:
            out.append("Was sent off.")
        exp_sh = p_exp.get((p, "shots"))
        if exp_sh is not None:
            if b.shots >= exp_sh + 2:
                out.append(f"Got more shots than usual: {int(b.shots)} (expected about {fmt(exp_sh)}).")
            elif b.shots <= exp_sh - 1.2:
                out.append(f"Got few chances: {int(b.shots)} shot{'s' if b.shots != 1 else ''} (expected about {fmt(exp_sh)}).")
        px = (an or {}).get("pxg", {}).get(p) or next((v for k, v in (an or {}).get("pxg", {}).items() if norm(k) == norm(p)), None)
        if px and px[0] >= 0.05:
            line = f"His shots were worth {px[0]:.2f} xG"
            line += f" and he scored {int(b.goals)}" if b.goals else " and he did not score"
            if px[2]:
                line += f"; missed {px[2]} big chance{'s' if px[2] > 1 else ''}"
            out.append(line + ".")
        if px and px[1] >= 0.15:
            out.append(f"Created chances worth {px[1]:.2f} xG for team-mates.")
        if b.goals and b.sot and b.goals >= b.sot * 0.6 and b.goals >= 1 and not (px and px[0] >= 0.05):
            out.append(f"Scored {int(b.goals)} from {int(b.sot)} shot{'s' if b.sot != 1 else ''} on target: sharp finishing.")
        elif b.sot >= 2 and not b.goals:
            out.append(f"Put {int(b.sot)} on target without scoring.")
        if b.goals and not any("Scored" in o or "he scored" in o for o in out):
            out.append(f"Scored {int(b.goals)}.")
        if b.assists:
            out.append(f"Set up {int(b.assists)} goal{'s' if b.assists > 1 else ''}.")
        return out or ["Played his usual role: nothing unusual in minutes or shots."]

    p_exp = {(r[0], r[1]): r[2] for r in (lg_props or [])}
    tside = last_team_side(conn, "football", x)
    players, dnp = rank_players("football", p_exp, lambda p, s: (getattr(box[norm(p)], s) if norm(p) in box else 0),
                                lambda p: reasons(p, box.get(norm(p)), None),
                                lambda p: ("home" if box[norm(p)].is_home else "away") if norm(p) in box else tside.get(norm(p)),
                                played=lambda p: norm(p) in box)
    return {"sport": "football", "date": x["date"], "home": x["home"], "away": x["away"], "home_id": str(x["home_id"]), "away_id": str(x["away_id"]),
            "league_name": x.get("league_name"), "hs": x["hs"], "as": x["as"],
            "extra": x.get("extra"), "pre": e, "headline": headline("football", x, e, names), "stats": rows, "events": evs, "team": team, "players": players, "dnp": dnp,
            **({"xa": {k: v for k, v in an.items() if k not in ("team", "pxg")}} if an else {})}


lg_props = None      # set per game in build(): the logged prop expectations


def last_team_side(conn, sport, x):
    """player -> 'home'/'away' from the team he last played for before this game (for players missing from the box)."""
    if sport == "nba":
        q, prm, a, b = ("SELECT player, team FROM player_games p JOIN games g USING (game_id) WHERE g.date <= ? ORDER BY g.date",
                        (x["date"],), x["home"], x["away"])
    elif sport == "football":
        q, prm, a, b = ("SELECT player, team_id FROM soccer_player_games WHERE date <= ? AND team_id IN (?, ?) ORDER BY date",
                        (x["date"], str(x["home_id"]), str(x["away_id"])), str(x["home_id"]), str(x["away_id"]))
    else:
        g = conn.execute("SELECT home_id, away_id FROM us_games WHERE league=? AND date=? AND home_abbr=?", (sport, x["date"], x["home"])).fetchone()
        if not g:
            return {}
        q, prm, a, b = ("SELECT player, team_id FROM us_player_games WHERE league=? AND date <= ? AND team_id IN (?, ?) ORDER BY date",
                        (sport, x["date"], str(g[0]), str(g[1])), str(g[0]), str(g[1]))
    out = {}
    for p, t in conn.execute(q, prm):
        out[norm(p)] = "home" if str(t) == a else "away" if str(t) == b else out.get(norm(p))
    return out


def rank_players(sport, p_exp, actual, reasons, side, top=3, played=lambda p: True):
    """The players whose numbers were furthest from the model's expectation, both ways, with reasons. Players who did
    not play are listed apart (bookmakers usually void their bets): missing a game is not underperforming."""
    scored, dnp = [], []
    for p in sorted({k[0] for k in p_exp}):
        if not played(p):
            dnp.append([p, side(p)])
            continue
        best = None
        for s in MAIN[sport]:
            if (p, s) not in p_exp:
                continue
            mu, a = p_exp[(p, s)], actual(p, s)
            if a is None:
                continue
            z = (a - mu) / math.sqrt(PHI.get(s, 1.5) * max(mu, 0.3))
            if best is None or abs(z) > abs(best[0]):
                best = (z, s, mu, a)
        if best and abs(best[0]) >= 1.0:
            scored.append((best, p))
    out = []
    for direction in (1, -1):
        sel = sorted((t for t in scored if t[0][0] * direction > 0), key=lambda t: -abs(t[0][0]))[:top]
        for (z, s, mu, a), p in sel:
            lines = [[LABEL[s2], fmt(actual(p, s2), 0), fmt(p_exp[(p, s2)], 1)] for s2 in MAIN[sport] if (p, s2) in p_exp and actual(p, s2) is not None]
            out.append({"name": p, "side": side(p), "verdict": "over" if direction > 0 else "under", "key": LABEL[s], "lines": lines, "reasons": reasons(p)})
    return out, dnp


# ------------------------------------------------------------------ NBA
NBA_ROWS = [("fieldGoalsMade-fieldGoalsAttempted", "Field goals", 0), ("fieldGoalPct", "Field goal %", 1),
            ("threePointFieldGoalsMade-threePointFieldGoalsAttempted", "Threes", 0), ("threePointFieldGoalPct", "Three point %", 1),
            ("freeThrowsMade-freeThrowsAttempted", "Free throws", 0), ("totalRebounds", "Rebounds", 1), ("offensiveRebounds", "Offensive rebounds", 1),
            ("assists", "Assists", 1), ("totalTurnovers", "Turnovers", -1), ("steals", "Steals", 1), ("blocks", "Blocks", 1),
            ("pointsInPaint", "Points in the paint", 1), ("fastBreakPoints", "Fast break points", 1), ("fouls", "Fouls", -1)]


def nba_report(x, lg, conn):
    if not lg or not lg.get("id"):
        return None
    d = summary(PATH["nba"], lg["id"])
    if not d:
        return None
    ts = team_stats(d, {})
    if not ts.get("home") or not ts.get("away"):
        return None
    rows = [[lab, ts["home"].get(k, ""), ts["away"].get(k, ""), b] for k, lab, b in NBA_ROWS if ts["home"].get(k) not in (None, "")]
    names = {"home": x["home"], "away": x["away"]}
    pts = {"home": x["hs"], "away": x["as"]}
    e = expected("nba", lg)
    team = {}
    for sd, op in (("home", "away"), ("away", "home")):
        st, so = ts[sd], ts[op]
        r = []
        if e.get(sd) is not None:
            r.append(f"Model expected about {fmt(e[sd], 0)} points; they scored {pts[sd]} and allowed {pts[op]} (expected {fmt(e[op], 0)}).")
        fm, fa = pct(st.get("fieldGoalsMade-fieldGoalsAttempted")); tm, ta = pct(st.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted"))
        if fa:
            fgp = fm / fa * 100
            r.append(f"Shot {fm}-{fa} ({round(fgp)}%) from the field; a typical NBA night is about 47%." if abs(fgp - 47) >= 4 else f"Normal shooting night: {fm}-{fa} ({round(fgp)}%).")
        if ta:
            tp = tm / ta * 100
            if abs(tp - 36) >= 6:
                r.append(f"{'Hot' if tp > 36 else 'Cold'} from three: {tm}-{ta} ({round(tp)}%; league average about 36%). That alone is worth about {fmt(abs(tm - ta * 0.36) * 3, 0)} points {'more' if tp > 36 else 'fewer'} than usual.")
        to, too = num(st.get("totalTurnovers")), num(so.get("totalTurnovers"))
        if to is not None and too is not None and abs(to - too) >= 5:
            r.append(f"{'Lost the ball more' if to > too else 'Took better care of the ball'}: {int(to)} turnovers to {int(too)}; {so.get('turnoverPoints', '?')} points came off their turnovers.")
        rb, rbo = num(st.get("totalRebounds")), num(so.get("totalRebounds"))
        if rb is not None and rbo is not None and abs(rb - rbo) >= 8:
            r.append(f"{'Won' if rb > rbo else 'Lost'} the rebounding battle {int(rb)}-{int(rbo)}.")
        fm2, fta = pct(st.get("freeThrowsMade-freeThrowsAttempted")); _, ftao = pct(so.get("freeThrowsMade-freeThrowsAttempted"))
        if fta is not None and ftao is not None and abs(fta - ftao) >= 10:
            r.append(f"Free throws: {fm2}-{fta} against {ftao} attempts for the opponents.")
        v = "par"
        if e.get(sd) is not None:
            v = "over" if pts[sd] - e[sd] >= 8 else "under" if pts[sd] - e[sd] <= -8 else "par"
        team[sd] = {"verdict": v, "reasons": r}
    # players: ESPN box (minutes, shooting, fouls) + usual minutes from the database
    box = {}
    for t in d.get("boxscore", {}).get("players", []):
        comps = {c["team"]["abbreviation"]: c.get("homeAway") for c in d["header"]["competitions"][0]["competitors"]}
        sd = comps.get(t["team"].get("abbreviation"))
        for st in t.get("statistics", []):
            keys = st.get("keys", [])
            for a in st.get("athletes", []):
                row = dict(zip(keys, a.get("stats", [])))
                row["_dnp"] = a.get("didNotPlay") or not a.get("stats"); row["_reason"] = a.get("reason"); row["_side"] = sd
                box[norm(a["athlete"]["displayName"])] = row
    usual = pd.read_sql_query("""SELECT player, AVG(minutes) m FROM (SELECT player, minutes, ROW_NUMBER() OVER (PARTITION BY player ORDER BY g.date DESC) rn
        FROM player_games p JOIN games g USING (game_id) WHERE g.date < ? AND minutes > 0) WHERE rn <= 10 GROUP BY player""", conn, params=(x["date"],))
    um = {norm(r.player): r.m for r in usual.itertuples(index=False)}
    margin = abs(pts["home"] - pts["away"])
    p_exp = {(r[0], r[1]): r[2] for r in (lg_props or [])}

    def val(p, s):
        b = box.get(norm(p))
        if b is None or b["_dnp"]:
            return 0
        k = {"pts": "points", "reb": "rebounds", "ast": "assists"}.get(s)
        if k:
            return num(b.get(k)) or 0
        if s == "fg3":
            return pct(b.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted"))[0] or 0
        return None

    def reasons(p):
        b = box.get(norm(p)); out = []
        if b is None or b["_dnp"]:
            return [f"Did not play{(' (' + b['_reason'].lower() + ')') if b and b.get('_reason') else ''}."]
        mn, u = num(b.get("minutes")) or 0, um.get(norm(p))
        fl = num(b.get("fouls")) or 0
        if u and mn <= u - 6:
            why = f" (in foul trouble: {int(fl)} fouls)" if fl >= 5 else " (a blowout, so starters sat late)" if margin >= 20 else ""
            out.append(f"Played {int(mn)} minutes, usually {round(u)}{why}.")
        elif u and mn >= u + 5:
            out.append(f"Played {int(mn)} minutes, more than his usual {round(u)}.")
        fm, fa = pct(b.get("fieldGoalsMade-fieldGoalsAttempted"))
        if fa and fa >= 6:
            fgp = fm / fa * 100
            if fgp >= 58:
                out.append(f"Shot very well: {fm}-{fa} ({round(fgp)}%).")
            elif fgp <= 36:
                out.append(f"Shot poorly: {fm}-{fa} ({round(fgp)}%).")
        tm, ta = pct(b.get("threePointFieldGoalsMade-threePointFieldGoalsAttempted"))
        if ta and ta >= 4 and (tm / ta >= 0.55 or tm / ta <= 0.2):
            out.append(f"{tm}-{ta} from three.")
        ftm, fta = pct(b.get("freeThrowsMade-freeThrowsAttempted"))
        if fta and fta >= 8:
            out.append(f"Got to the free throw line {fta} times ({ftm} made).")
        if fl >= 5 and not any("foul" in o for o in out):
            out.append(f"Picked up {int(fl)} fouls.")
        return out or ["Nothing unusual in minutes or shooting: an ordinary spread of a good or bad night."]

    tside = last_team_side(conn, "nba", x)
    players, dnp = rank_players("nba", p_exp, val, reasons, lambda p: (box.get(norm(p)) or {}).get("_side") or tside.get(norm(p)),
                                played=lambda p: norm(p) in box and not box[norm(p)]["_dnp"])
    return {"sport": "nba", "date": x["date"], "home": x["home"], "away": x["away"], "hs": x["hs"], "as": x["as"], "pre": e,
            "headline": headline("nba", x, e, names), "stats": rows, "events": [], "team": team, "players": players, "dnp": dnp}


# ------------------------------------------------------------------ NFL / college
US_ROWS = [("totalYards", "Total yards", 1), ("yardsPerPlay", "Yards per play", 1), ("netPassingYards", "Passing yards", 1),
           ("rushingYards", "Rushing yards", 1), ("firstDowns", "First downs", 1), ("thirdDownEff", "Third downs", 0),
           ("redZoneAttempts", "Red zone (TDs-trips)", 0), ("turnovers", "Turnovers", -1), ("sacksYardsLost", "Sacked", 0),
           ("totalPenaltiesYards", "Penalties", 0), ("possessionTime", "Possession", 0)]


def us_report(sport, x, lg, conn):
    if not lg or not lg.get("id"):
        return None
    d = summary(PATH[sport], lg["id"])
    if not d:
        return None
    ts = team_stats(d, {})
    if not ts.get("home") or not ts.get("away"):
        return None
    rows = [[lab, ts["home"].get(k, ""), ts["away"].get(k, ""), b] for k, lab, b in US_ROWS if ts["home"].get(k) not in (None, "")]
    names = {"home": x["home"], "away": x["away"]}
    pts = {"home": x["hs"], "away": x["as"]}
    e = expected(sport, lg)
    team = {}
    for sd, op in (("home", "away"), ("away", "home")):
        st, so = ts[sd], ts[op]; r = []
        if e.get(sd) is not None:
            r.append(f"Model expected about {fmt(e[sd], 0)} points; they scored {pts[sd]} and allowed {pts[op]} (expected {fmt(e[op], 0)}).")
        yp, ypo = num(st.get("yardsPerPlay")), num(so.get("yardsPerPlay"))
        if yp is not None and ypo is not None:
            r.append(f"Gained {st.get('totalYards')} yards at {yp} a play, against {so.get('totalYards')} at {ypo} for the opponents.")
        to, too = num(st.get("turnovers")), num(so.get("turnovers"))
        if to is not None and too is not None and to != too:
            r.append(f"Turnovers {int(to)} to {int(too)}: {'gave the ball away more, which usually costs about 4 points each' if to > too else 'won the turnover battle, usually worth about 4 points each'}.")
        rz = st.get("redZoneAttempts")
        m, a = pct(rz)
        if a and a >= 2 and m / a <= 0.34:
            r.append(f"Struggled near the goal line: {m} touchdowns from {a} red-zone trips.")
        elif a and a >= 3 and m == a:
            r.append(f"Scored a touchdown on all {a} red-zone trips.")
        tm, ta = pct(st.get("thirdDownEff"))
        if ta and ta >= 8 and (tm / ta >= 0.55 or tm / ta <= 0.25):
            r.append(f"Third downs: {tm} of {ta} converted.")
        sk = pct(st.get("sacksYardsLost"))[0]
        if sk and sk >= 4:
            r.append(f"Quarterback sacked {sk} times.")
        v = "par"
        if e.get(sd) is not None:
            v = "over" if pts[sd] - e[sd] >= 7 else "under" if pts[sd] - e[sd] <= -7 else "par"
        team[sd] = {"verdict": v, "reasons": r}
    from .us_model import derive
    ps = derive(pd.read_sql_query("SELECT * FROM us_player_games WHERE league=? AND date <= ?", conn, params=(sport, x["date"])))
    g = pd.read_sql_query("SELECT game_id FROM us_games WHERE league=? AND date=? AND home_abbr=?", conn, params=(sport, x["date"], x["home"]))
    gid = g.game_id.iloc[0] if len(g) else None
    now = ps[ps.game_id == gid] if gid is not None else ps.iloc[0:0]
    box = {norm(r.player): r for r in now.itertuples(index=False)}
    hist = ps[(ps.game_id != gid) & (ps.date < x["date"])]
    recent = hist.sort_values("date").groupby("player").tail(5).groupby("player")[["targets", "rush_att", "pass_att"]].mean()
    us_ = {norm(k): v for k, v in recent.iterrows()}
    home_team = x["home"]
    p_exp = {(r[0], r[1]): r[2] for r in (lg_props or [])}

    def val(p, s):
        b = box.get(norm(p))
        return getattr(b, s, None) if b is not None else 0

    def reasons(p):
        b = box.get(norm(p)); out = []
        if b is None:
            return ["Did not record a stat (did not play or was not used)."]
        u = us_.get(norm(p))
        side = "home" if b.is_home else "away"; lead = pts[side] - pts["away" if side == "home" else "home"]
        if u is not None:
            if u.targets >= 2 and abs(b.targets - u.targets) >= 3:
                out.append(f"{'More' if b.targets > u.targets else 'Fewer'} targets than usual: {int(b.targets)} (about {fmt(u.targets)} in recent games).")
            if u.rush_att >= 4 and abs(b.rush_att - u.rush_att) >= 5:
                out.append(f"{'More' if b.rush_att > u.rush_att else 'Fewer'} carries than usual: {int(b.rush_att)} (about {fmt(u.rush_att)}).")
            if u.pass_att >= 10 and abs(b.pass_att - u.pass_att) >= 8:
                out.append(f"Threw {int(b.pass_att)} passes (about {fmt(u.pass_att)} usually).")
        if b.rec >= 3 and b.rec_yds / b.rec >= 16:
            out.append(f"Big plays: {fmt(b.rec_yds / b.rec)} yards a catch.")
        if b.rush_att >= 6:
            ypc = b.rush_yds / b.rush_att
            if ypc >= 6 or ypc <= 2.8:
                out.append(f"{fmt(ypc)} yards a carry.")
        if b.pass_att >= 15:
            ypa = b.pass_yds / b.pass_att
            if ypa >= 9 or ypa <= 5.5:
                out.append(f"{fmt(ypa)} yards per pass attempt.")
            if b.pass_int >= 2:
                out.append(f"Threw {int(b.pass_int)} interceptions.")
        if abs(lead) >= 17:
            out.append("The team led big, so ran the ball and protected the lead late." if lead > 0 else "The team fell well behind, so threw more than usual late on.")
        return out or ["Normal workload: an ordinary good or bad day."]

    tside = last_team_side(conn, sport, x)
    players, dnp = rank_players(sport, p_exp, val, reasons, lambda p: ("home" if box[norm(p)].is_home else "away") if norm(p) in box else tside.get(norm(p)),
                                played=lambda p: norm(p) in box)
    return {"sport": sport, "date": x["date"], "home": x["home"], "away": x["away"], "hs": x["hs"], "as": x["as"], "pre": e,
            "headline": headline(sport, x, e, names), "stats": rows, "events": [], "team": team, "players": players, "dnp": dnp}


# ------------------------------------------------------------------ tennis
def tennis_report(x, lg, conn):
    m = pd.read_sql_query("SELECT * FROM tennis_matches WHERE match_id=?", conn, params=(str(x.get("id")),))
    if m.empty:
        return None
    r = m.iloc[0]
    names = {"home": x["home"], "away": x["away"]}
    e = expected("tennis", lg) if lg else {}
    flip = r.p1 != x["home"]
    sets = [s for s in str(r.sets or "").split() if "-" in s]
    if flip:
        sets = ["-".join(reversed(s.split("-"))) for s in sets]
    rows = [["Sets", str(x["hs"]), str(x["as"]), 1], ["Games", str(r.games2 if flip else r.games1), str(r.games1 if flip else r.games2), 1]]
    team = {}
    tbs = sum(1 for s in sets if sorted(s.split("-")[:2]) == ["6", "7"])
    gh, ga = (r.games2, r.games1) if flip else (r.games1, r.games2)
    for sd, op in (("home", "away"), ("away", "home")):
        rs = []
        if e.get("p_home") is not None:
            p = e["p_home"] if sd == "home" else 1 - e["p_home"]
            rs.append(f"Model gave {names[sd]} {round(p * 100)}% to win.")
        if x.get("void"):
            rs.append("The match was not completed (retirement or walkover).")
        mine, theirs = (gh, ga) if sd == "home" else (ga, gh)
        if mine + theirs:
            rs.append(f"Won {mine} of {mine + theirs} games ({round(mine / (mine + theirs) * 100)}%).")
        team[sd] = {"verdict": "par", "reasons": rs}
    if tbs:
        team["home"]["reasons"].append(f"{tbs} set{'s' if tbs > 1 else ''} went to a tie-break: very close.")
    return {"sport": "tennis", "date": x["date"], "home": x["home"], "away": x["away"], "hs": x["hs"], "as": x["as"], "pre": e,
            "headline": headline("tennis", x, e, names), "stats": rows, "sets": sets, "events": [], "team": team, "players": [], "dnp": []}


def build(days=DAYS):
    global lg_props
    res = json.loads(Path("data/results.json").read_text())
    log = json.loads(Path("data/prediction_log.json").read_text())
    idx = {}
    for k, g in log["games"].items():
        idx[k] = (g, log["props"].get(k, []))
        idx[f"{g['sport']}|{g['date']}|{g['home']}"] = (g, log["props"].get(k, []))
    since = (dt.date.today() - dt.timedelta(days=days)).isoformat()
    jobs = []
    for sp in ("football", "nba", "nfl", "cfb", "tennis"):
        for x in res.get(sp, []):
            if not x.get("date") or x["date"] < since:
                continue
            y = dict(x)
            if sp == "football":
                y["hs"], y["as"] = x["home_goals"], x["away_goals"]; lk = f"football:{x['key']}"
            elif sp == "tennis":
                y["hs"], y["as"] = x["home_sets"], x["away_sets"]; lk = f"tennis:{x.get('id')}"
            else:
                y["hs"], y["as"] = x["home_pts"], x["away_pts"]; lk = None
            hit = idx.get(lk) if lk else None
            hit = hit or idx.get(f"{sp}|{x['date']}|{x['home']}")
            if hit or sp == "football":
                jobs.append((sp, y, hit))
    conn = connect()
    # download the box scores in parallel first (cached on disk), then build reports one by one
    def fetch(j):
        sp, y, hit = j
        if sp == "football":
            summary(f"soccer/{y['league']}", y["key"])
        elif sp in PATH and hit:
            summary(PATH[sp], hit[0]["id"])
    with ThreadPoolExecutor(6) as ex:
        list(ex.map(fetch, jobs))
    out = {}
    for sp, y, hit in jobs:
        lg, lg_props = (hit if hit else (None, []))
        try:
            rep = football_report(y, lg, conn) if sp == "football" else nba_report(y, lg, conn) if sp == "nba" else \
                tennis_report(y, lg, conn) if sp == "tennis" else us_report(sp, y, lg, conn)
        except Exception as e:                       # a report that cannot be built is left out, the rest still ship
            print(f"  report failed for {sp} {y.get('key')}: {e!r}")
            rep = None
        if rep:
            out[f"{sp}|{y['key']}"] = rep
    return {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), "days": days, "games": out}


def main():
    d = build()
    OUT.write_text(json.dumps(d, separators=(",", ":"), allow_nan=False))
    by = {}
    for k in d["games"]:
        by[k.split("|")[0]] = by.get(k.split("|")[0], 0) + 1
    print(f"wrote {OUT}: {by}, {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
