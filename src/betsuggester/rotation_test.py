"""Cup rotation test (report only): do teams that rest their first team do worse than the model expects, and would
knowing the starting line-up (as the line-up check does, about an hour before kick-off) improve the match chances?

Walk-forward: every week the team model is refitted on matches before that week only, then predicts that week's games.
A team's "changes" = how many of its starting XI were NOT regular league starters (started 3+ of its last 5 league
matches). Needs the team's last 5 league box scores, so lower-league sides are "unknown" (counted as 0 changes).

Run: PYTHONPATH=src python3 -m betsuggester.rotation_test            (prints the report, writes data/rotation_test.json)
"""
import json
import math
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd

from .db import connect
from .soccer_model import DOMESTIC_CUPS, TeamModel, load_matches, outcome_probs

OUT = Path(__file__).resolve().parents[2] / "data" / "rotation_test.json"
START = pd.Timestamp("2025-10-01")       # data starts Aug 2025: leave two months to learn the ratings and "usual" XIs


def kind(lg):
    return "cup" if lg in DOMESTIC_CUPS else ("europe" if lg.startswith("uefa") else "league")


def changes_table():
    """(match_id, team_id) -> number of starters who were not regular league starters; only where known."""
    p = pd.read_sql_query("SELECT match_id, league, date, team_id, player_id FROM soccer_player_games WHERE starter = 1", connect())
    p["k"] = p.league.map(kind)
    xi = p.groupby(["team_id", "date", "match_id", "k"]).player_id.apply(frozenset).reset_index().sort_values("date")
    out = {}
    for tid, g in xi.groupby("team_id"):
        hist = []                                      # last league XIs, oldest first
        for r in g.itertuples(index=False):
            if len(hist) >= 5 and 9 <= len(r.player_id) <= 11:
                cnt = defaultdict(int)
                for s in hist[-5:]:
                    for x in s:
                        cnt[x] += 1
                usual = {x for x, c in cnt.items() if c >= 3}
                out[(r.match_id, tid)] = len(r.player_id - usual)
            if r.k == "league":
                hist.append(r.player_id)
    return out


def predictions():
    """Walk-forward expected goals for every match from START with a box score."""
    m = load_matches()
    rows = []
    weeks = pd.date_range(START, m.date.max() + pd.Timedelta(days=7), freq="7D")
    for a, b in zip(weeks[:-1], weeks[1:]):
        wk = m[(m.date >= a) & (m.date < b) & m.home_shots.notna()]
        if wk.empty:
            continue
        tm = TeamModel().fit(m[m.date < a], asof=a)
        for r in wk.itertuples(index=False):
            ctry = r.league.split(".")[0] if r.league in DOMESTIC_CUPS else None
            lh, la = tm.expected_goals(r.home_id, r.away_id, bool(r.neutral), ctry)
            rows.append({"match_id": r.match_id, "league": r.league, "k": kind(r.league), "date": r.date.strftime("%Y-%m-%d"),
                         "home_id": r.home_id, "away_id": r.away_id, "home": r.home, "away": r.away, "lh": lh, "la": la,
                         "hg": int(r.home_goals), "ag": int(r.away_goals)})
    return pd.DataFrame(rows)


def poisson_fit(y, off, X):
    """log E[y] = off + X b (no intercept: the model's own expected goals are the baseline). Newton; returns b, se."""
    b = np.zeros(X.shape[1])
    for _ in range(50):
        mu = np.exp(off + X @ b)
        H = X.T @ (X * mu[:, None]); g = X.T @ (y - mu)
        step = np.linalg.solve(H, g); b += step
        if np.abs(step).max() < 1e-9:
            break
    mu = np.exp(off + X @ b)
    return b, np.sqrt(np.diag(np.linalg.inv(X.T @ (X * mu[:, None]))))


def ll3(tm, lh, la, hg, ag):
    o = outcome_probs(tm.grid(lh, la))
    p = o["home"] if hg > ag else (o["draw"] if hg == ag else o["away"])
    return -math.log(max(p, 1e-12))


def run():
    pr = predictions()
    ch = changes_table()
    pr["ch_h"] = [ch.get((a, b)) for a, b in zip(pr.match_id, pr.home_id)]
    pr["ch_a"] = [ch.get((a, b)) for a, b in zip(pr.match_id, pr.away_id)]
    # one row per team-match
    tr = pd.concat([
        pd.DataFrame({"match_id": pr.match_id, "k": pr.k, "league": pr.league, "team": pr.home, "opp": pr.away, "own": pr.ch_h, "opp_ch": pr.ch_a,
                      "xf": pr.lh, "xa": pr.la, "gf": pr.hg, "ga": pr.ag}),
        pd.DataFrame({"match_id": pr.match_id, "k": pr.k, "league": pr.league, "team": pr.away, "opp": pr.home, "own": pr.ch_a, "opp_ch": pr.ch_h,
                      "xf": pr.la, "xa": pr.lh, "gf": pr.ag, "ga": pr.hg})], ignore_index=True)
    known = tr[tr.own.notna()].copy(); known["own"] = known.own.astype(int)
    rep = {"from": pr.date.min(), "to": pr.date.max(), "matches": {k: int((pr.k == k).sum()) for k in ("league", "cup", "europe")}}

    # 1) by number of changes: goals scored / conceded vs what the model expected
    bands = [(0, 2, "0-2"), (3, 4, "3-4"), (5, 6, "5-6"), (7, 8, "7-8"), (9, 11, "9-11")]
    tab = []
    for k in ("league", "europe", "cup"):
        d = known[known.k == k]
        for lo, hi, lab in bands:
            x = d[(d.own >= lo) & (d.own <= hi)]
            if len(x) < 10:
                continue
            tab.append({"k": k, "band": lab, "n": len(x), "scored_vs_exp": round(x.gf.sum() / x.xf.sum(), 3),
                        "conceded_vs_exp": round(x.ga.sum() / x.xa.sum(), 3)})
    rep["bands"] = tab

    # 2) effect per starter changed (Poisson on goals with the model's expectation as the baseline)
    eff = {}
    for name, d in (("all", known), ("cup", known[known.k == "cup"]), ("league", known[known.k == "league"])):
        d = d[d.opp_ch.notna()]
        y = np.r_[d.gf.to_numpy(), d.ga.to_numpy()].astype(float)
        off = np.log(np.r_[d.xf.to_numpy(), d.xa.to_numpy()])
        # columns: own changes when attacking, own changes when defending (i.e. opponent's goals)
        X = np.c_[np.r_[d.own.to_numpy(), np.zeros(len(d))], np.r_[np.zeros(len(d)), d.own.to_numpy()]].astype(float)
        b, se = poisson_fit(y, off, X)
        eff[name] = {"n_team_matches": len(d), "attack_per_change": round(float(b[0]), 4), "attack_se": round(float(se[0]), 4),
                     "defence_per_change": round(float(b[1]), 4), "defence_se": round(float(se[1]), 4)}
    rep["effect"] = eff

    # 3) would it have helped? cup matches, 5-fold cross-validation: learn the effect on the other folds, adjust, score
    tm = TeamModel()                                   # only for its grid() (rho is a fixed setting)
    cup = pr[(pr.k == "cup") & (pr.ch_h.notna() | pr.ch_a.notna())].reset_index(drop=True)
    rng = np.random.default_rng(7); fold = rng.integers(0, 5, len(cup))
    base, adj, n_adj = [], [], 0
    def fit_on(rows):
        t = known[known.match_id.isin(set(rows.match_id)) & known.opp_ch.notna()]
        y = np.r_[t.gf, t.ga].astype(float); off = np.log(np.r_[t.xf, t.xa])
        X = np.c_[np.r_[t.own, np.zeros(len(t))], np.r_[np.zeros(len(t)), t.own]].astype(float)
        return poisson_fit(y, off, X)[0]
    for f in range(5):
        tr_rows, te = cup[fold != f], cup[fold == f]
        b = fit_on(tr_rows)
        for r in te.itertuples(index=False):
            h, a = (r.ch_h if r.ch_h == r.ch_h and r.ch_h is not None else 0), (r.ch_a if r.ch_a == r.ch_a and r.ch_a is not None else 0)
            lh = r.lh * math.exp(b[0] * h + b[1] * a); la = r.la * math.exp(b[0] * a + b[1] * h)
            base.append(ll3(tm, r.lh, r.la, r.hg, r.ag)); adj.append(ll3(tm, lh, la, r.hg, r.ag))
    base, adj = np.array(base), np.array(adj)
    diff = adj - base
    rep["cv"] = {"cup_matches": len(cup), "logloss_model": round(float(base.mean()), 4), "logloss_with_lineups": round(float(adj.mean()), 4),
                 "gain": round(float(-diff.mean()), 4), "gain_se": round(float(diff.std(ddof=1) / math.sqrt(len(diff))), 4)}

    # 4) examples: the most rotated sides
    ex = known[known.k == "cup"].sort_values("own", ascending=False).head(12)
    rep["examples"] = [{"team": r.team, "opp": r.opp, "league": r.league, "changes": int(r.own), "exp_for": round(r.xf, 2),
                        "exp_against": round(r.xa, 2), "score": f"{int(r.gf)}-{int(r.ga)}"} for r in ex.itertuples(index=False)]
    rep["changes_cup_mean"] = round(float(known[known.k == "cup"].own.mean()), 2)
    rep["changes_league_mean"] = round(float(known[known.k == "league"].own.mean()), 2)
    OUT.write_text(json.dumps(rep, indent=1))
    print(json.dumps(rep, indent=1))
    return rep


if __name__ == "__main__":
    run()
