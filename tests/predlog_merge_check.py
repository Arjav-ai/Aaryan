"""predlog.merge: the log kept on the published page and the repository copy are combined without losing games.
Run: PYTHONPATH=src python3 tests/predlog_merge_check.py"""
import sys
from betsuggester.predlog import merge
R = []
def ok(n, c): R.append(c); print(("PASS " if c else "FAIL ") + n)
a = {"games": {"nba:1": {"start": "x", "at": "2026-11-30T10:00:00"}, "nba:2": {"start": "y"}}, "props": {"nba:1": [["A", "pts", 10, .1]], "nba:2": [["B", "pts", 5, .1]]}}
b = {"games": {"nba:1": {"start": "x", "at": "2026-11-30T12:00:00"}, "nba:3": {"start": "z", "at": "2026-11-30T12:00:00"}}, "props": {"nba:1": [["A", "pts", 11, .1]], "nba:3": [["C", "reb", 4, .1]]}}
m = merge(a, b)
ok("games from both copies are kept", set(m["games"]) == {"nba:1", "nba:2", "nba:3"})
ok("for a game in both, the later save wins, props included", m["games"]["nba:1"]["at"].endswith("12:00:00") and m["props"]["nba:1"][0][2] == 11)
ok("an older save never replaces a newer one", merge(b, a)["props"]["nba:1"][0][2] == 11)
ok("entries without a time (older format) lose to timed ones", merge({"games": {"g": {}}, "props": {"g": [1]}}, {"games": {"g": {"at": "t"}}, "props": {"g": [2]}})["props"]["g"] == [2])
ok("the inputs are not changed", set(a["games"]) == {"nba:1", "nba:2"})
print(f"{sum(R)} passed, {len(R)-sum(R)} failed"); sys.exit(0 if all(R) else 1)
