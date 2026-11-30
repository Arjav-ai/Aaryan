"""Build one row per player-game using ONLY information known before tip-off."""
import io
import json
from pathlib import Path
from functools import lru_cache

import numpy as np
import pandas as pd

from .db import connect


POS_GROUP = {"PG": 0, "SG": 0, "SF": 1, "PF": 1, "C": 2}   # 0 = guards, 1 = forwards, 2 = centres
POS_SEASONS = (2024, 2025, 2026, 2027)                                  # oldest first so the newest listing wins


POS_FILE = Path("data/nba_positions.json")   # saved in the repository so a refresh never needs Basketball-Reference


def positions_from_bbr() -> dict:
    """player name -> position group, from Basketball-Reference season tables (only used to build POS_FILE)."""
    from . import bbr
    out = {}
    for season in POS_SEASONS:
        html = bbr.fetch(f"/leagues/NBA_{season}_per_game.html")
        if html is None:
            continue
        t = pd.read_html(io.StringIO(html), attrs={"id": "per_game_stats"})[0]
        t = t[t["Player"] != "Player"].drop_duplicates("Player")
        for name, pos in zip(t["Player"], t["Pos"]):
            g = POS_GROUP.get(str(pos).split("-")[0])
            if g is not None:
                out[bbr.unmangle(name)] = g
    return out


@lru_cache(maxsize=1)
def positions() -> dict:
    """player name -> position group (0 guards, 1 forwards, 2 centres). New players are added by nba_espn_ingest from ESPN."""
    if POS_FILE.exists():
        return json.loads(POS_FILE.read_text())
    out = positions_from_bbr()
    POS_FILE.write_text(json.dumps(out, ensure_ascii=False, sort_keys=True, indent=0))
    return out


def load_player_games() -> pd.DataFrame:
    conn = connect()
    df = pd.read_sql_query(
        """SELECT p.*, g.date, g.season, g.home_team, g.away_team
           FROM player_games p JOIN games g USING (game_id) ORDER BY g.date, p.game_id""", conn)
    df["date"] = pd.to_datetime(df["date"])
    df["pra"], df["pr"], df["pa"], df["ra"] = df.pts + df.reb + df.ast, df.pts + df.reb, df.pts + df.ast, df.reb + df.ast   # combined props
    df["opp"] = df.apply(lambda r: r.away_team if r.is_home else r.home_team, axis=1)
    return df


def add_features(df: pd.DataFrame, stat: str = "pts") -> pd.DataFrame:
    df = df.sort_values(["player", "date", "game_id"]).copy()
    g = df.groupby("player", group_keys=False)

    def roll(col, n, minp=3):  # average of the previous n games (never includes today's game); vectorised
        s = g[col].shift(1)
        return s.groupby(df["player"], sort=False).rolling(n, min_periods=minp).mean().reset_index(level=0, drop=True)

    df["stat_avg5"], df["stat_avg10"] = roll(stat, 5), roll(stat, 10)
    df["min_avg5"], df["min_avg10"] = roll("minutes", 5), roll("minutes", 10)
    df["stat_std10"] = g[stat].shift(1).groupby(df["player"], sort=False).rolling(10, min_periods=5).std().reset_index(level=0, drop=True)
    df["stat_career_avg"] = g[stat].shift(1).groupby(df["player"], sort=False).expanding().mean().reset_index(level=0, drop=True)
    df["games_prior"] = g.cumcount()
    df["rest_days"] = g["date"].diff().dt.days.clip(upper=7)
    df["per_min10"] = df["stat_avg10"] / df["min_avg10"].clip(lower=1)

    # How much does the opponent allow? Average of what opposing players scored vs them, last 15 games.
    team_game = df.groupby(["opp", "date", "game_id"], as_index=False)[stat].sum(min_count=1).sort_values("date")
    team_game["opp_allowed15"] = (team_game.groupby("opp", sort=False)[stat].shift(1).groupby(team_game["opp"], sort=False)
                                  .rolling(15, min_periods=5).mean().reset_index(level=0, drop=True))
    df = df.merge(team_game[["opp", "game_id", "opp_allowed15"]], on=["opp", "game_id"], how="left")
    # Defence against this kind of player: what the opponent has allowed to guards / forwards / centres lately.
    df["pos_code"] = df["player"].map(positions()).fillna(1).astype(int)   # unknown players -> forwards
    tp = df.groupby(["opp", "pos_code", "date", "game_id"], as_index=False)[stat].sum(min_count=1).sort_values("date")
    k = tp["opp"] + "|" + tp["pos_code"].astype(str)
    tp["opp_pos_allowed15"] = (tp.groupby(k, sort=False)[stat].shift(1).groupby(k, sort=False)
                               .rolling(15, min_periods=5).mean().reset_index(level=0, drop=True))
    df = df.merge(tp[["opp", "pos_code", "game_id", "opp_pos_allowed15"]], on=["opp", "pos_code", "game_id"], how="left")
    df = add_absence_features(df, stat)
    return df.sort_values(["date", "game_id"]).reset_index(drop=True)


ROTATION_MINUTES = 15   # a teammate averaging this many minutes counts as "rotation"
ABSENCE_WINDOW = 10     # only look at teammates who played in the team's last N games


def rotation_snapshot(history_rows):
    """history_rows: iterable of (player, min_post10, stat_post10) from a team's last N games, oldest first.
    Returns {player: (min10, stat10)} for rotation players (latest values win)."""
    latest = {}
    for player, mn, st in history_rows:
        latest[player] = (mn, st)
    return {p: v for p, v in latest.items() if v[0] >= ROTATION_MINUTES}


def absence_numbers(rotation, missing_players, pos=None):
    """Total minutes / production of rotation players who will not play; with pos (player -> position group) also the
    missing minutes per position group (out_min_g0 guards, _g1 forwards, _g2 centres)."""
    out = [rotation[p] for p in missing_players if p in rotation]
    res = {"out_min": sum(m for m, _ in out), "out_stat": sum(s for _, s in out), "n_out": len(out)}
    if pos is not None:
        for k in range(3):
            res[f"out_min_g{k}"] = sum(rotation[p][0] for p in missing_players if p in rotation and pos.get(p, 1) == k)
    return res


def add_absence_features(df: pd.DataFrame, stat: str) -> pd.DataFrame:
    """For every team-game: which regular rotation players (from the last 10 team games) did NOT play?"""
    df = df.sort_values(["date", "game_id"]).copy()
    g = df.groupby("player")
    df["min_post10"] = g["minutes"].rolling(10, min_periods=3).mean().reset_index(level=0, drop=True)
    df["stat_post10"] = g[stat].rolling(10, min_periods=3).mean().reset_index(level=0, drop=True)
    rows = []
    POS = positions()
    for team, tdf in df.groupby("team", sort=False):
        # one plain list per game, built once (slicing the frame 10 times per game was the slow part)
        gids, per_game = [], {}
        for gid, p, mn, st in zip(tdf.game_id.to_numpy(), tdf.player.to_numpy(), tdf.min_post10.to_numpy(), tdf.stat_post10.to_numpy()):
            if gid not in per_game:
                per_game[gid] = []; gids.append(gid)
            per_game[gid].append((p, mn, st))
        for i, gid in enumerate(gids):
            history = [t for gj in gids[max(0, i - ABSENCE_WINDOW):i] for t in per_game[gj]]
            rotation = rotation_snapshot(history)
            missing = set(rotation) - {t[0] for t in per_game[gid]}
            rows.append({"team": team, "game_id": gid, **absence_numbers(rotation, missing, POS)})
    df = df.merge(pd.DataFrame(rows), on=["team", "game_id"], how="left")
    # minutes missing at this player's own position (the minutes most likely to go to him)
    df["out_min_pos"] = np.select([df.pos_code == 0, df.pos_code == 2], [df.out_min_g0, df.out_min_g2], df.out_min_g1)
    return df


ALL_FEATURES_NOTE = None
FEATURES = ["stat_avg5", "stat_avg10", "min_avg5", "min_avg10", "stat_std10", "stat_career_avg",
            "games_prior", "rest_days", "per_min10", "opp_allowed15", "is_home"]
# Absence numbers (out_min, out_stat, n_out) are computed but NOT used as model inputs: A/B tested over
# 13,943 player-games and they did not improve accuracy with one season of history. The app shows them as a warning.


# Every feature that exists; used so that tests of different feature sets all judge the same games.
ALL_FEATURES = FEATURES + ["pos_code", "opp_pos_allowed15"]
