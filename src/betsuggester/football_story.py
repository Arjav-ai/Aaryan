"""Shot-by-shot analysis of a finished football match, used by the match report (postgame.py).

Every shot in ESPN's commentary gets an expected-goals value (football_xg.py). From those this module builds:
  * a chance timeline (cumulative xG per side, with goals marked),
  * the result "from the chances alone": each shot treated as an independent chance, which gives win/draw/loss odds,
  * a written match story (each half, each goal and big miss, what changed after each goal, substitutes' impact),
  * chance-quality rows, goalkeeping (shots on target faced vs goals let in), the biggest chances and per-player numbers.

Measured on 3,883 saved matches whose commentary accounts for every goal (Dec 2026):
  * raw odds from the chances are over-confident at the ends (94% -> won 82%), so they are calibrated with CAL;
  * a side with at least twice the opponent's xG and 1.0 more failed to win 29% of 1,411 such matches.
"""
import math

from . import football_xg as fx

BIG = 0.30                      # a "big chance": at least a 30% chance of scoring
DOMINANT_N, DOMINANT_FAIL = "1,411", 29
# "result from the chances" is over-confident at the extremes (a side the chances gave 94% won 82%), so the raw
# odds are mapped through what actually happened in 3,883 saved matches (pairs: raw odds -> how often it happened).
CAL = [(0.0, 0.0), (0.054, 0.112), (0.153, 0.196), (0.248, 0.252), (0.342, 0.332), (0.447, 0.429), (0.548, 0.498),
       (0.646, 0.607), (0.749, 0.685), (0.847, 0.77), (0.938, 0.822), (1.0, 0.86)]
ZONE_TXT = {"vcr": "from very close range", "six": "in the six-yard box", "centre": "from the centre of the box",
            "side": "from the side of the box", "angle": "from a tight angle", "outside": "from outside the box",
            "long": "from long range", "pen": "", "unknown": ""}
INBOX = {"vcr", "six", "centre", "side", "angle", "pen"}
OUT_TXT = {"goal": "scored", "saved": "saved", "missed": "missed", "blocked": "blocked"}


def r2(v):
    return round(float(v), 2)


def desc(s) -> str:
    """'header from the six-yard box from a corner' etc."""
    t = s["text"]
    if s["zone"] == "pen":
        return "penalty"
    kind = "header" if s["header"] else "left-foot shot" if "left footed" in t else "right-foot shot" if "right footed" in t else "shot"
    if s["freekick"]:
        kind = "direct free kick"
    out = f"{kind} {ZONE_TXT.get(s['zone'], '')}".strip()
    setup = "after a through ball" if s["through"] else "from a cross" if s["cross"] else "from a corner" if s["corner"] \
        else "on a fast break" if s["fastbreak"] else "from a set piece" if s["setpiece"] else ""
    return f"{out} {setup}".strip()


def dist(ps):
    """Chance of 0, 1, 2 ... goals from independent chances ps (Poisson-binomial)."""
    d = [1.0]
    for p in ps:
        d = [a * (1 - p) + (d[i - 1] * p if i else 0.0) for i, a in enumerate(d + [0.0])]
    return d


def cal(p):
    for (x0, y0), (x1, y1) in zip(CAL, CAL[1:]):
        if p <= x1:
            return y0 + (y1 - y0) * (p - x0) / (x1 - x0)
    return CAL[-1][1]


def fair(h, a, raw=False):
    dh, da = dist(h), dist(a)
    ph = sum(dh[i] * da[j] for i in range(len(dh)) for j in range(len(da)) if i > j)
    pd = sum(dh[i] * da[i] for i in range(min(len(dh), len(da))))
    pa = max(1 - ph - pd, 0.0)
    if not raw:
        ph, pd, pa = cal(ph), cal(pd), cal(pa)
        t = ph + pd + pa
        ph, pd, pa = ph / t, pd / t, pa / t
    best = max(((i, j) for i in range(len(dh)) for j in range(len(da))), key=lambda ij: dh[ij[0]] * da[ij[1]])
    return {"home": round(ph, 3), "draw": round(pd, 3), "away": round(pa, 3), "likely": list(best)}


def keeper(d, side):
    for r in d.get("rosters", []):
        if r.get("homeAway") == side:
            for p in r.get("roster", []):
                if p.get("starter") and (p.get("position") or {}).get("abbreviation") == "G":
                    return p["athlete"]["displayName"]
    return None


def period_of(mn):
    return 1 if mn < 46 else 2 if mn < 91 else 3 if mn < 106 else 4


def pl(n, word, plural=None):
    return f"{n} {word if n == 1 else plural or word + 's'}"


def analyse(d, x, e, reds, subs_on):
    """d: ESPN summary; x: result row (home, away, hs, as); e: model's pre-game expectations; reds: [(clock, side, player)];
    subs_on: {normalised name: clock} for substitutes. Returns None when the commentary has no shots."""
    m = fx.load()
    shots, ogs = fx.parse_shots(d)
    shots = [s for s in shots if s["side"] in ("home", "away")]
    if len(shots) < 4:
        return None
    for s in shots:
        s["xg"] = fx.xg(s, m)
        s["xgot"] = fx.xg_on_target(s, m) if s["outcome"] in ("goal", "saved") else 0.0
    allshots, allogs = shots, ogs
    if x.get("extra"):                 # bets settle on 90 minutes, and so does the score here: extra time is only narrated
        shots = [s for s in shots if s["period"] <= 2]
        ogs = [o for o in ogs if o["period"] <= 2]
    names = {"home": x["home"], "away": x["away"]}
    other = {"home": "away", "away": "home"}
    goals = {"home": x["hs"], "away": x["as"]}
    found = sum(s["outcome"] == "goal" for s in shots) + len(ogs)
    complete = found == goals["home"] + goals["away"]
    S = {sd: [s for s in shots if s["side"] == sd] for sd in ("home", "away")}
    XG = {sd: sum(s["xg"] for s in S[sd]) for sd in S}
    fr = fair([s["xg"] for s in S["home"]], [s["xg"] for s in S["away"]])

    # goals in order, with the running score
    gl = [{"minute": s["minute"], "clock": s["clock"], "period": s["period"], "side": s["side"], "kind": "pen" if s["zone"] == "pen" else "goal",
           "player": s["player"], "assist": s["assist"], "xg": s["xg"], "desc": desc(s)} for s in allshots if s["outcome"] == "goal"]
    gl += [{"minute": o["minute"], "clock": o["clock"], "period": o["period"], "side": o["side"], "kind": "og", "player": o["player"]}
           for o in allogs if o["side"]]
    gl.sort(key=lambda g: (g["period"], g["minute"]))
    sc = {"home": 0, "away": 0}
    for g in gl:
        sc[g["side"]] += 1
        g["score"] = f"{sc['home']}-{sc['away']}"

    # ---- timeline for the chart
    timeline = [[s["minute"], s["side"][0], r2(s["xg"]), s["outcome"][0], s["player"], s["period"]] for s in sorted(shots, key=lambda s: (s["period"], s["minute"]))]
    own = [[o["minute"], o["side"][0], o["player"], o["period"]] for o in ogs if o["side"]]

    # ---- chance quality rows [label, home, away, better]
    def q(sd):
        ss = S[sd]
        big = [s for s in ss if s["xg"] >= BIG]
        return {"xg": XG[sd], "n": len(ss), "per": XG[sd] / max(len(ss), 1), "big": len(big), "bigg": sum(s["outcome"] == "goal" for s in big),
                "box": sum(s["zone"] in INBOX for s in ss), "out": sum(s["zone"] in ("outside", "long") for s in ss),
                "head": sum(s["header"] for s in ss), "wood": sum(s["woodwork"] for s in ss),
                "npg": sum(s["outcome"] == "goal" and s["zone"] != "pen" for s in ss), "npxg": sum(s["xg"] for s in ss if s["zone"] != "pen")}
    Q = {sd: q(sd) for sd in S}
    quality = [["Expected goals (xG)", f"{Q['home']['xg']:.2f}", f"{Q['away']['xg']:.2f}", 1],
               ["Shots", str(Q["home"]["n"]), str(Q["away"]["n"]), 1],
               ["xG per shot", f"{Q['home']['per']:.2f}", f"{Q['away']['per']:.2f}", 1],
               ["Big chances (scored)", f"{Q['home']['big']} ({Q['home']['bigg']})", f"{Q['away']['big']} ({Q['away']['bigg']})", 1],
               ["Shots inside the box", str(Q["home"]["box"]), str(Q["away"]["box"]), 1],
               ["Shots from outside", str(Q["home"]["out"]), str(Q["away"]["out"]), 0],
               ["Headers", str(Q["home"]["head"]), str(Q["away"]["head"]), 0]]
    if Q["home"]["wood"] or Q["away"]["wood"]:
        quality.append(["Hit the woodwork", str(Q["home"]["wood"]), str(Q["away"]["wood"]), 1])

    # ---- goalkeeping: on-target shots each keeper faced
    gk = {}
    for sd in ("home", "away"):
        faced = [s for s in S[other[sd]] if s["outcome"] in ("goal", "saved")]
        exp = sum(s["xgot"] for s in faced)
        let = sum(s["outcome"] == "goal" for s in faced)
        gk[sd] = {"name": keeper(d, sd), "faced": len(faced), "saved": len(faced) - let, "let": let, "exp": r2(exp), "prevented": r2(exp - let)}

    # ---- biggest chances
    top = sorted(shots, key=lambda s: -s["xg"])[:8]
    top = [[s["clock"], s["side"], s["player"], desc(s), r2(s["xg"]), s["outcome"] + ("+post" if s["woodwork"] else "")] for s in top if s["xg"] >= 0.08]

    # ---- players
    P = {}
    for s in shots:
        p = P.setdefault(s["player"], {"side": s["side"], "shots": 0, "sot": 0, "goals": 0, "xg": 0.0, "xa": 0.0, "kp": 0, "bigmiss": 0})
        p["shots"] += 1
        p["sot"] += s["outcome"] in ("goal", "saved")
        p["goals"] += s["outcome"] == "goal"
        p["xg"] += s["xg"]
        p["bigmiss"] += s["xg"] >= BIG and s["outcome"] != "goal"
        if s["assist"]:
            a = P.setdefault(s["assist"], {"side": s["side"], "shots": 0, "sot": 0, "goals": 0, "xg": 0.0, "xa": 0.0, "kp": 0, "bigmiss": 0})
            a["xa"] += s["xg"]
            a["kp"] += 1
    players = {}
    for sd in ("home", "away"):
        rows = sorted(((n, p) for n, p in P.items() if p["side"] == sd), key=lambda np: -(np[1]["xg"] + np[1]["xa"]))[:5]
        players[sd] = [[n, p["shots"], p["sot"], p["goals"], r2(p["xg"]), p["kp"], r2(p["xa"])] for n, p in rows if p["xg"] + p["xa"] >= 0.05]

    # ---- story
    story = []
    fav = None
    if e.get("p_home") is not None:
        fav = "home" if e["p_home"] >= e.get("p_away", 0) else "away"
        pre = f"Before kick-off the model made {names[fav]} favourites at {round(e[{'home': 'p_home', 'away': 'p_away'}[fav]] * 100)}%"
        if e.get("home") is not None:
            pre += f" and expected roughly {e['home']:.1f} goals to {e['away']:.1f}"
        story.append(pre + ".")

    def half(per, label):
        hs = [s for s in allshots if s["period"] == per]
        if not hs:
            return
        xh, xa = sum(s["xg"] for s in hs if s["side"] == "home"), sum(s["xg"] for s in hs if s["side"] == "away")
        nh, na = sum(s["side"] == "home" for s in hs), sum(s["side"] == "away" for s in hs)
        sh = lambda n: pl(n, "shot")
        lead = "home" if xh > xa else "away"
        hi, lo = max(xh, xa), min(xh, xa)
        if hi - lo < 0.25:
            open_ = f"The {label} was even: {sh(nh)} to {na}, chances worth {xh:.2f} xG to {xa:.2f}."
        elif hi >= 2 * max(lo, 0.05) and hi - lo >= 0.5:
            open_ = f"{names[lead]} controlled the {label}: {sh(nh if lead == 'home' else na)} to {na if lead == 'home' else nh}, {hi:.2f} xG to {lo:.2f}."
        else:
            open_ = f"{names[lead]} edged the {label}: {sh(nh if lead == 'home' else na)} to {na if lead == 'home' else nh}, {hi:.2f} xG to {lo:.2f}."
        story.append(open_)
        bits = []
        evs = [(g["minute"], "g", g) for g in gl if g["period"] == per]
        evs += [(s["minute"], "m", s) for s in hs if s["xg"] >= BIG and s["outcome"] != "goal"]
        evs += [(s["minute"], "w", s) for s in hs if s["woodwork"] and s["xg"] < BIG and s["outcome"] != "goal"]
        evs += [(fx.minute(c), "r", (c, sd, p)) for c, sd, p in reds if period_of(fx.minute(c)) == per]
        for _, k, v in sorted(evs, key=lambda t: t[0]):
            if k == "g" and v["kind"] == "og":
                bits.append(f"{v['clock']}: Own goal by {v['player']} gave {names[v['side']]} a goal they did not create ({v['score']}).")
            elif k == "g":
                how = "scored the penalty" if v["kind"] == "pen" else f"scored with a {v['desc']}"
                ast = f", set up by {v['assist']}" if v.get("assist") else ""
                rate = f"a {round(v['xg'] * 100)}% chance"
                bits.append(f"{v['clock']}: {v['player']} {how}{ast} ({rate}; {v['score']}).")
            elif k == "m" and v["zone"] == "pen":
                bits.append(f"{v['clock']}: {v['player']} " + ("had his penalty saved" if v["outcome"] == "saved" else "missed a penalty")
                            + (" (hit the woodwork)" if v["woodwork"] else "") + f" for {names[v['side']]} (penalties go in {round(v['xg'] * 100)}% of the time).")
            elif k == "m":
                verb = {"saved": "was denied by the keeper", "missed": "missed", "blocked": "was blocked"}.get(v["outcome"], "missed")
                post = " (hit the woodwork)" if v["woodwork"] else ""
                bits.append(f"{v['clock']}: big chance for {names[v['side']]}: {v['player']} {verb}{post} with a {desc(v)} ({round(v['xg'] * 100)}% chance).")
            elif k == "w":
                bits.append(f"{v['clock']}: {v['player']} hit the woodwork for {names[v['side']]}.")
            elif k == "r":
                bits.append(f"{v[0]}: {v[2]} of {names[v[1]]} was sent off.")
        story.extend(bits)
        if per == 1:
            ht = [g for g in gl if g["period"] == 1]
            story.append(f"Half-time: {ht[-1]['score'] if ht else '0-0'}.")

    half(1, "first half")
    half(2, "second half")
    if any(s["period"] > 2 for s in allshots):
        for per in sorted({s["period"] for s in allshots if s["period"] > 2}):
            half(per, "first half of extra time" if per == 3 else "second half of extra time")
        story.append("Bets are settled on the 90 minutes, so the chance numbers below leave out extra time.")

    # what happened after each goal: chances in each spell of at least 10 minutes
    spells, last, state = [], 0.0, "0-0"
    marks = [(g["minute"], g["score"]) for g in gl]
    for mn, scr in marks + [(999, None)]:
        hs = [s for s in shots if last <= s["minute"] < mn]
        span = (min(mn, 90) - last)
        if span >= 10 and hs and state != "0-0":
            xh, xa = sum(s["xg"] for s in hs if s["side"] == "home"), sum(s["xg"] for s in hs if s["side"] == "away")
            h, a = (int(v) for v in state.split("-"))
            if h != a:
                ld = "home" if h > a else "away"
                lx, tx = (xh, xa) if ld == "home" else (xa, xh)
                if tx >= lx + 0.4:
                    spells.append(f"At {state}, {names[ld]} sat deeper: {names[other[ld]]} created {tx:.2f} xG to {lx:.2f} while chasing the game.")
                elif lx >= tx + 0.4:
                    spells.append(f"At {state}, {names[ld]} kept attacking ({lx:.2f} xG to {tx:.2f}) rather than sitting on the lead.")
        last, state = mn, scr or state
    if spells:
        story.append(" ".join(spells))

    # substitutes who changed it
    subs = []
    for n, p in P.items():
        k = fx.norm(n)
        if k in subs_on and (p["goals"] or p["xg"] + p["xa"] >= 0.3):
            subs.append(f"{n} came off the bench at {subs_on[k]} and " + (
                f"scored {pl(p['goals'], 'goal')}" if p["goals"] else f"added {p['xg'] + p['xa']:.2f} xG of chances") + f" for {names[p['side']]}.")
    for gl_ in gl:
        if gl_["kind"] != "og" and gl_.get("assist") and fx.norm(gl_["assist"]) in subs_on and not any(gl_["assist"] in t for t in subs):
            subs.append(f"Substitute {gl_['assist']} set up {gl_['player']}'s goal at {gl_['clock']}.")
    if subs:
        story.append(" ".join(subs))

    # verdict on the result vs the chances
    res = "home" if goals["home"] > goals["away"] else "away" if goals["away"] > goals["home"] else "draw"
    pr = {"home": fr["home"], "away": fr["away"], "draw": fr["draw"]}
    lk = fr["likely"]
    v = (f"Judged only on the chances each side created ({XG['home']:.2f} xG to {XG['away']:.2f}), {names['home']} would win this match "
         f"{round(pr['home'] * 100)}% of the time, draw {round(pr['draw'] * 100)}% and lose {round(pr['away'] * 100)}%; the most likely score was {lk[0]}-{lk[1]}.")
    why = []
    if pr[res] >= max(pr.values()) - 1e-9:
        v += " The result matched the chances: it was the most likely outcome."
    elif pr[res] >= 0.25:
        v += " The result was plausible but not the most likely one."
    else:
        v += f" The result went against the chances (only {round(pr[res] * 100)}% likely from them)."
        for sd in ("home", "away"):
            diff = Q[sd]["npg"] - Q[sd]["npxg"]
            if diff <= -0.8:
                why.append(f"{names[sd]} scored {Q[sd]['npg']} from open play and set pieces worth {Q[sd]['npxg']:.2f} xG")
            elif diff >= 0.8:
                why.append(f"{names[sd]} scored {Q[sd]['npg']} from chances worth only {Q[sd]['npxg']:.2f} xG")
            if gk[sd]["prevented"] >= 0.7 and gk[sd]["name"]:
                why.append(f"{gk[sd]['name']} saved shots that would usually bring {gk[sd]['exp']:.1f} goals and let in {gk[sd]['let']}")
        for o in ogs:
            if o["side"]:
                why.append(f"an own goal by {o['player']} handed {names[o['side']]} a goal")
        for g in gl:
            if g["kind"] == "goal" and g["xg"] < 0.12 and (res == "draw" or g["side"] == res):
                why.append(f"{g['player']} scored from a chance that goes in only {round(g['xg'] * 100)}% of the time")
        want = max(("home", "away"), key=lambda sd: pr[sd])
        miss = sorted((s for s in S[want] if s["outcome"] != "goal"), key=lambda s: -s["xg"])[:3]
        if miss and res != want:
            why.append(f"{names[want]}'s best misses: " + ", ".join(f"{s['player']} {s['clock']} ({round(s['xg'] * 100)}%)" for s in miss))
        if why:
            v += " Why: " + "; ".join(why) + "."
    story.append(v)
    if not complete:
        story.append("Note: ESPN's commentary for this match does not list every goal, so the chance numbers may miss a few shots.")

    # team-level lines for the "why" boxes
    team = {}
    for sd in ("home", "away"):
        op = other[sd]
        r = []
        if e.get(sd) is not None:
            r.append(f"Attack: created {XG[sd]:.2f} xG; the model expected about {e[sd]:.1f} goals from them. They scored {goals[sd]}.")
            r.append(f"Defence: allowed {XG[op]:.2f} xG; the model expected about {e[op]:.1f} goals against. They conceded {goals[op]}.")
        else:
            r.append(f"Created {XG[sd]:.2f} xG and allowed {XG[op]:.2f}.")
        big = [s for s in S[sd] if s["xg"] >= BIG and s["outcome"] != "goal"]
        diff = Q[sd]["npg"] - Q[sd]["npxg"]
        if diff <= -0.8:
            r.append(f"Poor finishing: {pl(Q[sd]['npg'], 'goal')} (not counting penalties or own goals) from chances worth {Q[sd]['npxg']:.2f}.")
        elif diff >= 0.8:
            r.append(f"Clinical: {pl(Q[sd]['npg'], 'goal')} (not counting penalties or own goals) from chances worth only {Q[sd]['npxg']:.2f}.")
        if big:
            r.append("Missed big chances: " + "; ".join(f"{s['player']} {s['clock']} ({round(s['xg'] * 100)}%)" for s in big[:3]) + ".")
        g = gk[op]
        if g["name"] and g["faced"] >= 3 and (g["prevented"] >= 0.6 or (g["prevented"] <= -0.8 and g["let"] >= 2)):
            r.append(f"The other keeper, {g['name']}, " + (f"was excellent: on-target shots worth {g['exp']:.1f} goals, only {g['let']} went in." if g["prevented"] > 0
                     else f"had a poor day: on-target shots worth {g['exp']:.1f} goals, {g['let']} went in."))
        if XG[sd] >= 2 * max(XG[op], 0.05) and XG[sd] - XG[op] >= 1 and goals[sd] <= goals[op]:
            r.append(f"Dominated the chances but did not win. That happens: in {DOMINANT_N} matches in our data where a side had twice the opponent's xG "
                     f"and at least 1.0 more, it failed to win {DOMINANT_FAIL}% of the time.")
        elif XG[op] >= 2 * max(XG[sd], 0.05) and XG[op] - XG[sd] >= 1 and goals[sd] > goals[op]:
            r.append("Won despite clearly worse chances: a smash-and-grab.")
        if Q[sd]["n"] >= 8 and Q[sd]["per"] < 0.07:
            r.append(f"Shot from poor positions: {Q[sd]['out']} of {Q[sd]['n']} shots from outside the box, {Q[sd]['per']:.2f} xG per shot.")
        team[sd] = r
    return {"xg": {"home": r2(XG["home"]), "away": r2(XG["away"])}, "fair": fr, "timeline": timeline, "own": own, "story": story,
            "quality": quality, "gk": gk, "top": top, "players": players, "team": team, "pxg": {n: [r2(p["xg"]), r2(p["xa"]), p["bigmiss"]] for n, p in P.items()},
            "complete": complete}
