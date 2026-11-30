"""Daily NBA download from ESPN (fast, no rate limit) into the same tables Basketball-Reference filled.

Basketball-Reference allows one page every ~3.5 s and blocks heavy use (403), which made the daily refresh slow and
sometimes failed it. Older seasons stay as they came from Basketball-Reference; new games come from here, stored in
Basketball-Reference's conventions so the model sees one continuous history:
  - team codes (BRK, CHO, GSW, NOP, NYK, PHO, SAS, UTA, WAS) and full team names as already in the database
  - player names: an ESPN name is matched to the name already in the database when they agree after removing
    accents, punctuation and suffixes (Jokic = Jokić); new players keep ESPN's spelling
  - a game already saved from Basketball-Reference (same date and home team) is skipped
Game ids are "E" + ESPN's id. Minutes are whole minutes (Basketball-Reference had seconds).

Usage: python -m betsuggester.nba_espn_ingest [YYYY-MM-DD start]   (default: 3 days before the last saved game)
"""
import datetime as dt
import json
import re
import sys
import unicodedata
from concurrent.futures import ThreadPoolExecutor

from . import espn
from .bbr import unmangle
from .db import connect

PATH = "basketball/nba"
ESPN_TO_BBR = {"BKN": "BRK", "CHA": "CHO", "GS": "GSW", "NO": "NOP", "NY": "NYK", "PHX": "PHO", "SA": "SAS",
               "UTAH": "UTA", "WSH": "WAS"}
SEASON_TYPES = (2, 3, 5)   # regular season, play-offs, play-in (not pre-season, not the All-Star game)


def norm(name: str) -> str:
    s = unicodedata.normalize("NFKD", unmangle(name)).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[.'`]", "", s).replace("-", " ")
    s = re.sub(r"\s+(jr|sr|ii|iii|iv|v)$", "", s.strip())
    return re.sub(r"\s+", " ", s)


def code(abbr: str) -> str:
    return ESPN_TO_BBR.get(abbr, abbr)


def resolver(conn):
    """ESPN name -> name already in the database. Exact match after norm(); otherwise the same team's recent player with the
    same surname and first initial ('Ronald Holland II' = 'Ron Holland'), only when exactly one fits. Else ESPN's name."""
    names, recent = {}, {}
    for p, team, d in conn.execute("SELECT p.player, p.team, g.date FROM player_games p JOIN games g USING (game_id) ORDER BY g.date"):
        names[norm(p)] = p
        recent.setdefault(team, {})[p] = d
    def short(n):
        w = norm(n).split()
        return (w[0][:1], w[-1]) if w else ("", "")
    def resolve(raw, team):
        n = names.get(norm(raw))
        if n:
            return n
        cands = [p for p in recent.get(team, {}) if short(p) == short(raw)]
        return cands[0] if len(cands) == 1 else raw
    return resolve


def parse_box(summary: dict, game_id: str, home_code: str, resolve) -> list[dict]:
    rows = []
    for tm in summary.get("boxscore", {}).get("players", []):
        c = code(tm["team"]["abbreviation"])
        for block in tm.get("statistics", [])[:1]:
            keys = block["keys"]
            for a in block.get("athletes", []):
                if a.get("didNotPlay") or not a.get("stats"):
                    continue
                v = dict(zip(keys, a["stats"]))
                try:
                    minutes = float(v.get("minutes") or 0)
                except ValueError:
                    continue
                if minutes <= 0:
                    continue
                n = lambda k: int(str(v.get(k, "0")).split("-")[0] or 0)
                raw = a["athlete"]["displayName"]
                ab = ((a["athlete"].get("position") or {}).get("abbreviation") or "").upper()
                pos = {"PG": 0, "SG": 0, "G": 0, "SF": 1, "PF": 1, "F": 1, "C": 2}.get(ab.split("-")[0])
                rows.append({"game_id": game_id, "team": c, "is_home": int(c == home_code), "player": resolve(raw, c),
                             "minutes": minutes, "pts": n("points"), "reb": n("rebounds"), "ast": n("assists"),
                             "fg3": n("threePointFieldGoalsMade-threePointFieldGoalsAttempted"),
                             "stl": n("steals"), "blk": n("blocks"), "tov": n("turnovers"), "_pos": pos})
    return rows


def repair_names(conn) -> int:
    """One-off (safe to repeat): names saved garbled by the old Basketball-Reference download are written correctly."""
    bad = [(unmangle(p), p) for (p,) in conn.execute("SELECT DISTINCT player FROM player_games") if unmangle(p) != p]
    with conn:
        conn.executemany("UPDATE player_games SET player=? WHERE player=?", bad)
    return len(bad)


def ingest(start: dt.date | None = None, end: dt.date | None = None, conn=None) -> int:
    conn = conn or connect()
    fixed = repair_names(conn)
    if fixed:
        print(f"repaired {fixed} garbled player names")
    last = conn.execute("SELECT MAX(date) FROM games").fetchone()[0]
    start = start or (dt.date.fromisoformat(last) - dt.timedelta(days=3) if last else dt.date.today() - dt.timedelta(days=30))
    end = end or dt.date.today()
    have = {(d, h) for d, h in conn.execute("SELECT date, home_team FROM games")}
    have_ids = {r[0] for r in conn.execute("SELECT game_id FROM games")}
    resolve = resolver(conn)
    # code -> full team name as the database writes it
    full = {c: n for c, n in conn.execute(
        "SELECT p.team, g.home_team FROM player_games p JOIN games g USING (game_id) WHERE p.is_home=1 GROUP BY p.team")}
    todo, day = [], start
    while day <= end:
        sb = espn.get(PATH + "/scoreboard", ttl=0 if day >= dt.date.today() - dt.timedelta(days=2) else None,
                      pace=False, dates=day.strftime("%Y%m%d"), limit=100)
        for ev in sb.get("events", []):
            comp = ev["competitions"][0]
            if not comp["status"]["type"].get("completed") or (ev.get("season") or {}).get("type") not in SEASON_TYPES:
                continue
            side = {x["homeAway"]: x for x in comp["competitors"]}
            hc, ac = code(side["home"]["team"]["abbreviation"]), code(side["away"]["team"]["abbreviation"])
            home_full, away_full = full.get(hc, side["home"]["team"]["displayName"]), full.get(ac, side["away"]["team"]["displayName"])
            gid = "E" + str(ev["id"])
            if gid in have_ids or (day.isoformat(), home_full) in have:
                continue
            todo.append((gid, str(ev["id"]), day, ev["season"]["year"], hc, home_full, away_full,
                         int(side["home"]["score"]), int(side["away"]["score"])))
        day += dt.timedelta(days=1)
    with ThreadPoolExecutor(6) as pool:
        sums = list(pool.map(lambda t: espn.get(PATH + "/summary", pace=False, event=t[1]), todo))
    from .features import POS_FILE, positions
    pos = dict(positions()); pos_added = 0
    saved = 0
    for t, s in zip(todo, sums):
        gid, _, day, season, hc, home_full, away_full, hp, ap = t
        rows = parse_box(s, gid, hc, resolve)
        if len({r["team"] for r in rows}) < 2:
            print(f"{day} {away_full} @ {home_full}: box score incomplete, skipped (next run retries)")
            continue
        for r in rows:
            p = r.pop("_pos")
            if r["player"] not in pos and p is not None:   # a player new to the position list: take ESPN's position
                pos[r["player"]] = p; pos_added += 1
        with conn:
            conn.execute("INSERT INTO games VALUES (?,?,?,?,?,?,?)", (gid, day.isoformat(), season, away_full, home_full, ap, hp))
            conn.executemany("INSERT OR REPLACE INTO player_games VALUES "
                             "(:game_id,:team,:is_home,:player,:minutes,:pts,:reb,:ast,:fg3,:stl,:blk,:tov)", rows)
        saved += 1
    if pos_added:
        POS_FILE.write_text(json.dumps(pos, ensure_ascii=False, sort_keys=True, indent=0))
    print(f"NBA (ESPN): {saved} new games saved, {start} to {end}." + (f" {pos_added} new players added to the position list." if pos_added else ""))
    return saved


if __name__ == "__main__":
    ingest(dt.date.fromisoformat(sys.argv[1]) if len(sys.argv) > 1 else None)
