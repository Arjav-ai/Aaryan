"""Checks for the NBA "Bet early" trial: the first flag is kept, and the scorecard marks line moves and results right.

Usage: PYTHONPATH=src python3 tests/early_check.py
"""
from betsuggester.predlog import merge
from betsuggester.scorecard import early_trial

ok = 0


def check(cond, msg):
    global ok
    assert cond, msg
    ok += 1


first = {"side": "away", "line": -7.5, "model": -1.0, "gap": 8.5, "at": "2026-12-17T01:00:00"}
a = {"games": {"nba:1": {"sport": "nba", "at": "2026-12-17T01:00:00", "early": first}}, "props": {}}
b = {"games": {"nba:1": {"sport": "nba", "at": "2026-12-17T05:00:00"}}, "props": {}}          # a later refresh, line moved: no flag
m = merge(a, b)
check(m["games"]["nba:1"]["at"] == "2026-12-17T05:00:00", "the newer entry wins")
check(m["games"]["nba:1"]["early"] == first, "but the first Bet early flag is kept")
m = merge(b, a)
check(m["games"]["nba:1"].get("early") == first, "kept whichever log comes first")
later = dict(first, line=-6.5, at="2026-12-17T05:00:00")
m = merge({"games": {"nba:1": {"sport": "nba", "at": "2026-12-17T05:00:00", "early": later}}, "props": {}}, a)
check(m["games"]["nba:1"]["early"]["line"] == -7.5, "an earlier flag beats a later one")

# scorecard: away side taken at home -7.5 (away +7.5)
def log_with(close, hp, ap, side="away", line=-7.5):
    return {"games": {"nba:1": {"sport": "nba", "date": "2026-12-17", "home": "PHI", "away": "DAL",
                                "early": {"side": side, "line": line, "close": close, "gap": 8.5}}}}
idx = lambda hp, ap: {"nba:2026-12-17|PHI": {"hp": hp, "ap": ap}}
t = early_trial(log_with(-5.5, 110, 105), idx(110, 105))
check(t["n"] == 1 and t["toward"] == 1 and t["recent"][0]["moved"] == 2.0, "line -7.5 -> -5.5 moved 2 points toward the away side")
check(t["won"] == 1, "PHI by 5 < 7.5: away +7.5 covered")
t = early_trial(log_with(-9.5, 120, 100), idx(120, 100))
check(t["against"] == 1 and t["recent"][0]["moved"] == -2.0 and t["lost"] == 1, "line moved against us and PHI won by 20")
t = early_trial(log_with(-7.5, 110, 100, side="home", line=-10.0), idx(110, 100))
check(t["push"] == 1 and t["against"] == 1, "home -10 and a 10-point win is a push; -10 -> -7.5 moved against the home side")
t = early_trial({"games": {"nba:1": {"sport": "nba", "date": "2026-12-17", "home": "PHI", "away": "DAL", "early": {"side": "home", "line": -3}}}}, {})
check(t["n"] == 0 and t["pending"] == 1, "unfinished game waits")
print(f"early_check: {ok} checks passed")
