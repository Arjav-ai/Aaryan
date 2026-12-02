"""End-to-end check of the self-correction exactly as the daily refresh runs it: at SPLIT the model and the correction
weights are learned from earlier games only, then both are scored on later games (features update game by game, the
model is not refitted). Prints line log-loss without and with the correction.
Run: PYTHONPATH=src python3 tests/selfcorrect_backtest.py [split ...]"""
import sys
import numpy as np
import pandas as pd
from scipy import stats
from betsuggester import selfcorrect as SC
from betsuggester.backtest import prepare
from betsuggester.model import LINE_OFFSETS, fit_calibrated

def ll(y, mu, a, line):
    n = 1 / a; po = np.clip(stats.nbinom.sf(np.floor(line), n, n / (n + mu)), 1e-4, 1 - 1e-4); hit = y > line
    return -(hit * np.log(po) + ~hit * np.log(1 - po))

for split in (sys.argv[1:] or ["2026-02-01", "2026-11-01"]):
    for stat in ["pts", "reb", "ast", "fg3", "pra", "stl", "blk", "tov"]:
        df = prepare(stat); tr, te = df[df.date < split], df[df.date >= split].copy()
        m = fit_calibrated(tr, stat); hold = tr[tr.date >= m.cut]
        w = SC.learn(hold, m.reg0.predict(hold[m.features]), stat, m.alpha)
        te["mu"] = m.mean(te)
        # previous game's miss, using the model the way the refresh does (out of sample for test games)
        both = np.r_[m.reg0.predict(hold[m.features]), te.mu.to_numpy()]
        allr = pd.concat([hold.assign(_mu=both[:len(hold)]), te.assign(_mu=te.mu)]).sort_values(["player", "date"])
        allr["_lm"], allr["_lq"] = SC.misses(allr, allr._mu, stat)
        g = allr.groupby("player"); allr["_plm"], allr["_plq"], allr["_gap"] = g._lm.shift(1), g._lq.shift(1), g.date.diff().dt.days
        t = allr[allr.date >= split]
        use = t._plm.notna() & (t._gap <= SC.MAX_GAP_DAYS)
        f = np.where(use, SC.factor(w["w_min"], w["w_rate"], t._plm.fillna(0), t._plq.fillna(0)), 1.0)
        y, mu = t[stat].to_numpy(float), t.mu.to_numpy(); line = np.floor(t.stat_avg10.to_numpy()) + 0.5
        rows0 = np.mean([ll(y, mu, m.alpha, line + o) for o in LINE_OFFSETS[stat]], axis=0)
        rows1 = np.mean([ll(y, mu * f, m.alpha, line + o) for o in LINE_OFFSETS[stat]], axis=0)
        d = rows0 - rows1; z = d.mean() / (d.std() / np.sqrt(len(d)))
        print(f"{split} {stat:4s} n={len(t):6d} weights min {w['w_min']:+.3f} rate {w['w_rate']:+.3f} on={w['on']} | log-loss {rows0.mean():.4f} -> {rows1.mean():.4f} ({d.mean():+.4f}, z={z:+.1f})", flush=True)
