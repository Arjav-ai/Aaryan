"""check_players: a quiet week with few games passes; too few players for the games still fails.
Run: PYTHONPATH=src python3 tests/checkoutputs_check.py"""
import sys
from betsuggester.check_outputs import check_players
P = lambda n: [{"name": f"p{i}", "stats": {"td": {"mu": 0.4, "alpha": 0.3, "avg10": 0.4}}} for i in range(n)]
G = lambda n: [{} for _ in range(n)]
R = []
def ok(name, cond): R.append(cond); print(("PASS " if cond else "FAIL ") + name)
p = []; check_players({"games": G(2), "players": P(7)}, 100, p); ok("end of season: 2 games, 7 players passes", p == [])
p = []; check_players({"games": G(2), "players": P(3)}, 100, p); ok("2 games but only 3 players fails", len(p) == 1)
p = []; check_players({"games": G(60), "players": P(90)}, 100, p); ok("a full week still needs the usual 100", len(p) == 1)
p = []; check_players({"games": G(60), "players": P(150)}, 100, p); ok("a full week with 150 players passes", p == [])
print(f"{sum(R)} passed, {len(R)-sum(R)} failed"); sys.exit(0 if all(R) else 1)
