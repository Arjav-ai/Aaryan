"""Pre-match analysis: every factor a game model used for one upcoming game, and how much it moved the win chance.

Each factor is switched off in turn (set to the league average, or to zero for home advantage, rest and injuries) and the
win chance recomputed; the difference is what that factor is worth in this game. Ranks compare a team with the other
teams in the same competition. Nothing here changes a prediction: it only takes apart the numbers the models already use.

Output per game (attached as game["preview"] by each predictor):
  factors: [{"k": label, "side": "home"/"away"/None, "pp": win-chance points that factor gives that side, "txt": sentence}]
  method:  one paragraph on how the model works and what it weighs
  ignores: what the model does not know about
"""
import math

import numpy as np

from .soccer_model import outcome_probs


def _ord(n):
    return f"{n}{'th' if 10 <= n % 100 <= 20 else {1: 'st', 2: 'nd', 3: 'rd'}.get(n % 10, 'th')}"


def _rank(vals: dict, key, high_good=True):
    """1-based rank of key among vals (best first)."""
    order = sorted(vals, key=lambda t: -vals[t] if high_good else vals[t])
    return order.index(key) + 1 if key in vals else None


def _pp(x):
    return round(100 * x, 1)


# ------------------------------------------------------------------ football
FOOTBALL_METHOD = ("The model rates every team's attack and defence from all its results (league, cups and Europe: {n:,} "
                   "matches since {since}), with recent matches counting more: a result from 10 months ago counts half as much as "
                   "last week's. Expected goals for each side come from its attack against the other side's defence, plus home "
                   "advantage; total goals are then tuned with shot numbers (30% weight), which predicted totals better in testing. "
                   "Win, draw and score chances come from those expected goals.")
FOOTBALL_IGNORES = ["Injuries, suspensions and the starting line-up (no free source before kick-off)",
                    "Rotation, motivation and fixture congestion", "Weather and the referee",
                    "A new manager, until the results under him come through"]


def football(tm, g, comp_teams, comp_name, country=None, n_matches=0, since=""):
    """tm: fitted soccer_model.TeamModel; comp_teams: team ids that played in this competition in the last year."""
    h, a = tm.key(g["home_id"], country), tm.key(g["away_id"], country)
    if h is None or a is None:
        return None
    ids = [t for t in comp_teams if t in tm.idx] or list(tm.idx)
    att = {t: float(tm.att[tm.idx[t]]) for t in ids}
    dfn = {t: float(tm.dfn[tm.idx[t]]) for t in ids}
    ma, md = float(np.mean(list(att.values()))), float(np.mean(list(dfn.values()))) if dfn else 0.0
    b, lv = float(tm.reg.intercept_), getattr(tm, "level", 1.0)
    ha_full = 0.0 if g.get("neutral") else float(tm.home_adv)
    full_h, full_a = tm.expected_goals(g["home_id"], g["away_id"], g.get("neutral", False), country)
    raw = lambda ah, dh, aa, da, ha: (lv * math.exp(b + ah + da + ha), lv * math.exp(b + aa + dh))
    A = lambda t: float(tm.att[tm.idx[t]]); D = lambda t: float(tm.dfn[tm.idx[t]])
    base = dict(ah=A(h), dh=D(h), aa=A(a), da=D(a), ha=ha_full)
    r_h, r_a = raw(**base)
    t = (full_h + full_a) / (r_h + r_a)                       # shots-aware total over the results-only total

    def p_home(lh, la):
        o = outcome_probs(tm.grid(lh, la))
        return o["home"], o["away"]

    P = p_home(full_h, full_a)

    def without(**chg):
        x = {**base, **chg}
        lh, la = raw(**x)
        return p_home(lh * t, la * t)

    nm = {"home": g["home"], "away": g["away"]}
    n = len(ids)
    out = []

    def team_rows(sd, tid, opp_sd, opp_tid):
        o = "away" if sd == "home" else "home"
        ra, rd = _rank(att, tid), _rank(dfn, tid, high_good=False)
        k_att = "ah" if sd == "home" else "aa"
        k_def = "dh" if sd == "home" else "da"
        p0 = without(**{k_att: ma})
        idx = 0 if sd == "home" else 1
        d_att = P[idx] - p0[idx]
        mult = math.exp(base[k_att] - ma)
        where = f"{_ord(ra)} of {n} in {comp_name}" if ra and tid in att else "outside this competition's teams"
        out.append({"k": f"{nm[sd]} attack", "side": sd, "pp": _pp(d_att),
                    "txt": f"Rated {where}: scores about {abs(round((mult - 1) * 100))}% {'more' if mult >= 1 else 'fewer'} goals than an average side here."})
        p0 = without(**{k_def: md})
        d_def = P[idx] - p0[idx]
        mult = math.exp(base[k_def] - md)
        where = f"{_ord(rd)} of {n} in {comp_name}" if rd and tid in dfn else "outside this competition's teams"
        out.append({"k": f"{nm[sd]} defence", "side": sd, "pp": _pp(d_def),
                    "txt": f"Rated {where}: lets in about {abs(round((mult - 1) * 100))}% {'more' if mult >= 1 else 'fewer'} goals than an average side here."})

    team_rows("home", h, "away", a)
    team_rows("away", a, "home", h)
    if ha_full:
        p0 = without(ha=0.0)
        out.append({"k": "Home advantage", "side": "home", "pp": _pp(P[0] - p0[0]),
                    "txt": f"Home sides score about {round((math.exp(ha_full) - 1) * 100)}% more goals in our data: worth about {full_h - full_h / math.exp(ha_full):.2f} goals to {g['home']}."})
    else:
        out.append({"k": "Neutral ground", "side": None, "pp": 0.0, "txt": "No home advantage: the match is at a neutral venue."})
    if abs(t - 1) >= 0.03:
        out.append({"k": "Shot numbers", "side": None, "pp": 0.0,
                    "txt": f"These teams' shots point to {'more' if t > 1 else 'fewer'} goals than their results alone: total expected goals {'raised' if t > 1 else 'lowered'} by {abs(round((t - 1) * 100))}% "
                           f"({r_h + r_a:.2f} to {full_h + full_a:.2f}). This moves the goals markets, not who wins."})
    for sd, k in (("home", h), ("away", a)):
        if str(k).startswith("LOW:"):
            out.append({"k": f"{nm[sd]}: lower league", "side": None, "pp": 0.0,
                        "txt": f"{nm[sd]} play in a lower league the model has no results for, so it uses a typical lower-league side's rating."})
    return {"factors": out, "method": FOOTBALL_METHOD.format(n=n_matches, since=since), "ignores": FOOTBALL_IGNORES, "unit": "goals",
            "exp": [round(full_h, 2), round(full_a, 2)]}


# ------------------------------------------------------------------ NBA / NFL / college (GameModel: points = base + offence + opponent defence + home + rest)
def points_model(gm, home, away, hb, ab, sd_margin, adj_margin=0.0, adj_notes=(), names=None, league="NBA", n_label=None,
                 method="", ignores=(), extras=(), exp=None):
    """extras: further steps after the team ratings, each {"k", "dm" (points of home margin), "txt"} (NBA: line-up, bookmaker)."""
    if home not in gm.idx or away not in gm.idx:
        return None
    c, n = gm.reg.coef_, gm.n
    off = {t: float(c[i]) for t, i in gm.idx.items()}
    dfn = {t: float(c[n + i]) for t, i in gm.idx.items()}       # points the team lets the opponent score (higher = worse)
    mo, md = float(np.mean(list(off.values()))), float(np.mean(list(dfn.values())))
    hc = float(c[2 * n])
    rest_own, rest_opp = (float(c[2 * n + 1]), float(c[2 * n + 2])) if gm.use_rest else (0.0, 0.0)
    mh, ma = gm.expected_points(home, away, hb, ab)
    margin = mh - ma + adj_margin + sum(x["dm"] for x in extras)
    win = lambda m: 0.5 * math.erfc(-m / (sd_margin * math.sqrt(2)))
    P = win(margin)
    nm = names or {"home": home, "away": away}
    N = n_label or len(off)
    out = []
    parts = [("home", home, "offence", off[home] - mo, +1), ("home", home, "defence", dfn[home] - md, -1),
             ("away", away, "offence", off[away] - mo, -1), ("away", away, "defence", dfn[away] - md, +1)]
    for sd, t, kind, dev, sign in parts:
        dm = sign * dev                                   # effect on the home-minus-away margin
        pp = win(margin) - win(margin - dm)               # toward home
        pp_side = pp if sd == "home" else -pp
        if kind == "offence":
            rk = _rank(off, t)
            txt = f"Rated {_ord(rk)} of {N} in {league}: scores about {abs(dev):.1f} points a game {'more' if dev >= 0 else 'fewer'} than an average team would against the same defence."
        else:
            rk = _rank(dfn, t, high_good=False)
            txt = f"Rated {_ord(rk)} of {N} in {league}: lets in about {abs(dev):.1f} points a game {'more' if dev >= 0 else 'fewer'} than an average defence."
        out.append({"k": f"{nm[sd]} {kind}", "side": sd, "pp": _pp(pp_side), "txt": txt})
    if hc:
        out.append({"k": "Home advantage", "side": "home", "pp": _pp(win(margin) - win(margin - hc)),
                    "txt": f"Worth about {hc:.1f} points to {nm['home']} in our data."})
    for sd, b2b in (("home", hb), ("away", ab)):
        if b2b and gm.use_rest:
            dm = (rest_own - rest_opp) * (1 if sd == "home" else -1)
            out.append({"k": f"{nm[sd]} on a back-to-back", "side": sd, "pp": _pp((win(margin) - win(margin - dm)) * (1 if sd == "home" else -1)),
                        "txt": f"{nm[sd]} played yesterday: tired legs cost about {abs(rest_own - rest_opp):.1f} points of margin in our data."})
    if adj_margin:
        who = ", ".join(f"{a['player']} ({nm['home'] if a['team'] == home else nm['away'] if a['team'] == away else a['team']})" for a in adj_notes) or "players ruled out"
        out.append({"k": "Players ruled out", "side": "home" if adj_margin > 0 else "away",
                    "pp": _pp(abs(win(margin) - win(margin - adj_margin))),
                    "txt": f"{who}: moves the expected margin {abs(adj_margin):.1f} points toward {nm['home'] if adj_margin > 0 else nm['away']}."})
    for x in extras:
        if abs(x["dm"]) >= 0.05:
            out.append({"k": x["k"], "side": "home" if x["dm"] > 0 else "away", "pp": _pp(abs(win(margin) - win(margin - x["dm"]))), "txt": x["txt"]})
    return {"factors": out, "method": method, "ignores": list(ignores), "unit": "points", "exp": exp or [round(mh, 1), round(ma, 1)]}


NBA_METHOD = ("Three steps. 1) Team ratings: offence and defence from {n:,} regular-season games since {since}, recent games "
              "counting more, plus home court and back-to-backs. 2) Tonight's line-up: the players available (ESPN's injury "
              "report) rated by their recent points, rebounds, assists, threes, steals, blocks and turnovers per minute and their "
              "usual minutes. 3) When DraftKings has a line, the chances lean 85% on it: in testing on 1,247 games the line was "
              "more accurate than our model, and betting against it lost money. Win, spread and total chances come from the "
              "expected margin and total.")
NBA_IGNORES = ["Late scratches and rest days announced after this page was refreshed", "Motivation (tanking, resting stars late in the season)",
               "Travel and time zones beyond back-to-backs"]
NFL_METHOD = ("The model rates each team's offence and defence from {n:,} games since {since}, with recent games counting more "
              "(a game {hl} ago counts half), plus home advantage. Win, spread and total chances come from the expected margin and total.")
NFL_IGNORES = ["Injuries and quarterback changes (the game model does not adjust for them; player props skip players ruled out)",
               "Weather (collected, but not used yet)", "Rest after bye weeks and short weeks"]
CFB_IGNORES = ["Injuries (no free source for college)", "Weather (collected, but not used yet)", "Motivation in bowl and rivalry games"]


# ------------------------------------------------------------------ tennis
TENNIS_METHOD = ("The model gives every player an Elo rating that goes up after wins and down after losses, by more when the "
                 "result was a surprise and when the player has few matches. For men it adds a layer per court surface "
                 "(tested: a small gain; none for women). The win chance comes from the rating gap.")
TENNIS_IGNORES = ["Injuries, fatigue from long earlier rounds and retirements", "Head-to-head match-ups beyond the ratings",
                  "Conditions (altitude, indoor/outdoor, balls)"]


def tennis(elo, p1, p2, surf, tour, names, active):
    """active: player ids with matches in the last year (for ranks)."""
    from .tennis_model import win_prob
    r1, r2 = elo.rating(p1), elo.rating(p2)
    s1, s2 = elo.rating(p1, surf) - r1, elo.rating(p2, surf) - r2
    P = elo.predict(p1, p2, surf)
    rat = {p: elo.rating(p) for p in active if elo.n.get(p, 0) >= 10}
    out = []
    p_no_gap = win_prob((r1 + s1) - (r1 + s2), elo.scale)        # same overall rating, surfaces kept
    gap = r1 - r2
    fav = "home" if gap >= 0 else "away"
    rk1, rk2 = _rank(rat, p1), _rank(rat, p2)
    rk = lambda r: f"rated {_ord(r)} of {len(rat)} active {tour.upper()} players" if r else "not ranked here (few matches)"
    out.append({"k": "Rating gap", "side": fav, "pp": _pp(abs(P - p_no_gap)),
                "txt": f"{names['home']} {round(r1)} ({rk(rk1)}), {names['away']} {round(r2)} ({rk(rk2)}): a gap of {abs(round(gap))} points."})
    if abs(s1 - s2) >= 1:
        p0 = win_prob(r1 - r2, elo.scale)
        sd = "home" if s1 - s2 > 0 else "away"
        out.append({"k": f"Surface: {surf}", "side": sd, "pp": _pp(abs(P - p0)),
                    "txt": f"On {surf} {names['home']} is {s1:+.0f} and {names['away']} {s2:+.0f} rating points against their overall level."})
    for sd, p in (("home", p1), ("away", p2)):
        m = elo.n.get(p, 0)
        if m < 25:
            out.append({"k": f"{names[sd]}: few matches", "side": None, "pp": 0.0,
                        "txt": f"Only {m} matches in our data, so the rating is still settling: treat the chance as rough."})
    return {"factors": out, "method": TENNIS_METHOD, "ignores": TENNIS_IGNORES, "unit": "rating"}


def rename(pv, names: dict):
    """Swap team codes for full names in a preview built before the names were known (NBA)."""
    if not pv:
        return pv
    import re
    sub = lambda s: re.sub(r"\b(" + "|".join(map(re.escape, names)) + r")\b", lambda m: names[m.group(1)], s) if names else s
    for f in pv["factors"]:
        f["k"], f["txt"] = sub(f["k"]), sub(f["txt"])
    return pv
