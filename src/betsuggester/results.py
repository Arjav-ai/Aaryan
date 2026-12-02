"""Write data/results.json: final scores and player stats for games of the last 21 days, so the page can settle the bets
you track. NBA games are keyed by "date|home team code", football matches by ESPN match id.

Usage: python -m betsuggester.results
"""
import datetime as dt
import json
from pathlib import Path

import pandas as pd

from .db import connect

OUT = Path("data/results.json")
DAYS = 21


def build(days: int = DAYS) -> dict:
    conn = connect()
    since = (pd.Timestamp.today().normalize() - pd.Timedelta(days=days)).date().isoformat()
    nba = []
    games = pd.read_sql_query("""SELECT g.game_id, g.date, g.home_pts, g.away_pts, hp.team AS home, ap.team AS away FROM games g
        JOIN (SELECT DISTINCT game_id, team FROM player_games WHERE is_home = 1) hp USING (game_id)
        JOIN (SELECT DISTINCT game_id, team FROM player_games WHERE is_home = 0) ap USING (game_id) WHERE g.date >= ?""", conn, params=(since,))
    pl = pd.read_sql_query("SELECT p.game_id, p.player, p.pts, p.reb, p.ast, p.fg3, p.stl, p.blk, p.tov FROM player_games p JOIN games g USING (game_id) WHERE g.date >= ?", conn, params=(since,))
    by_game = {k: g for k, g in pl.groupby("game_id")}
    for r in games.itertuples(index=False):
        p = by_game.get(r.game_id)
        nba.append({"key": f"{r.date}|{r.home}", "date": r.date, "home": r.home, "away": r.away, "home_pts": int(r.home_pts), "away_pts": int(r.away_pts),
                    "players": {x.player: [int(x.pts), int(x.reb), int(x.ast), int(x.fg3), int(x.pts + x.reb + x.ast), int(x.pts + x.reb), int(x.pts + x.ast), int(x.reb + x.ast), int(x.stl), int(x.blk), int(x.tov)] for x in p.itertuples()} if p is not None else {}})
    fb = []
    from .soccer_ingest import RATINGS_ONLY, LEAGUES as FB_LEAGUES     # lower divisions are only for ratings: not listed
    ms = pd.read_sql_query("SELECT match_id, league, date, home_id, away_id, home, away, home_goals, away_goals, extra FROM soccer_matches WHERE date >= ?", conn, params=(since,))
    ms = ms[~ms.league.isin(RATINGS_ONLY)]
    fp = pd.read_sql_query("SELECT match_id, player, shots, sot, goals, assists FROM soccer_player_games WHERE date >= ?", conn, params=(since,))
    fby = {k: g for k, g in fp.groupby("match_id")}
    for r in ms.itertuples(index=False):
        p = fby.get(r.match_id)
        fb.append({"key": str(r.match_id), "date": r.date, "league": r.league, "league_name": FB_LEAGUES.get(r.league, r.league),
                   "home_id": str(r.home_id), "away_id": str(r.away_id), "extra": r.extra if isinstance(r.extra, str) else None, "home": r.home, "away": r.away, "home_goals": int(r.home_goals), "away_goals": int(r.away_goals),
                   "players": {x.player: [int(x.shots), int(x.sot), int(x.goals), int(x.assists)] for x in p.itertuples()} if p is not None else {}})
    out = {"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"), "days": days,
           "nba_stats": ["pts", "reb", "ast", "fg3", "pra", "pr", "pa", "ra", "stl", "blk", "tov"], "football_stats": ["shots", "sot", "goals", "assists"], "nba": nba, "football": fb}
    from .us_model import STAT_ORDER
    out["nfl_stats"] = out["cfb_stats"] = STAT_ORDER
    for lg, d in (("nfl", days), ("cfb", 12)):        # college has many more games, so fewer days keep the file small
        since_lg = (pd.Timestamp.today().normalize() - pd.Timedelta(days=d)).date().isoformat()
        gs = pd.read_sql_query("SELECT game_id, date, home_abbr, away_abbr, home_pts, away_pts FROM us_games WHERE league=? AND date >= ?", conn, params=(lg, since_lg))
        from .us_model import derive
        ps = derive(pd.read_sql_query("SELECT * FROM us_player_games WHERE league=? AND date >= ?", conn, params=(lg, since_lg)))
        pby = {k: g for k, g in ps.groupby("game_id")}
        rows = []
        for r in gs.itertuples(index=False):
            p = pby.get(r.game_id)
            rows.append({"key": f"{r.date}|{r.home_abbr}", "date": r.date, "home": r.home_abbr, "away": r.away_abbr, "home_pts": int(r.home_pts), "away_pts": int(r.away_pts),
                         "players": {x.player: [int(getattr(x, s)) for s in STAT_ORDER] for x in p.itertuples()} if p is not None else {}})
        out[lg] = rows
    # tennis: key = date|first player's name; games decide handicap and total, sets decide the winner; retirements/walkovers are void
    out["tennis"] = []
    tm = pd.read_sql_query("SELECT * FROM tennis_matches WHERE state='post' AND date >= ?", conn, params=(since,))
    for r in tm.itertuples(index=False):
        out["tennis"].append({"key": f"{r.date[:10]}|{r.p1}", "date": r.date[:10], "id": str(r.match_id), "league_name": f"{str(r.tour).upper()} \u00b7 {r.tournament}", "home": r.p1, "away": r.p2, "home_pts": int(r.games1), "away_pts": int(r.games2),
                              "home_sets": int(r.sets1), "away_sets": int(r.sets2), "void": r.status != "Final", "players": {}})
    return out


def main():
    d = build()
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(d, separators=(",", ":"), allow_nan=False))   # NaN is not valid JSON: the page could not read the file
    print(f"wrote {OUT}: {len(d['nba'])} NBA games, {len(d['football'])} football matches, {len(d['nfl'])} NFL, {len(d['cfb'])} college, {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
