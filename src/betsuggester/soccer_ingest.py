"""Download football (soccer) matches and player box scores from ESPN into the local database.

Usage: python -m betsuggester.soccer_ingest [first_month]     e.g. 202508 (default: last season's start)
Safe to re-run: finished matches already saved are skipped.
"""
import datetime as dt
import sys
from concurrent.futures import ThreadPoolExecutor

from . import espn
from .db import connect

LEAGUES = {"eng.1": "Premier League", "esp.1": "La Liga", "ger.1": "Bundesliga",
           "ita.1": "Serie A", "fra.1": "Ligue 1", "uefa.champions": "Champions League",
           "uefa.europa": "Europa League", "uefa.europa.conf": "Conference League",
           # domestic cups and super cups of the five countries (shown on the page, with player box scores)
           "eng.fa": "FA Cup", "eng.league_cup": "League Cup", "esp.copa_del_rey": "Copa del Rey",
           "ita.coppa_italia": "Coppa Italia", "ger.dfb_pokal": "DFB-Pokal", "fra.coupe_de_france": "Coupe de France",
           "eng.charity": "Community Shield", "esp.super_cup": "Supercopa", "ita.super_cup": "Supercoppa",
           "ger.super_cup": "DFL-Supercup", "fra.super_cup": "Trophee des Champions", "uefa.super_cup": "UEFA Super Cup",
           # Saudi Arabia (added 11 Dec 2026): league and cup; ESPN has no Saudi second division, so smaller cup clubs are pooled
           "ksa.1": "Saudi Pro League", "ksa.kings.cup": "King's Cup",
           # Turkey (added 13 Dec 2026): Super Lig only; ESPN carries no Turkish Cup
           "tur.1": "Super Lig",
           # Portugal (added 14 Dec 2026): league only on the page (the cup is ratings-only, see below)
           "por.1": "Primeira Liga"}
CUPS = {k for k in LEAGUES if not (k.endswith(".1") or k in ("uefa.champions", "uefa.europa", "uefa.europa.conf"))}
# Lower divisions: results only, never shown. They rate the lower-league sides met in the cups (a promoted team is also
# known from day one).
RATINGS_ONLY = {"eng.2": "Championship", "eng.3": "League One", "eng.4": "League Two", "esp.2": "La Liga 2",
                "ger.2": "2. Bundesliga", "ita.2": "Serie B", "fra.2": "Ligue 2",
                # Taca de Portugal: its results make the league chances slightly better, but on 51 ties with a top-flight
                # club the model was worse than plain cup averages (upsets underrated), so the cup itself is not shown
                "por.taca.portugal": "Taca de Portugal"}
EXTRA = {"STATUS_FINAL_AET": "aet", "STATUS_FINAL_PEN": "pen"}   # finished after extra time / on penalties
ESPN_PATH = "soccer/{league}"


def months(first: str):
    y, m = int(first[:4]), int(first[4:])
    today = dt.date.today()
    while (y, m) <= (today.year, today.month):
        yield f"{y}{m:02d}", (y, m) == (today.year, today.month)
        y, m = (y + 1, 1) if m == 12 else (y, m + 1)


SUPER = {"eng.charity", "esp.super_cup", "ita.super_cup", "ger.super_cup", "fra.super_cup", "uefa.super_cup"}


def is_neutral(ev: dict, league: str) -> bool:
    """ESPN does not mark neutral grounds, so: super cups, every final, and FA Cup semi-finals (Wembley)."""
    rnd = (ev.get("season") or {}).get("slug", "")
    return league in SUPER or rnd == "final" or (league == "eng.fa" and rnd == "semifinals")


def _minute(d: dict) -> int | None:
    """'114\'' -> 114, '90\'+3\'' -> 90 (stoppage time belongs to the minute it was added to)."""
    v = str((d.get("clock") or {}).get("displayValue", "")).split("'")[0].strip()
    return int(v) if v.isdigit() else None


def regulation_score(comp: dict, hg: int, ag: int, home_id: str, away_id: str):
    """Score after 90 minutes for a match that went to extra time: the final score minus the goals scored after minute 90.
    None when that cannot be worked out safely (a goal without a minute, or an own goal in extra time)."""
    for d in comp.get("details", []) or []:
        if not d.get("scoringPlay") or d.get("shootout"):
            continue
        m = _minute(d)
        if m is None:
            return None
        if m > 90:
            if d.get("ownGoal"):
                return None
            t = (d.get("team") or {}).get("id")
            if t == home_id:
                hg -= 1
            elif t == away_id:
                ag -= 1
            else:
                return None
    return (hg, ag) if hg >= 0 and ag >= 0 else None


def parse_match(ev: dict, league: str) -> dict | None:
    """Goals are the 90-minute score: what match bets settle on and what the model learns from."""
    if not ev["status"]["type"]["completed"]:
        return None
    c0 = ev["competitions"][0]
    comp = {c["homeAway"]: c for c in c0["competitors"]}
    try:
        hg, ag = int(comp["home"]["score"]), int(comp["away"]["score"])
    except (KeyError, ValueError):
        return None
    extra = EXTRA.get(ev["status"]["type"].get("name"))
    hid, aid = comp["home"]["team"]["id"], comp["away"]["team"]["id"]
    if extra:
        reg = regulation_score(c0, hg, ag, hid, aid)
        if reg is None:
            return None          # 90-minute score unknown: leave the match out rather than learn from a wrong score
        hg, ag = reg
    return {"match_id": ev["id"], "league": league, "season": ev["season"]["year"], "date": ev["date"][:10],
            "home_id": hid, "home": comp["home"]["team"]["displayName"],
            "away_id": aid, "away": comp["away"]["team"]["displayName"],
            "home_goals": hg, "away_goals": ag, "extra": extra, "neutral": int(is_neutral(ev, league))}


def ensure_columns(conn):
    """Additive change: extra time / penalties marker and neutral ground (old rows: normal time, not neutral)."""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(soccer_matches)")}
    with conn:
        if "extra" not in cols:
            conn.execute("ALTER TABLE soccer_matches ADD COLUMN extra TEXT")
        if "neutral" not in cols:
            conn.execute("ALTER TABLE soccer_matches ADD COLUMN neutral INTEGER DEFAULT 0")


def parse_players(summary: dict, match: dict) -> list[dict]:
    rows = []
    for side in summary.get("rosters", []):
        home = side["homeAway"] == "home"
        for p in side.get("roster", []):
            st = {s["name"]: s["value"] for s in p.get("stats", [])}
            if not (p.get("starter") or p.get("subbedIn") or st.get("appearances")):
                continue  # unused substitute
            rows.append({
                "match_id": match["match_id"], "league": match["league"], "date": match["date"],
                "team_id": match["home_id"] if home else match["away_id"], "team": match["home"] if home else match["away"],
                "is_home": int(home), "player_id": p["athlete"]["id"], "player": p["athlete"]["displayName"],
                "pos": (p.get("position") or {}).get("abbreviation"), "starter": int(bool(p.get("starter"))),
                "sub_in": int(bool(p.get("subbedIn"))), "sub_out": int(bool(p.get("subbedOut"))),
                "shots": int(st.get("totalShots", 0)), "sot": int(st.get("shotsOnTarget", 0)),
                "goals": int(st.get("totalGoals", 0)), "assists": int(st.get("goalAssists", 0)),
                "fouls": int(st.get("foulsCommitted", 0)), "fouled": int(st.get("foulsSuffered", 0)),
                "yellow": int(st.get("yellowCards", 0)), "saves": int(st.get("saves", 0))})
    return rows


def ingest(first_month="202508"):
    conn = connect()
    ensure_columns(conn)
    have_players = {r[0] for r in conn.execute("SELECT DISTINCT match_id FROM soccer_player_games")}
    have_matches = {r[0] for r in conn.execute("SELECT match_id FROM soccer_matches")}
    last_by = dict(conn.execute("SELECT league, MAX(date) FROM soccer_matches GROUP BY league").fetchall())
    # player rows saved from a box score taken mid-match (no substitutes yet): read again once the match is over
    recheck = {r[0] for r in conn.execute("SELECT match_id FROM soccer_player_games WHERE date >= date('now', '-10 days') "
                                          "GROUP BY match_id HAVING SUM(sub_in) = 0")}
    for league, name in {**LEAGUES, **RATINGS_ONLY}.items():
        new = 0
        # Old months cannot hold new matches: start a week before this competition's last saved match
        # (a competition with nothing saved yet starts from the caller's month).
        start = first_month
        if last_by.get(league):
            s = dt.date.fromisoformat(last_by[league]) - dt.timedelta(days=7)
            start = max(first_month, f"{s.year}{s.month:02d}")
        for month, current in months(start):
            sb = espn.get(ESPN_PATH.format(league=league) + "/scoreboard", ttl=3600 if current else None, dates=month)
            matches = []
            for ev in sb.get("events", []):
                m = parse_match(ev, league)
                if m:
                    matches.append(m)
            for m in matches:
                if m["match_id"] not in have_matches:
                    with conn:
                        conn.execute("INSERT OR REPLACE INTO soccer_matches (match_id,league,season,date,home_id,home,away_id,away,home_goals,away_goals,extra,neutral) "
                                     "VALUES (:match_id,:league,:season,:date,:home_id,:home,:away_id,:away,:home_goals,:away_goals,:extra,:neutral)", m)
                    have_matches.add(m["match_id"])
                    new += 1
            todo = [] if league in RATINGS_ONLY else [m for m in matches if m["match_id"] not in have_players or m["match_id"] in recheck]
            with ThreadPoolExecutor(8) as pool:   # 8 downloads at once; ESPN copes fine
                summaries = list(pool.map(lambda m: espn.final_summary(ESPN_PATH.format(league=league), m["match_id"]), todo))
            for m, summ in zip(todo, summaries):
                rows = parse_players(summ, m)
                with conn:
                    conn.execute("DELETE FROM soccer_player_games WHERE match_id=?", (m["match_id"],))
                    conn.executemany("INSERT OR REPLACE INTO soccer_player_games VALUES (:match_id,:league,:date,:team_id,:team,:is_home,:player_id,:player,:pos,:starter,:sub_in,:sub_out,:shots,:sot,:goals,:assists,:fouls,:fouled,:yellow,:saves)", rows)
                have_players.add(m["match_id"])
            print(f"{name} {month}: {new} new matches so far", flush=True)
    print("done")


def fix_saved(first_month="202508"):
    """One-off, safe to repeat: matches saved before 1 Dec 2026 kept the final score (extra-time goals included) and had no
    neutral-ground flag. Re-read them from the (cached) scoreboards and store the 90-minute score, extra and neutral."""
    conn = connect(); ensure_columns(conn); fixed = dropped = 0
    for league in {**LEAGUES, **RATINGS_ONLY}:
        for month, current in months(first_month):
            for ev in espn.get(ESPN_PATH.format(league=league) + "/scoreboard", ttl=3600 if current else None, dates=month).get("events", []):
                if not ev["status"]["type"].get("completed"):
                    continue
                m = parse_match(ev, league)
                with conn:
                    if m is None:      # went to extra time and the 90-minute score cannot be worked out: do not learn from it
                        dropped += conn.execute("DELETE FROM soccer_matches WHERE match_id=?", (ev["id"],)).rowcount
                        continue
                    fixed += conn.execute("UPDATE soccer_matches SET home_goals=?, away_goals=?, extra=?, neutral=? WHERE match_id=? "
                                          "AND (home_goals<>? OR away_goals<>? OR IFNULL(extra,'')<>IFNULL(?,'') OR IFNULL(neutral,0)<>?)",
                                          (m["home_goals"], m["away_goals"], m["extra"], m["neutral"], m["match_id"],
                                           m["home_goals"], m["away_goals"], m["extra"], m["neutral"])).rowcount
    print(f"saved matches corrected: {fixed}; removed (90-minute score unknown): {dropped}")


if __name__ == "__main__":
    ingest(sys.argv[1] if len(sys.argv) > 1 else "202508")
