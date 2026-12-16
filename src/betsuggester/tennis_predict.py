"""Predictions for upcoming ATP and WTA singles matches -> data/predictions_tennis.json (same shape the NBA page reads).

Usage: python -m betsuggester.tennis_predict
Match winner from Elo ratings; handicap and total-games centre/spread from the game-by-game simulation, with the
corrections measured in tennis_backtest.py.
"""
import datetime as dt
import json
from pathlib import Path

import pandas as pd

from . import evidence as EV
from . import preview as PV
from . import tennis_model as T
from .tennis_surface import surface

OUT = Path("data/predictions_tennis.json")
MIN_MATCHES = 4          # both players need this many matches in the data, otherwise the rating is a guess


def main():
    games, through = [], None
    now = pd.Timestamp.now(tz="UTC").tz_localize(None)
    for tour in ("atp", "wta"):
        df = T.load(tour)
        wf, elo = T.walk_forward(df, tour)
        through = max(through or df[df.state == "post"].date.max(), df[df.state == "post"].date.max())
        # evidence for the "Why this pick?" panel: last five results (sets won-lost) and earlier meetings
        done = df[(df.state == "post") & df.winner.isin([1, 2])].sort_values("date")
        tg = pd.DataFrame({"date": done.date, "home": done.p1_id, "away": done.p2_id, "home_name": done.p1, "away_name": done.p2,
                           "hs": done.sets1.fillna(0), "as_": done.sets2.fillna(0), "comp": done.tournament, "neutral": 1})
        # a retirement can leave the winner with fewer sets: show it as 1-0 to the winner
        bad = ((done.winner == 1) & (tg.hs <= tg.as_)) | ((done.winner == 2) & (tg.as_ <= tg.hs))
        tg.loc[bad, ["hs", "as_"]] = list(zip((done.winner[bad] == 1).astype(int), (done.winner[bad] == 2).astype(int)))
        tg.loc[bad, "comp"] = tg.loc[bad, "comp"] + " (opponent retired)"
        active = set(done[done.date >= now - pd.Timedelta(days=365)].p1_id) | set(done[done.date >= now - pd.Timedelta(days=365)].p2_id)
        up = df[(df.state == "pre") & (df.date >= now - pd.Timedelta(hours=1)) & (df.date <= now + pd.Timedelta(days=4))]
        for r in up.itertuples(index=False):
            if elo.n.get(r.p1_id, 0) < MIN_MATCHES or elo.n.get(r.p2_id, 0) < MIN_MATCHES:
                continue
            surf = surface(r.tournament)
            p = elo.predict(r.p1_id, r.p2_id, surf)
            bo = int(r.best_of)
            mk = T.match_markets(p, tour, bo)
            sets = T.set_markets(p, tour, bo) if bo == 3 else None          # set markets are only built and tested for best-of-three
            games.append({"id": r.match_id, "sets": sets, "start": r.date.strftime("%Y-%m-%dT%H:%MZ"), "date": r.date.strftime("%Y-%m-%d"),
                          "home": r.p1, "away": r.p2, "home_name": r.p1, "away_name": r.p2, "home_id": r.p1_id, "away_id": r.p2_id,
                          "league": tour, "league_name": f"{tour.upper()} · {r.tournament}", "best_of": bo,
                          "p_home": round(p, 4), "elo_home": round(elo.rating(r.p1_id)), "elo_away": round(elo.rating(r.p2_id)),
                          "nba": {**mk, "mu_home": 0, "mu_away": 0, "home_b2b": 0, "away_b2b": 0, "adj_margin": 0, "adj_notes": []},
                          "form": {"home": EV.team_form(tg[tg.date < r.date], r.p1_id), "away": EV.team_form(tg[tg.date < r.date], r.p2_id)},
                          "h2h": EV.meetings(tg[tg.date < r.date], r.p1_id, r.p2_id),
                          "preview": PV.tennis(elo, r.p1_id, r.p2_id, surf, tour, {"home": r.p1, "away": r.p2}, active)})
    games.sort(key=lambda g: g["start"])
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps({"generated_at": dt.datetime.now(dt.timezone.utc).isoformat(timespec="minutes"),
                               "data_through": str(pd.Timestamp(through).date()), "labels": {}, "stats": [], "games": games, "players": []}, separators=(",", ":")))
    print(f"wrote {OUT}: {len(games)} upcoming matches")


if __name__ == "__main__":
    main()
