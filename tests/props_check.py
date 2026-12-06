"""Sanity checks on the extra props in the prediction files (each stat has its own model, so combined stats should roughly equal
the sum of their parts). Run after a refresh: PYTHONPATH=src python3 tests/props_check.py"""
import json
from collections import Counter

bad = 0
def check(name, ok, detail=""):
    global bad
    bad += not ok
    print("PASS" if ok else "FAIL", name, detail)

d = json.load(open("data/predictions.json"))
check("NBA lists 11 stats", len(d["stats"]) == 11 and all(s in d["labels"] for s in d["stats"]), ",".join(d["stats"]))
for combo, parts in (("pra", ("pts", "reb", "ast")), ("pr", ("pts", "reb")), ("pa", ("pts", "ast")), ("ra", ("reb", "ast"))):
    rel = [abs(p["stats"][combo]["mu"] - sum(p["stats"][s]["mu"] for s in parts)) / max(p["stats"][combo]["mu"], 0.5) for p in d["players"]]
    within = sum(r < 0.15 for r in rel) / len(rel)
    check(f"NBA {combo} is within 15% of the sum of its parts for 95%+ of players", within >= 0.95, f"{within:.1%}")
check("NBA steals / blocks / turnovers are positive and small", all(0 < p["stats"][s]["mu"] < 5 for p in d["players"] for s in ("stl", "blk", "tov")))
check("NBA every stat has last-5 games", all(len(v["last5"]) >= 1 for p in d["players"] for v in p["stats"].values()))

s = json.load(open("data/predictions_soccer.json"))
check("football offers the 9 stats", len(s["stats"]) == 9, ",".join(s["stats"]))
diff = [abs(p["stats"]["ga"]["mu"] - p["stats"]["goals"]["mu"] - p["stats"]["assists"]["mu"]) for p in s["players"] if all(k in p["stats"] for k in ("ga", "goals", "assists"))]
# goals+assists has its own model, so it only roughly equals the sum of the two (85%: 88-95% seen across refreshes)
check("football goals + assists is within 0.06 of goals plus assists for 85%+ of players", sum(x < 0.06 for x in diff) / len(diff) >= 0.85, f"{sum(x < 0.06 for x in diff) / len(diff):.1%}, mean gap {sum(diff) / len(diff):.3f}")
sv = [p for p in s["players"] if "saves" in p["stats"]]
per_team = Counter((p["game"], p["team"]) for p in sv)
# a top side's keeper against a lower-league cup opponent can expect under 1 save; under 0.3 would mean an outfield player
check("saves are offered to one goalkeeper per team (the latest starter), each with 0.3+ expected saves", sv and max(per_team.values()) <= 1 and all(p["stats"]["saves"]["mu"] >= 0.3 for p in sv), f"{len(sv)} players, max {max(per_team.values()) if per_team else 0} per team")
check("football outfield players have no saves row", all("saves" not in p["stats"] for p in s["players"] if "shots" in p["stats"] and p["stats"]["shots"]["mu"] > 1.2))

for lg in ("nfl", "cfb"):
    u = json.load(open(f"data/predictions_{lg}.json"))
    check(f"{lg}: stats are the 9 expected, no interceptions", set(u["stats"]) == {"pass_yds", "pass_td", "pass_att", "rush_yds", "rush_att", "rec_yds", "rec", "rr_yds", "td"})
    two = [p for p in u["players"] if "rush_yds" in p["stats"] and "rec_yds" in p["stats"] and "rr_yds" in p["stats"]]
    rel = [abs(p["stats"]["rr_yds"]["mu"] - p["stats"]["rush_yds"]["mu"] - p["stats"]["rec_yds"]["mu"]) / max(p["stats"]["rr_yds"]["mu"], 5) for p in two]
    check(f"{lg}: rush + receiving yards is near the sum of its parts (within 35%) for 85%+", len(two) < 10 or sum(r < 0.35 for r in rel) / len(rel) >= 0.85, f"{len(two)} players")
    tds = [p["stats"]["td"]["mu"] for p in u["players"] if "td" in p["stats"]]
    # a lead back in a high-scoring game can expect about 1.5 touchdowns (1.58 seen in college); 2.5 would mean a bug
    check(f"{lg}: anytime TD expectation between 0 and 2.5", tds and all(0 < x < 2.5 for x in tds), f"{len(tds)} players, max {max(tds):.2f}")
    qb = [p for p in u["players"] if "pass_att" in p["stats"]]
    check(f"{lg}: pass attempts only for quarterbacks who also have passing yards", all("pass_yds" in p["stats"] for p in qb))
print("all passed" if not bad else f"{bad} failed")
raise SystemExit(1 if bad else 0)
