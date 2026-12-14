"""The evidence behind each pick, for the page's "Why this pick?" panel.

Plain history, not model output: a player's last 10 values, this season's average, home and away averages, and recent
games against tonight's opponent; for games, each team's last five results and the last meetings between the two.
Everything is computed from games played before today, so nothing here leaks the result being predicted.
"""
import datetime as dt

import numpy as np
import pandas as pd


def season_start(today: dt.date | None = None, month: int = 7) -> pd.Timestamp:
    """Start of the current season for sports that run across new year (football, NFL/college: from July)."""
    t = today or dt.date.today()
    return pd.Timestamp(t.year if t.month >= month else t.year - 1, month, 1)


def _avg(x, nd):
    return round(float(np.mean(x)), nd) if len(x) else None


def player_stat(rows: pd.DataFrame, stat: str, since: pd.Timestamp, opp_mask=None, nd: int = 1, vs_days: int = 730) -> dict:
    """rows: one player's past games, oldest first, with columns date, is_home and stat.
    Returns l10 (last 10 values), ssn [average, games] this season, ha [home avg, home games, away avg, away games]
    this season, and vs (up to 5 latest values against tonight's opponent, last two years)."""
    r = rows[rows[stat].notna()]
    vals = r[stat].astype(int).to_numpy()
    out = {"l10": vals[-10:].tolist()}
    s = r[r.date >= since]
    if len(s):
        sv = s[stat].to_numpy(); h = s.is_home.to_numpy() == 1
        out["ssn"] = [_avg(sv, nd), int(len(sv))]
        out["ha"] = [_avg(sv[h], nd), int(h.sum()), _avg(sv[~h], nd), int((~h).sum())]
    if opp_mask is not None:
        m = opp_mask(r) & (r.date >= r.date.max() - pd.Timedelta(days=vs_days)) if len(r) else None
        if m is not None and m.any():
            out["vs"] = r.loc[m, stat].astype(int).to_numpy()[-5:].tolist()
    return out


def team_form(games: pd.DataFrame, team, n: int = 5) -> list:
    """games: past results with columns date, home, away, home_name, away_name, hs, as_ (scores) and optional comp and
    neutral, oldest first. Returns the team's last n results as [date, opponent, venue H/A/N, scored, conceded, comp]."""
    t = games[(games.home == team) | (games.away == team)].tail(n)
    form = []
    for r in t.itertuples(index=False):
        home = r.home == team
        form.append([r.date.strftime("%Y-%m-%d"), r.away_name if home else r.home_name, "N" if getattr(r, "neutral", 0) else ("H" if home else "A"),
                     int(r.hs if home else r.as_), int(r.as_ if home else r.hs), getattr(r, "comp", "") or ""])
    return form


def meetings(games: pd.DataFrame, a, b, n: int = 5) -> list:
    """The last n games between a and b as [date, home name, away name, home score, away score]."""
    m = games[((games.home == a) & (games.away == b)) | ((games.home == b) & (games.away == a))].tail(n)
    return [[r.date.strftime("%Y-%m-%d"), r.home_name, r.away_name, int(r.hs), int(r.as_)] for r in m.itertuples(index=False)]
