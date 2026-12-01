"""Checks for the cup support (soccer_ingest / soccer_model). Run: PYTHONPATH=src python3 tests/cups_check.py  (no network)"""
import sys
import numpy as np
import pandas as pd
from betsuggester.soccer_ingest import is_neutral, parse_match, regulation_score
from betsuggester.soccer_model import TeamModel, outcome_probs, pool_lower

R = []
def ok(n, c, x=""): R.append(bool(c)); print(("PASS " if c else "FAIL ") + n + (f"  [{x}]" if x and not c else ""))

g = lambda minute, team, **k: {"scoringPlay": True, "clock": {"displayValue": minute}, "team": {"id": team}, **k}
comp = {"details": [g("46'", "A"), g("62'", "B"), g("90'+4'", "B"), g("114'", "B"), {"scoringPlay": False, "clock": {"displayValue": "100'"}}]}
ok("extra-time goals are taken off: 1-3 after 120 min was 1-2 after 90", regulation_score(comp, 1, 3, "A", "B") == (1, 2))
ok("stoppage time (90'+4') counts as normal time", regulation_score({"details": [g("90'+4'", "B")]}, 0, 1, "A", "B") == (0, 1))
ok("penalty shoot-out kicks are ignored", regulation_score({"details": [g("120'", "A", shootout=True)]}, 1, 1, "A", "B") == (1, 1))
ok("own goal in extra time: unknown, so None", regulation_score({"details": [g("105'", "A", ownGoal=True)]}, 1, 0, "A", "B") is None)
ok("goal without a minute: None", regulation_score({"details": [{"scoringPlay": True, "clock": {}, "team": {"id": "A"}}]}, 1, 0, "A", "B") is None)

def ev(status, slug="round-of-32", hs="2", as_="1", details=()):
    return {"id": "9", "date": "2026-12-01T19:00Z", "season": {"year": 2027, "slug": slug},
            "status": {"type": {"completed": True, "name": status}},
            "competitions": [{"details": list(details), "competitors": [
                {"homeAway": "home", "score": hs, "team": {"id": "A", "displayName": "Home FC"}},
                {"homeAway": "away", "score": as_, "team": {"id": "B", "displayName": "Away FC"}}]}]}
m = parse_match(ev("STATUS_FINAL_AET", details=[g("10'", "A"), g("80'", "B"), g("110'", "A")]), "eng.fa")
ok("a tie won in extra time is saved with its 90-minute score (1-1) and marked aet", m and (m["home_goals"], m["away_goals"], m["extra"]) == (1, 1, "aet"), str(m))
m2 = parse_match(ev("STATUS_FULL_TIME"), "eng.1")
ok("a normal match keeps its score, extra empty, not neutral", m2 and (m2["home_goals"], m2["away_goals"], m2["extra"], m2["neutral"]) == (2, 1, None, 0))
ok("neutral ground: super cups, finals, FA Cup semi-finals", is_neutral(ev("x"), "esp.super_cup") and is_neutral(ev("x", "final"), "ger.dfb_pokal")
   and is_neutral(ev("x", "semifinals"), "eng.fa") and not is_neutral(ev("x", "semifinals"), "esp.copa_del_rey") and not is_neutral(ev("x"), "eng.1"))

# pooling: a team seen only in cup ties becomes its country's lower-league side; a league team keeps its own rating
df = pd.DataFrame([{"league": "eng.1", "home_id": "T1", "away_id": "T2"}, {"league": "eng.fa", "home_id": "AMATEUR", "away_id": "T1"},
                   {"league": "esp.copa_del_rey", "home_id": "T2", "away_id": "NOBODY"}])
p = pool_lower(df)
ok("cup-only teams pooled per country, league teams untouched", list(p.home_id) == ["T1", "LOW:eng", "T2"] and list(p.away_id) == ["T2", "T1", "LOW:esp"])

# synthetic world: division 1 clearly stronger than division 2; lower-league sides weaker still
rng = np.random.default_rng(3); rows = []; d0 = pd.Timestamp("2026-08-01")
top, sec = [f"A{i}" for i in range(8)], [f"B{i}" for i in range(8)]
def play(h, a, lh, la, lg, day, neutral=0):
    rows.append({"match_id": str(len(rows)), "league": lg, "season": 2027, "date": d0 + pd.Timedelta(days=day), "home_id": h, "away_id": a,
                 "home_goals": rng.poisson(lh), "away_goals": rng.poisson(la), "neutral": neutral})
for day in range(0, 120, 3):
    for i in range(0, 8, 2):
        play(top[(i + day) % 8], top[(i + 1 + day) % 8], 1.5, 1.2, "eng.1", day)
        play(sec[(i + day) % 8], sec[(i + 1 + day) % 8], 1.5, 1.2, "eng.2", day)
for k in range(60):
    play(sec[k % 8], top[k % 8], 0.8, 1.9, "eng.fa", 2 * k)          # top-flight sides beat second-division sides in the cup
    play(f"AM{k}", sec[k % 8], 0.6, 2.0, "eng.fa", 2 * k)            # amateurs lose to second-division sides
tm = TeamModel().fit(pd.DataFrame(rows), asof=d0 + pd.Timedelta(days=130))
h, a = tm.expected_goals("A0", "B0")
ok("division levels learned: a top-flight side is favoured over a second-division side at a neutral level", h > a * 1.3, f"{h:.2f} v {a:.2f}")
hl, al = tm.expected_goals("NEWCLUB", "B1", country="eng")
ok("an unknown cup side is rated as a lower-league side, weaker than the second division", al > hl * 1.5, f"{hl:.2f} v {al:.2f}")
hn, an = tm.expected_goals("A0", "A1", neutral=True); hh, ah = tm.expected_goals("A0", "A1")
ok("neutral ground removes the home advantage", hn < hh and abs(an - ah) < 1e-9)
o = outcome_probs(tm.score_matrix("A0", "B0"))
ok("score grid gives win/draw/loss summing to 1", abs(sum(o.values()) - 1) < 1e-9)
print(f"{sum(R)} passed, {len(R) - sum(R)} failed"); sys.exit(0 if all(R) else 1)
