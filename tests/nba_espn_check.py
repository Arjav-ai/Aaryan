"""Checks for the ESPN NBA download (nba_espn_ingest). Run: PYTHONPATH=src python3 tests/nba_espn_check.py
Uses a saved real box score (MIA at PHI, 25 Nov 2026) and an in-memory database; no network."""
import json
import sqlite3
import sys

from betsuggester.bbr import unmangle
from betsuggester import nba_espn_ingest as E

R = []
def ok(name, cond, extra=""):
    R.append(cond); print(("PASS " if cond else "FAIL ") + name + (f"  [{extra}]" if extra and not cond else ""))

ok("garbled names are repaired", unmangle("Nikola JokiÄ\x87") == "Nikola Jokić" and unmangle("Alperen Å\x9eengÃ¼n") == "Alperen Şengün")
ok("correct names are left alone", unmangle("José Alvarado") == "José Alvarado" and unmangle("LeBron James") == "LeBron James")
ok("norm ignores accents, dots, suffixes", E.norm("Nikola Jokić") == E.norm("Nikola Jokic") == "nikola jokic" and E.norm("Jaren Jackson Jr.") == "jaren jackson"
   and E.norm("Ronald Holland II") == "ronald holland")
ok("ESPN team codes become Basketball-Reference codes", [E.code(x) for x in ("BKN", "GS", "UTAH", "WSH", "PHI")] == ["BRK", "GSW", "UTA", "WAS", "PHI"])

db = sqlite3.connect(":memory:")
db.executescript("""CREATE TABLE games (game_id TEXT, date TEXT, season INT, away_team TEXT, home_team TEXT, away_pts INT, home_pts INT);
CREATE TABLE player_games (game_id TEXT, team TEXT, is_home INT, player TEXT, minutes REAL, pts INT, reb INT, ast INT, fg3 INT, stl INT, blk INT, tov INT);
INSERT INTO games VALUES ('g1','2026-11-01',2027,'A','Detroit Pistons',1,2), ('g2','2026-11-02',2027,'A','Denver Nuggets',1,2), ('g3','2026-11-03',2027,'B','Miami Heat',1,2);
INSERT INTO player_games VALUES ('g1','DET',1,'Ron Holland',20,1,1,1,0,0,0,0), ('g2','DEN',1,'Nikola Jokić',30,1,1,1,0,0,0,0),
  ('g1','DET',1,'Rob Hollins',10,1,1,1,0,0,0,0), ('g3','MIA',1,'Rex Hall',10,1,1,1,0,0,0,0), ('g3','MIA',1,'Ray Hall',10,1,1,1,0,0,0,0);""")
r = E.resolver(db)
ok("exact match after removing accents", r("Nikola Jokic", "DEN") == "Nikola Jokić")
ok("nickname: same team, surname and first initial", r("Ronald Holland II", "DET") == "Ron Holland")
ok("no guess when two teammates fit", r("Roy Hall", "MIA") == "Roy Hall")
ok("no cross-team guess", r("Ronald Holland II", "BOS") == "Ronald Holland II")
ok("a new player keeps ESPN's name", r("Some Rookie", "DET") == "Some Rookie")

s = json.load(open("tests/fixtures/nba_espn_summary.json"))
rows = E.parse_box(s, "E1", "PHI", lambda n, t: n)
raw = {}
for tm in s["boxscore"]["players"]:
    b = tm["statistics"][0]
    for a in b["athletes"]:
        raw[a["athlete"]["displayName"]] = (tm["team"]["abbreviation"], a)
played = [n for n, (_, a) in raw.items() if not a.get("didNotPlay") and a.get("stats") and float(a["stats"][0] or 0) > 0]
ok("one row per player who played, did-not-play left out", sorted(x["player"] for x in rows) == sorted(played), f"{len(rows)} vs {len(played)}")
x = next(x for x in rows if x["player"] == "Giannis Antetokounmpo")
ok("stats read from the right columns (36 min, 32 pts, 14 reb, 4 ast, 0 threes, 5 tov, 2 stl, 1 blk)",
   (x["minutes"], x["pts"], x["reb"], x["ast"], x["fg3"], x["tov"], x["stl"], x["blk"]) == (36.0, 32, 14, 4, 0, 5, 2, 1), str(x))
ok("home flag and team code", x["team"] == "MIA" and x["is_home"] == 0 and all(y["is_home"] == (y["team"] == "PHI") for y in rows))
ok("team points add up to the final score (111-104)", sum(y["pts"] for y in rows if y["team"] == "PHI") == 111 and sum(y["pts"] for y in rows if y["team"] == "MIA") == 104)
ok("position read from ESPN (Giannis = forward)", x["_pos"] == 1)

print(f"{sum(R)} passed, {len(R) - sum(R)} failed"); sys.exit(0 if all(R) else 1)
