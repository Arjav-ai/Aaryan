"""Self-correction: learn from the model's own recent misses, and from WHY it missed.

For NBA player props, the last game's miss is split into two causes:
  minutes   - he played more / fewer minutes than his recent average (role change, foul trouble, blowout)
  per-minute - he produced more / less per minute than the model expected (hot or cold shooting)
Tested on 8,363 unseen player-games (Jan-Jun 2026): the minutes part carries over to the next game clearly, the
per-minute part only a little, and using both improved every stat (points log-loss +0.0032, rebounds +0.0021).

Learned again on every refresh, only from games the model had NOT seen (the newest quarter of the history, predicted by a
model fitted on the older three quarters):
  1. weights are chosen on the older half of those games,
  2. checked on the newer half; if they do not improve it, the correction for that stat is switched off (weights 0).
Next prediction:  mu * exp(w_min * minutes_miss + w_rate * per_minute_miss), from the player's LAST game only, and only
when that game was in the last 14 days. The size of the correction is capped at +-25%.
"""
from itertools import product

import numpy as np
from scipy import stats

GRID = np.round(np.linspace(-0.3, 0.3, 25), 3)
CAP = 0.25          # never move a prediction by more than 25% (a single freak game should not dominate)
MAX_GAP_DAYS = 14   # an older last game (injury, rest) says little about the next one


def misses(df, mu, stat):
    """Per row: log-miss split into minutes and per-minute parts. df needs minutes, min_avg10 and the stat."""
    lr = np.log((df[stat].to_numpy(float) + 1) / (np.asarray(mu, float) + 1))
    lm = np.log((df["minutes"].to_numpy(float) + 1) / (df["min_avg10"].to_numpy(float) + 1))
    return lm, lr - lm


def _nll(y, mu, alpha):
    r = 1 / alpha
    return -stats.nbinom.logpmf(y, r, r / (r + mu)).sum()


def factor(wm, wq, lm, lq):
    return np.clip(np.exp(wm * lm + wq * lq), 1 - CAP, 1 + CAP)


def learn(hold, mu0, stat, alpha):
    """hold: the newest-quarter rows (all players, date-sorted), mu0: their out-of-sample predictions.
    Returns {"w_min", "w_rate", "gain", "n", "on"}; gain = log-likelihood per game on the checking half."""
    d = hold.assign(_mu=np.asarray(mu0, float)).sort_values(["player", "date"])
    d["_lm"], d["_lq"] = misses(d, d["_mu"], stat)
    g = d.groupby("player")
    d["_plm"], d["_plq"] = g["_lm"].shift(1), g["_lq"].shift(1)
    d["_gap"] = g["date"].diff().dt.days
    d = d[d._plm.notna() & (d._gap <= MAX_GAP_DAYS)]
    if len(d) < 400:
        return {"w_min": 0.0, "w_rate": 0.0, "gain": 0.0, "n": int(len(d)), "on": False}
    mid = d.date.quantile(0.5)
    A, B = d[d.date < mid], d[d.date >= mid]
    yA, yB = A[stat].to_numpy(float), B[stat].to_numpy(float)
    wm, wq = min(product(GRID, GRID), key=lambda w: _nll(yA, A._mu * factor(w[0], w[1], A._plm, A._plq), alpha))
    gain = (_nll(yB, B._mu, alpha) - _nll(yB, B._mu * factor(wm, wq, B._plm, B._plq), alpha)) / len(B)
    on = bool(gain > 0 and (wm or wq))
    return {"w_min": float(wm) if on else 0.0, "w_rate": float(wq) if on else 0.0, "gain": round(float(gain), 5), "n": int(len(B)), "on": on}


def explain(lm, lq, wm, wq):
    """(percent change, plain reason) for one player's correction."""
    f = float(factor(wm, wq, lm, lq)); pct = round((f - 1) * 100)
    if not pct:
        return 0, ""
    part_m, part_q = wm * lm, wq * lq
    if abs(part_m) >= abs(part_q):
        why = "played more minutes than usual last game" if lm > 0 else "played fewer minutes than usual last game"
    else:
        why = "produced more per minute than expected last game" if lq > 0 else "produced less per minute than expected last game"
    return pct, why
