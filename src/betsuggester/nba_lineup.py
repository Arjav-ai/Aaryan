"""Line-up ratings for the NBA game model.

The team model rates a team by its results, so it knows a team's USUAL strength. This module rates the players
actually available tonight: each player's recent production per minute (points, rebounds, assists, threes,
steals, blocks, turnovers) and his usual minutes, added up over the expected minutes of tonight's rotation.
How much each stat is worth in points of margin is learned from past games (a handful of numbers, so it cannot
overfit), then combined with the team model.

Everything a game's features use comes from BEFORE that game, so the walk-forward test is honest.

Usage: python -m betsuggester.nba_lineup [start_date]     (walk-forward test, prints the comparison)
"""
import sys
from collections import defaultdict

import numpy as np
import pandas as pd

from .db import connect

STATS = ["pts", "reb", "ast", "fg3", "stl", "blk", "tov"]
DECAY = 0.985           # weight of a game one game older (about a 46-game half-life: tested 0.90-0.99, longer memory won)
MIN_DECAY = 0.75        # minutes follow the current rotation more closely (about a 2.5-game half-life)
SHRINK_MIN = 300.0      # rates are pulled toward a bench player's rates until he has played about this many minutes
NEW_MPG = 8.0           # expected minutes of a player with no history


def load_pg() -> pd.DataFrame:
    pg = pd.read_sql_query("""SELECT p.game_id, p.team, p.is_home, p.player, p.minutes, p.pts, p.reb, p.ast, p.fg3, p.stl, p.blk, p.tov, g.date
                              FROM player_games p JOIN games g USING (game_id) ORDER BY g.date, p.game_id""", connect())
    pg["date"] = pd.to_datetime(pg["date"])
    pg["minutes"] = pg["minutes"].fillna(0.0)
    return pg


class PlayerState:
    """Running, decayed totals per player, so every game sees only earlier games."""
    def __init__(self, bench_rate):
        self.s = defaultdict(lambda: np.zeros(len(STATS)))
        self.m = defaultdict(float)
        self.mpg_num = defaultdict(float); self.mpg_den = defaultdict(float)
        self.bench = bench_rate

    def rates(self, p):
        """Per-minute rates, shrunk toward a bench player's."""
        return (self.s[p] + SHRINK_MIN * self.bench) / (self.m[p] + SHRINK_MIN)

    def mpg(self, p):
        return self.mpg_num[p] / self.mpg_den[p] if self.mpg_den[p] > 0 else NEW_MPG

    def known(self, p):
        return self.mpg_den[p] > 0

    def update(self, p, minutes, stats):
        if minutes <= 0:
            return                                   # a DNP is not information about his rates (and the rotation note is handled by mpg)
        self.s[p] = DECAY * self.s[p] + stats; self.m[p] = DECAY * self.m[p] + minutes
        self.mpg_num[p] = MIN_DECAY * self.mpg_num[p] + minutes; self.mpg_den[p] = MIN_DECAY * self.mpg_den[p] + 1


def team_features(state, players, weights=None):
    """Projected box score of a line-up: each available player's per-minute rates x his expected minutes,
    with the minutes scaled so the team plays 240. Also the minutes-weighted usual minutes (coaches play good players
    more, so this is a talent signal of its own). weights: optional chance each player plays (1 - chance he sits)."""
    if not players:
        return np.zeros(len(STATS) + 1)
    w = np.ones(len(players)) if weights is None else np.asarray(weights, float)
    mp = np.array([state.mpg(p) for p in players]) * w
    if mp.sum() <= 0:
        return np.zeros(len(STATS) + 1)
    e = mp * 240.0 / mp.sum()
    R = np.array([state.rates(p) for p in players])
    proj = (R * e[:, None]).sum(0)
    usual = float((e * np.array([state.mpg(p) for p in players])).sum() / 240.0)
    return np.concatenate([proj, [usual]])


def build(pg: pd.DataFrame, avail: str = "played") -> pd.DataFrame:
    """One row per game: lineup features of both teams, built only from earlier games.
    avail="played": available players = those who got on the floor (in real use: tonight's roster minus the injury
    list; in a test this knows late scratches, so it is the best case).
    avail="previous": the players who played in the team's previous game (no injury news at all: the worst case)."""
    played = pg[pg.minutes > 0]
    bench = (played[played.minutes < 15][STATS].sum() / played[played.minutes < 15].minutes.sum()).to_numpy()
    st = PlayerState(bench)
    rows, last = [], {}
    for gid, g in pg.groupby("game_id", sort=False):
        on = g[g.minutes > 0]
        h, a = on[on.is_home == 1], on[on.is_home == 0]
        if len(h) and len(a):
            if avail == "previous":
                th, ta = h.team.iloc[0], a.team.iloc[0]
                ph, pa = last.get(th, list(h.player)), last.get(ta, list(a.player))
            else:
                ph, pa = list(h.player), list(a.player)
            fh, fa = team_features(st, ph), team_features(st, pa)
            rows.append({"game_id": gid, **{f"h_{k}": v for k, v in zip(STATS + ["usual"], fh)}, **{f"a_{k}": v for k, v in zip(STATS + ["usual"], fa)},
                         "h_new": float(np.mean([not st.known(p) for p in ph])), "a_new": float(np.mean([not st.known(p) for p in pa]))})
        for r in on.itertuples(index=False):
            st.update(r.player, r.minutes, np.array([getattr(r, k) for k in STATS], float))
        for t, grp in on.groupby("team"):
            last[t] = list(grp.player)
    return pd.DataFrame(rows), st


FEATS = STATS + ["usual"]


def diff_matrix(df):
    return np.column_stack([df[f"h_{k}"] - df[f"a_{k}"] for k in FEATS])


def sum_matrix(df):
    return np.column_stack([df[f"h_{k}"] + df[f"a_{k}"] for k in FEATS])


class LineupAdjust:
    """margin = a + b * team_model_margin + beta . (home lineup - away lineup)
       total  = a + b * team_model_total  + beta . (home lineup + away lineup)
    Fitted by ridge on earlier games (recent games weigh more)."""
    def __init__(self, alpha=50.0, half_life=730):
        self.alpha, self.half_life = alpha, half_life

    def _fit(self, X, y, w):
        mu, sdv = X.mean(0), X.std(0) + 1e-9
        Z = np.column_stack([np.ones(len(X)), (X - mu) / sdv])
        P = np.eye(Z.shape[1]) * self.alpha; P[0, 0] = 0; P[1, 1] = 0       # do not shrink the intercept or the team model
        W = w[:, None]
        coef = np.linalg.solve(Z.T @ (Z * W) + P, Z.T @ (y * w))
        return coef, mu, sdv

    def fit(self, df, asof):
        w = 0.5 ** ((pd.Timestamp(asof) - df.date).dt.days.clip(lower=0).to_numpy() / self.half_life)
        self.m = self._fit(np.column_stack([df.mu_m, diff_matrix(df)]), df.margin.to_numpy(float), w)
        self.t = self._fit(np.column_stack([df.mu_t, sum_matrix(df)]), df.total.to_numpy(float), w)
        return self

    @staticmethod
    def _pred(par, X):
        coef, mu, sdv = par
        return coef[0] + ((X - mu) / sdv) @ coef[1:]

    def predict(self, df):
        return (self._pred(self.m, np.column_stack([df.mu_m, diff_matrix(df)])),
                self._pred(self.t, np.column_stack([df.mu_t, sum_matrix(df)])))


def walk(start="2025-11-01", step=14, avail="played"):
    """Team-model predictions (walk-forward, as nba_game_backtest) + lineup features -> walk-forward lineup-adjusted predictions."""
    from . import nba_game_model as M
    from .nba_game_backtest import walk_forward
    g = M.add_rest(M.load_games())
    first = g.date.min() + pd.Timedelta(days=150)      # team-model predictions for training the adjustment, from early on
    d = walk_forward(g, first.strftime("%Y-%m-%d"), step=step)
    feats, _ = build(load_pg(), avail)
    d = d.merge(feats, on="game_id")
    d = d[(d.h_new < 0.5) & (d.a_new < 0.5)].reset_index(drop=True)   # the first games of the data: nobody has a history yet
    out, t, end = [], pd.Timestamp(start), d.date.max() + pd.Timedelta(days=1)
    while t < end:
        tr, te = d[d.date < t], d[(d.date >= t) & (d.date < t + pd.Timedelta(days=step))].copy()
        t += pd.Timedelta(days=step)
        if te.empty or len(tr) < 300:
            continue
        la = LineupAdjust().fit(tr, te.date.min())
        te["lu_m"], te["lu_t"] = la.predict(te)
        out.append(te)
    return pd.concat(out, ignore_index=True)


# ---------------------------------------------------------------- tonight (used by predict.py)
# Bookmaker blend. Tested on 1,247 games with DraftKings' pre-game line (Nov 2025 - Nov 2026): the line alone was the most
# accurate; moving it toward our line-up model made every measure slightly worse, and betting our disagreements with it
# lost money. So when a line exists the page's game chances sit close to it and keep a small share of our model.
W_MODEL = 0.15
SD_MARGIN, SD_TOTAL = 14.5, 19.0            # spread of results around the line-up model (walk-forward)
SD_MARGIN_BLEND, SD_TOTAL_BLEND = 14.1, 18.5  # ... and around the blend
EARLY_GAP = 4.0     # "Bet early" label: our line-up model differs from the bookmaker's line by this many points or more.
                    # Opening-line test (nba_open_test): at 4+ the line later moved our way 48-65% of the time (against 19-32%)
                    # and our side won 54-59% at the early number; a forward trial on the page decides whether it is real.
RECENT_DAYS = 45                            # a player counts as on the roster if he played for the team this recently


def prepare(asof=None):
    """Everything predict.py needs: the lineup adjustment fitted on all past games, player states after the last game,
    and each player's latest team and date."""
    from . import nba_game_model as M
    from .nba_game_backtest import walk_forward
    asof = pd.Timestamp(asof or pd.Timestamp.today().normalize())
    g = M.add_rest(M.load_games())
    d = walk_forward(g, (g.date.min() + pd.Timedelta(days=150)).strftime("%Y-%m-%d"))
    pg = load_pg()
    feats, st = build(pg)
    d = d.merge(feats, on="game_id"); d = d[(d.h_new < 0.5) & (d.a_new < 0.5)]
    la = LineupAdjust().fit(d, asof)
    on = pg[pg.minutes > 0].sort_values(["date", "game_id"])
    latest = on.groupby("player").tail(1).set_index("player")[["team", "date"]]
    return {"la": la, "st": st, "latest": latest, "asof": asof, "n": len(d)}


def roster(P, team, injuries, norm, p_out):
    """Players expected to be available: latest team = this one, played in the last RECENT_DAYS days.
    Returns [(player, chance he plays, status)]."""
    lt = P["latest"]
    rows = lt[(lt.team == team) & ((P["asof"] - lt.date).dt.days <= RECENT_DAYS)]
    out = []
    for p in rows.index:
        status = (injuries.get(norm(p)) or {}).get("status")
        out.append((p, 1.0 - p_out(status), status))
    return out


def _row(P, mu_m, mu_t, fh, fa):
    r = {"mu_m": mu_m, "mu_t": mu_t, **{f"h_{k}": v for k, v in zip(FEATS, fh)}, **{f"a_{k}": v for k, v in zip(FEATS, fa)}}
    m, t = P["la"].predict(pd.DataFrame([r]))
    return float(m[0]), float(t[0])


def game(P, home, away, mu_m, mu_t, injuries, norm, p_out):
    """Line-up-adjusted margin and total for tonight, plus how much each doubtful/out player moves the margin."""
    st = P["st"]
    rh, ra = roster(P, home, injuries, norm, p_out), roster(P, away, injuries, norm, p_out)
    if len(rh) < 5 or len(ra) < 5:
        return None
    F = lambda r, full=False: team_features(st, [p for p, _, _ in r], [1.0 if full else w for _, w, _ in r])
    fh, fa = F(rh), F(ra)
    m, t = _row(P, mu_m, mu_t, fh, fa)
    m_full, _ = _row(P, mu_m, mu_t, F(rh, True), F(ra, True))     # if everyone were fit
    notes = []
    for side, r in (("home", rh), ("away", ra)):
        for i, (p, w, status) in enumerate(r):
            if w >= 1:
                continue
            r2 = [(q, 1.0 if j == i else ww, s) for j, (q, ww, s) in enumerate(r)]
            m2, _ = _row(P, mu_m, mu_t, F(r2) if side == "home" else fh, F(r2) if side == "away" else fa)
            notes.append({"player": p, "team": home if side == "home" else away, "status": status, "pts": round(m - m2 if side == "home" else m2 - m, 1)})
    notes.sort(key=lambda x: x["pts"])
    # What-if per player, for the page's line-up check: how the home margin and the total move if he sits (from tonight's
    # chance he plays down to 0) or plays for sure (up to 1). Effects of several players are added on the page.
    whatif = {}
    for side, r in (("home", rh), ("away", ra)):
        for i, (p, w, status) in enumerate(r):
            e = {}
            for key, nw in (("sit", 0.0), ("play", 1.0)):
                if (key == "sit" and w <= 0) or (key == "play" and w >= 1):
                    continue
                r2 = [(q, nw if j == i else ww, s) for j, (q, ww, s) in enumerate(r)]
                if sum(1 for _, ww, _ in r2 if ww > 0) < 5:
                    continue
                m2, t2 = _row(P, mu_m, mu_t, F(r2) if side == "home" else fh, F(r2) if side == "away" else fa)
                dm = m2 - m
                # a player sitting never helps his own team (small reversed effects are noise from bench-level ratings)
                worse = (key == "sit") == (side == "home")      # sitting a home player should lower the home margin
                dm = min(dm, 0.0) if worse else max(dm, 0.0)
                e[key] = [round(dm, 2), round(t2 - t, 2)]
            if e:
                whatif[p] = e
    return {"m": m, "t": t, "injury_dm": m - m_full, "notes": [n for n in notes if n["pts"] <= -0.1], "whatif": whatif}


def blend(m, t, line):
    """line: {"spread": home handicap, "total": points line} from the bookmaker, or None."""
    if not line or line.get("spread") is None:
        return m, t, SD_MARGIN, SD_TOTAL
    mk = -float(line["spread"])
    bm = mk + W_MODEL * (m - mk)
    bt = t if line.get("total") is None else float(line["total"]) + W_MODEL * (t - float(line["total"]))
    return bm, bt, SD_MARGIN_BLEND, SD_TOTAL_BLEND


def report(d):
    from . import nba_game_model as M
    from .nba_game_backtest import ll
    win = (d.margin > 0).astype(float)
    print(f"{len(d)} unseen games from {d.date.min().date()} to {d.date.max().date()}")
    for name, m, t in (("team model (now)", d.mu_m, d.mu_t), ("with line-up ratings", d.lu_m, d.lu_t)):
        sd = float((d.margin - m).std())
        p = np.array([M.moneyline(x, sd)["home"] for x in m])
        print(f"  {name:22s} margin miss {np.mean(np.abs(d.margin - m)):.2f}  total miss {np.mean(np.abs(d.total - t)):.2f}  "
              f"who wins log-loss {ll(p, win):.4f}  winner {((p > .5) == (win == 1)).mean():.1%}")


if __name__ == "__main__":
    d = walk(sys.argv[1] if len(sys.argv) > 1 else "2025-11-01")
    report(d)
