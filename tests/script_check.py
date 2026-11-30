"""Check that anytime-touchdown chances really are scaled by the team's bookmaker-implied points.
Run: PYTHONPATH=src python3 tests/script_check.py (after a refresh)"""
import json
import pandas as pd
from betsuggester import us_model as M

bad = 0
for lg in ("nfl", "cfb"):
    d = json.load(open(f"data/predictions_{lg}.json"))
    g, p = M.load(lg); pj = M.Projector(g, p, league=lg)
    lgi = float((g.dropna(subset=["spread", "total"]).total / 2).mean())
    asof = pd.Timestamp(pd.Timestamp.now("UTC").date())
    names = {n: i for i, n in p.drop_duplicates("player_id", keep="last").set_index("player_id")["player"].items()}   # name -> player id
    checked = 0
    for game in d["games"]:
        b = game.get("book")
        if not (b and b.get("spread") and b.get("total")):
            continue
        h, tot = b["spread"]["line"], b["total"]["line"]
        impl = {game["home"]: tot / 2 - h / 2, game["away"]: tot / 2 + h / 2}
        for pl in [x for x in d["players"] if x["game"] == game["id"] and "td" in x["stats"]][:4]:
            pid = names.get(pl["name"]); team = [t for t in (game["home_id"], game["away_id"])]
            tid, oid = (game["home_id"], game["away_id"]) if pl["team"] == game["home"] else (game["away_id"], game["home_id"])
            res = pj.project(pid, "td", tid, oid, asof)
            if not res:
                continue
            want = res[0] * (impl[pl["team"]] / lgi); got = pl["stats"]["td"]["mu"]; ok = abs(want - got) <= max(0.006, 0.04 * want)   # the line can move a little between predicting and attaching prices
            bad += not ok; checked += 1
            print("PASS" if ok else "FAIL", lg, pl["name"], f"td mu {got} vs expected {want:.3f}")
    print(lg, "checked", checked)
    if checked == 0: bad += 1; print("FAIL no player checked for", lg)
print("all passed" if not bad else f"{bad} failed"); raise SystemExit(1 if bad else 0)
