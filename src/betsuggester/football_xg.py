"""Expected goals (xG) for football from ESPN's shot-by-shot commentary.

ESPN publishes no xG, but its commentary (Opta-style text) describes every shot: where it was taken from (six-yard
box, centre of the box, side of the box, difficult angle, outside the box, long range), foot or header, how it was
set up (through ball, cross, corner, free kick, fast break) and what happened (goal, saved, missed, blocked,
woodwork). A logistic regression fitted on our own saved matches turns that into a chance of scoring per shot.
Coefficients live in data/xg_model.json (fit with: python -m betsuggester.football_xg fit).
"""
import glob
import json
import math
import re
import sys
import unicodedata
from pathlib import Path

MODEL = Path("data/xg_model.json")

SHOT = re.compile(r"^(Attempt (missed|saved|blocked)|Goal!|Penalty (saved|missed)[.!])")
WHO = re.compile(r"\.\s([^().]+?) \(([^()]+)\)")
OWN = re.compile(r"^Own Goal by ([^,]+), ([^.]+)\.")


def zone(t: str) -> str:
    if "penalty" in t.lower() and ("converts the penalty" in t or t.startswith("Penalty")):
        return "pen"
    if "from a free kick" in t:                        # direct free-kick goals carry no location: outside the box
        return "outside"
    for k, r in (("vcr", "very close range"), ("six", "six yard box"), ("angle", "difficult angle"), ("long", "long range|more than \\d+ yards"),
                 ("outside", "outside the box"), ("side", "(left|right) side of the box"), ("centre", "centre of the box")):
        if re.search(r, t):
            return k
    return "unknown"


def features(t: str) -> dict:
    z = zone(t)
    return {"zone": z,
            "header": int("header" in t),
            "freekick": int("direct free kick" in t or "from a free kick" in t),
            "corner": int("following a corner" in t),
            "setpiece": int("set piece" in t),
            "fastbreak": int("fast break" in t),
            "through": int("through ball" in t),
            "cross": int("with a cross" in t),
            "assisted": int("Assisted by" in t)}


def minute(disp: str) -> float:
    m = re.match(r"(\d+)'(?:\+(\d+)')?", disp or "")
    return float(m.group(1)) + (float(m.group(2)) / 100 if m.group(2) else 0) if m else 0.0


def norm(s):
    return "".join(c for c in unicodedata.normalize("NFKD", str(s)) if not unicodedata.combining(c)).lower().strip()


def side_map(summary: dict) -> dict:
    """player name -> 'home'/'away' from the line-ups."""
    out = {}
    for r in summary.get("rosters", []):
        for p in r.get("roster", []):
            out[norm(p["athlete"]["displayName"])] = r.get("homeAway")
    return out


def team_names(summary: dict) -> dict:
    out = {}
    for c in summary.get("header", {}).get("competitions", [{}])[0].get("competitors", []):
        t = c.get("team", {})
        for k in ("displayName", "shortDisplayName", "name", "location"):
            if t.get(k):
                out[norm(t[k])] = c.get("homeAway")
    return out


def parse_shots(summary: dict):
    """-> (shots, own_goals). shot: minute, side, player, assist, outcome, woodwork, text + features.
    own goal: minute, side (team that BENEFITED), player."""
    players, teams = side_map(summary), team_names(summary)
    shots, ogs = [], []
    for x in summary.get("commentary", []):
        t = (x.get("text") or "").strip()
        if t.startswith("Penalty Shootout"):           # shoot-out kicks are not chances from the match
            break
        clock = (x.get("time") or {}).get("displayValue", "")
        mn = minute(clock)
        per = ((x.get("play") or {}).get("period") or {}).get("number") or (1 if mn <= 45.9 else 2)
        o = OWN.match(t)
        if o:
            sd = players.get(norm(o.group(1))) or teams.get(norm(o.group(2)))
            ogs.append({"minute": mn, "clock": clock, "period": per, "side": {"home": "away", "away": "home"}.get(sd), "player": o.group(1)})
            continue
        m = SHOT.match(t)
        if not m:
            continue
        w = WHO.search(t)
        if not w:
            continue
        player, team = w.group(1).strip(), w.group(2).strip()
        sd = players.get(norm(player)) or teams.get(norm(team))
        if t.startswith("Goal!"):
            out = "goal"
        elif t.startswith("Penalty saved"):
            out = "saved"
        elif t.startswith("Penalty missed"):
            out = "missed"
        else:
            out = m.group(2)
        a = re.search(r"Assisted by ([^.]+?)(?: with| following|\.|$)", t)
        f = features(t)
        if t.startswith("Penalty"):
            f["zone"] = "pen"
        shots.append({"minute": mn, "clock": clock, "period": per, "side": sd, "player": player, "assist": a.group(1).strip() if a else None, "outcome": out,
                      "woodwork": int(bool(re.search(r"hits the (left |right )?(post|bar)|crossbar", t))), "text": t, **f})
    return shots, ogs


ZONES = ["vcr", "six", "centre", "side", "angle", "outside", "long", "unknown"]
FLAGS = ["header", "freekick", "corner", "setpiece", "fastbreak", "through", "cross", "assisted"]
# ESPN writes "from a corner / set piece / fast break / free kick" only when the shot was a goal or a miss, never when it
# was saved or blocked, so those words partly give away the outcome. They are kept for descriptions but left out of the model.
MODEL_FLAGS = ["header", "through", "cross", "assisted"]


def row(s):
    """design vector (no intercept): zone one-hot (centre is the base), flags, header x zone interactions."""
    v = [1.0 if s["zone"] == z else 0.0 for z in ZONES if z != "centre"]
    v += [float(s[f]) for f in MODEL_FLAGS]
    v += [float(s["header"]) * (1.0 if s["zone"] == z else 0.0) for z in ("vcr", "six", "outside")]
    return v


_model = None


def load():
    global _model
    if _model is None and MODEL.exists():
        _model = json.loads(MODEL.read_text())
    return _model


def xg_on_target(s, m=None) -> float:
    """Chance an ON-TARGET shot like this goes in: what an average goalkeeper concedes from it."""
    m = m or load()
    if s["zone"] == "pen":
        return m.get("pen_ot", 0.8)
    z = m["ot_b0"] + sum(c * x for c, x in zip(m["ot_coef"], row(s)))
    return 1 / (1 + math.exp(-z))


def xg(s, m=None) -> float:
    m = m or load()
    if s["zone"] == "pen":
        return m["pen"]
    z = m["b0"] + sum(c * x for c, x in zip(m["coef"], row(s)))
    return 1 / (1 + math.exp(-z))


# ---------------------------------------------------------------- fitting (offline)
def collect(cache="data/cache/espn"):
    """Every saved football match summary with commentary -> list of (date, match_id, shots, own goals, home goals, away goals)."""
    out = []
    for f in glob.glob(f"{cache}/*.json"):
        try:
            d = json.loads(Path(f).read_text())
        except (ValueError, OSError):
            continue
        if not d.get("commentary") or not d.get("rosters"):
            continue
        comp = d.get("header", {}).get("competitions", [{}])[0]
        if comp.get("status", {}).get("type", {}).get("state") != "post":
            continue
        sc = {c.get("homeAway"): int(c.get("score") or 0) for c in comp.get("competitors", []) if str(c.get("score", "")).isdigit()}
        sh, og = parse_shots(d)
        out.append({"date": comp.get("date", "")[:10], "id": comp.get("id") or d["header"].get("id"), "shots": sh, "og": og,
                    "hs": sc.get("home"), "as": sc.get("away")})
    return out


def fit(matches, cut="2026-08-01"):
    import numpy as np
    from sklearn.linear_model import LogisticRegression
    tr = [s for m in matches if m["date"] < cut for s in m["shots"] if s["zone"] != "pen"]
    te = [s for m in matches if m["date"] >= cut for s in m["shots"] if s["zone"] != "pen"]
    X = lambda S: np.array([row(s) for s in S]); y = lambda S: np.array([s["outcome"] == "goal" for s in S], int)
    lr = LogisticRegression(C=10, max_iter=2000).fit(X(tr), y(tr))
    pens = [s for m in matches for s in m["shots"] if s["zone"] == "pen"]
    pen = sum(s["outcome"] == "goal" for s in pens) / max(len(pens), 1)
    ot = [s for s in tr if s["outcome"] in ("goal", "saved")]
    lo = LogisticRegression(C=10, max_iter=2000).fit(X(ot), y(ot))
    pot = [s for s in pens if s["outcome"] in ("goal", "saved")]
    m = {"b0": float(lr.intercept_[0]), "coef": [float(c) for c in lr.coef_[0]], "pen": round(pen, 3),
         "ot_b0": float(lo.intercept_[0]), "ot_coef": [float(c) for c in lo.coef_[0]],
         "pen_ot": round(sum(s["outcome"] == "goal" for s in pot) / max(len(pot), 1), 3)}
    return m, tr, te, pens


def main():
    if len(sys.argv) > 1 and sys.argv[1] == "fit":
        import numpy as np
        ms = collect()
        m, tr, te, pens = fit(ms)
        L = lambda p, y: -float(np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))
        yte = np.array([s["outcome"] == "goal" for s in te]); pte = np.array([xg(s, m) for s in te])
        base = yte.mean()
        print(f"matches {len(ms)}, shots train {len(tr)}, test {len(te)}, penalties {len(pens)} (scored {m['pen']:.0%})")
        ot = [s for s in te if s["outcome"] in ("goal", "saved")]
        print(f"on-target test: goals {sum(s['outcome']=='goal' for s in ot)} expected {sum(xg_on_target(s, m) for s in ot):.0f} of {len(ot)}")
        print(f"test log-loss {L(pte, yte):.4f} vs one rate for every shot {L(np.full(len(te), np.mean([s['outcome']=='goal' for s in tr])), yte):.4f}; goals {yte.sum()} expected {pte.sum():.0f}")
        # final model on everything
        m2, *_ = fit(ms, cut="9999")
        m2["fitted_on"] = {"matches": len(ms), "shots": len(tr) + len(te)}
        MODEL.write_text(json.dumps(m2, indent=1))
        print("saved", MODEL)


if __name__ == "__main__":
    main()
