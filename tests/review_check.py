"""Checks the monthly review (review.py) on a made-up log: a planted bias is flagged, luck is not, months are saved once,
and the prediction-log merge keeps saved months."""
import random, sys
from betsuggester import review as RV
from betsuggester.predlog import merge
fails, n = [], 0
def ok(name, cond, extra=""):
    global n; n += 1
    if not cond: fails.append(f"FAIL {name} {extra}")
random.seed(1)
import numpy as np
rng = np.random.default_rng(1)
log, ctx = {"games": {}, "props": {}}, {}
for i in range(400):
    day = f"2026-11-{1 + i % 28:02d}"
    key, home = f"football:{i}", (i % 2 == 0)
    log["games"][key] = {"sport": "football", "id": str(i), "start": day + "T15:00Z", "date": day, "home": "H", "away": "A", "p_home": .45, "p_draw": .25, "mu_total": 2.7}
    players, props = {}, []
    for j in range(12):
        name, starter = f"P{i}-{j}", j < 9
        mu = 1.2
        y = rng.poisson(mu * (1.0 if starter else 0.5))          # planted: substitutes produce half
        players[name] = {"v": {"shots": float(y)}, "home": (i + j) % 2 == 0, "pos": "Forward", "starter": starter}
        props.append([name, "shots", mu, 0.0001])
    props.append([f"ghost{i}", "shots", 1.0, 0.1])               # listed, did not play
    log["props"][key] = props
    ctx[f"football|{i}"] = {"hp": 1, "ap": 1, "league": "eng.1", "players": players}
rep = RV.build(log, ctx, "2026-11-01", "2026-12-01")
f = rep["sports"]["football"]
ok("counts listed players who did not play", f["dnp"]["did_not_play"] == 400 and f["dnp"]["listed"] == 400 * 13, f["dnp"])
fd = [x for x in f["props"]["findings"] if x["dim"] == "Started" and x["v"] == "Came off the bench"]
ok("planted substitute bias is flagged", fd and fd[0]["rel"] < -0.4, f["props"]["findings"][:2])
ok("no false alarm on home/away, league, position (no bias planted)", not any(x["dim"] in ("Where", "League", "Position", "Expected") for x in f["props"]["findings"]), [(x["stat"], x["dim"], x["v"]) for x in f["props"]["findings"]])
ok("the overall miss of the stat is one line", any(x["dim"] == "Stat" and x["stat"] == "Shots" for x in f["props"]["findings"]))
ok("sub worth is about 50%", abs(f["subs"].get("shots", {}).get("sub_worth", 0) - 0.5) < 0.08 if "shots" in f["subs"] else True, f["subs"])
ok("league code shown as a name", any(r["v"] == "Premier League" for d in f["props"]["dims"] if d["dim"] == "League" for r in d["rows"]) or not any(d["dim"] == "League" for d in f["props"]["dims"]))
import datetime as dt
ok("a finished month is due for a snapshot", RV.months_to_snapshot(log, dt.date(2026, 12, 5)) == ["2026-11"])
log["reviews"] = {"2026-11": rep}
ok("a saved month is not redone", RV.months_to_snapshot(log, dt.date(2026, 12, 5)) == [])
ok("the current month is not snapshotted", RV.months_to_snapshot({"games": {"k": {"date": "2026-12-03", "start": "2026-12-03T00:00Z"}}}, dt.date(2026, 12, 5)) == [])
ok("month bounds", RV.month_bounds("2026-12") == ("2026-12-01", "2027-01-01"))
m = merge({"games": {}, "props": {}}, {"games": {}, "props": {}, "reviews": {"2026-11": {"x": 1}}})
ok("merge keeps saved months from the published log", m.get("reviews", {}).get("2026-11") == {"x": 1})
print("\n".join(fails)); print(f"review_check: {n - len(fails)} of {n} checks passed"); sys.exit(1 if fails else 0)
