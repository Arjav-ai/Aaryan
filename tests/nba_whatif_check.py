"""Checks the per-player what-if effects the daily update saves for the page's line-up check (nba_lineup.game "whatif")."""
import json, sys
d = json.load(open("data/predictions.json"))
fails, n = [], 0
def ok(name, cond, extra=""):
    global n
    n += 1
    if not cond: fails.append(f"FAIL {name} {extra}")
games = [g for g in d["games"] if g.get("nba")]
ok("every NBA game has a whatif table", all(isinstance(g["nba"].get("whatif"), dict) for g in games))
for g in games:
    team = {p["name"]: p["home"] for p in d["players"] if p["game"] == g["id"]}
    for name, e in g["nba"]["whatif"].items():
        for k, v in e.items():
            ok("shape", k in ("sit", "play") and len(v) == 2 and all(isinstance(x, (int, float)) for x in v), f"{name} {e}")
            if name in team:
                own = v[0] if team[name] else -v[0]
                ok("a player sitting never helps his team / playing never hurts", (own <= 0) if k == "sit" else (own >= 0), f"{g['id']} {name} {k} {v}")
            ok("effects are in a sane range", abs(v[0]) <= 12 and abs(v[1]) <= 15, f"{name} {v}")
matched = sum(1 for g in games for p in d["players"] if p["game"] == g["id"] and p["name"] in g["nba"]["whatif"])
total = sum(1 for g in games for p in d["players"] if p["game"] == g["id"])
ok("most prop players have a what-if entry", total == 0 or matched / total >= 0.9, f"{matched}/{total}")
print("\n".join(fails)); print(f"nba_whatif_check: {n - len(fails)} of {n} checks passed"); sys.exit(1 if fails else 0)
