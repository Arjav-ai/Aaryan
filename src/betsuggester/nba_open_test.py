"""Opening-line test: can our NBA model beat DraftKings' OPENING line (the softer first number)?

For every past game it compares, on games the model had not seen:
  - accuracy of the opening line, the closing line and our model;
  - whether the line moves toward our model between open and close (closing line value);
  - pretend betting at the opening line on the side our model prefers, at standard -110 odds.

The line-up model is run two ways, because we have no history of injury reports:
  "best case"  knows exactly who played (as if every injury and rest decision were known when betting);
  "worst case" assumes the players from each team's previous game (no injury news at all).
The truth for a bettor who reads the injury report sits in between.

Usage: python -m betsuggester.nba_open_test [start_date]
"""
import sys

import numpy as np
import pandas as pd

from . import nba_lineup as L
from .db import connect

BREAK_EVEN = 110 / 210          # 52.4%: the win rate needed at -110


def load(avail, start):
    d = L.walk(start, avail=avail)
    oc = pd.read_sql_query("SELECT * FROM nba_lines_oc", connect())
    d = d.merge(oc, on="game_id").dropna(subset=["open_spread", "close_spread"])
    d["mo"], d["mc"] = -d.open_spread, -d.close_spread                 # opening / closing expected home margin
    return d.reset_index(drop=True)


def bets(d, model, thr):
    """Bet the side our model prefers at the opening line when it disagrees by at least thr points."""
    gap = model - d.mo
    sel = gap.abs() >= thr
    side = np.sign(gap[sel])                                            # +1 home, -1 away
    res = (d.margin[sel] - d.mo[sel]) * side                            # >0 our side covered the opening line
    clv = (d.mc[sel] - d.mo[sel]) * side                                # >0 the line moved toward us
    n = int(sel.sum()); push = res == 0; won = res > 0
    wr = won[~push].mean() if n else float("nan")
    profit = np.where(push, 0, np.where(won, 100 / 110, -1.0))
    return {"n": n, "win": wr, "se": 0.5 / np.sqrt(max(n - push.sum(), 1)), "profit": profit.mean() * 100 if n else float("nan"),
            "clv_pts": clv.mean() if n else float("nan"), "clv_toward": (clv > 0).mean() if n else float("nan"),
            "clv_against": (clv < 0).mean() if n else float("nan"),
            "win_vs_close": ((d.margin[sel] - d.mc[sel]) * side > 0)[(d.margin[sel] - d.mc[sel]) != 0].mean() if n else float("nan")}


def report(d, label):
    mae = lambda x: np.mean(np.abs(d.margin - x))
    print(f"\n=== {label}: {len(d)} games, {d.date.min().date()} to {d.date.max().date()}")
    print(f"Typical miss on the final margin: opening line {mae(d.mo):.2f} | closing line {mae(d.mc):.2f} | our model {mae(d.lu_m):.2f}")
    mv = d.mc - d.mo; gap = d.lu_m - d.mo
    print(f"The line moved in {np.mean(mv != 0):.0%} of games, by {np.mean(np.abs(mv)):.2f} points on average")
    X = np.column_stack([np.ones(len(d)), gap]); b, *_ = np.linalg.lstsq(X, mv, rcond=None)
    r = mv - X @ b; se = np.sqrt(np.diag(np.linalg.inv(X.T @ X) * r.var()))
    print(f"Does the line move toward our model?  move = {b[1]:.3f} x (our model - opening line)  (+/- {1.96 * se[1]:.3f}; 0 = no)")
    agree = np.sign(gap) == np.sign(mv)
    print(f"  when the line moved and we disagreed with the opener, it moved our way {agree[(mv != 0) & (gap != 0)].mean():.1%} of the time")
    # does our model add to the opening line?  margin ~ a + b*open + c*model  (first half fitted, second half tested)
    h = len(d) // 2
    Xf = lambda s: np.column_stack([np.ones(len(s)), s.mo, s.lu_m])
    beta, *_ = np.linalg.lstsq(Xf(d.iloc[:h]), d.margin.iloc[:h], rcond=None)
    pred = Xf(d.iloc[h:]) @ beta
    print(f"Blend fitted on the first half ({beta[1]:.2f} x opening + {beta[2]:.2f} x model), tested on the second half: "
          f"miss {np.mean(np.abs(d.margin.iloc[h:] - pred)):.2f} vs opening {np.mean(np.abs(d.margin.iloc[h:] - d.mo.iloc[h:])):.2f} "
          f"vs closing {np.mean(np.abs(d.margin.iloc[h:] - d.mc.iloc[h:])):.2f}")
    print(f"\nPretend betting at the OPENING line, -110, the side our model prefers (need {BREAK_EVEN:.1%} to break even):")
    print("  gap >=  bets   won (+/- 1 s.e.)   profit/bet   line moved our way / against   avg pts gained   won vs closing line")
    for thr in (0, 1, 2, 3, 4, 5, 6, 8):
        r = bets(d, d.lu_m, thr)
        if r["n"] < 20:
            continue
        print(f"  {thr:4.0f}  {r['n']:5d}   {r['win']:.1%} (+/- {r['se']:.1%})    {r['profit']:+5.1f}%        {r['clv_toward']:.0%} / {r['clv_against']:.0%}"
              f"            {r['clv_pts']:+.2f}           {r['win_vs_close']:.1%}")
    return d


if __name__ == "__main__":
    start = sys.argv[1] if len(sys.argv) > 1 else "2025-11-01"
    for avail, label in (("played", "BEST CASE (knows who played)"), ("previous", "WORST CASE (no injury news)")):
        report(load(avail, start), label)
