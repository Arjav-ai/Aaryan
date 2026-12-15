"""Football match model: every team gets an attack and a defence strength (plus a home advantage),
estimated from results with recent matches counting more. From the two expected-goals numbers for a
fixture we get the chance of every scoreline, and from that every market: win/draw/loss, handicaps,
total goals, both-teams-to-score.
"""
import numpy as np
import pandas as pd
from scipy import sparse, stats
from sklearn.linear_model import PoissonRegressor

from .db import connect

MAX_GOALS = 10
DOMESTIC_CUPS = {"eng.fa", "eng.league_cup", "esp.copa_del_rey", "ita.coppa_italia", "ger.dfb_pokal", "fra.coupe_de_france",
                 "ksa.kings.cup", "por.taca.portugal"}


def low_id(country: str) -> str:
    """One shared rating per country for the lower-league sides met in the domestic cups (no league results for them)."""
    return f"LOW:{country}"


def pool_lower(matches: pd.DataFrame) -> pd.DataFrame:
    """Teams seen ONLY in domestic cup matches become their country's lower-league side: a team with one or two cup games
    cannot be rated on its own, but together they show how strong such sides usually are."""
    if "league" not in matches:
        return matches
    cup = matches.league.isin(DOMESTIC_CUPS)
    rated = set(matches.loc[~cup, "home_id"]) | set(matches.loc[~cup, "away_id"])
    m = matches.copy()
    country = m.league.str.split(".").str[0]
    for side in ("home_id", "away_id"):
        swap = cup & ~m[side].isin(rated)
        m.loc[swap, side] = country[swap].map(low_id)
    return m


def load_matches(shots=True) -> pd.DataFrame:
    df = pd.read_sql_query("SELECT * FROM soccer_matches ORDER BY date", connect())
    df["date"] = pd.to_datetime(df["date"])
    return attach_shots(df, load_team_shots()) if shots else df


def load_team_shots() -> pd.DataFrame:
    """Shots and shots on target per team per match, summed from the player box scores (top leagues, European and most
    domestic cups; the lower divisions have none). Columns: match_id, team_id, shots, sot."""
    return pd.read_sql_query("SELECT match_id, team_id, SUM(shots) shots, SUM(sot) sot FROM soccer_player_games "
                             "GROUP BY match_id, team_id", connect())


def attach_shots(matches: pd.DataFrame, shots: pd.DataFrame) -> pd.DataFrame:
    """Adds home_shots/home_sot/away_shots/away_sot (NaN where the match has no box score)."""
    m = matches.copy()
    for side in ("home", "away"):
        s = shots.rename(columns={"team_id": f"{side}_id", "shots": f"{side}_shots", "sot": f"{side}_sot"})
        m = m.merge(s, on=["match_id", f"{side}_id"], how="left")
    bad = (m.home_shots.fillna(0) + m.away_shots.fillna(0)) == 0      # an empty box score is missing data, not 0 shots
    m.loc[bad, ["home_shots", "home_sot", "away_shots", "away_sot"]] = np.nan
    return m


TIER_OF_LEAGUE = {"1": 1, "2": 2, "3": 3, "4": 4}     # eng.1 -> 1 ... eng.4 -> 4 (UEFA and cups are not leagues)
TIERS = (2, 3, 4, 9)                                   # levels below the top flight that get their own offset; 9 = lower-league side


def team_tiers(matches: pd.DataFrame) -> dict:
    """(team, season) -> division, from league matches; a pooled lower-league side is 9."""
    out = {}
    if "league" not in matches:
        return out
    lg = matches[~matches.league.str.startswith("uefa") & ~matches.league.isin(DOMESTIC_CUPS)]
    for r in lg[["league", "season", "home_id", "away_id"]].drop_duplicates().itertuples(index=False):
        t = TIER_OF_LEAGUE.get(r.league.rsplit(".", 1)[-1])
        if t:
            for team in (r.home_id, r.away_id):
                out[(team, r.season)] = min(out.get((team, r.season), 99), t)
    return out


class TeamModel:
    def __init__(self, half_life_days=300, alpha=1e-3, rho=-0.05, disp=0.0, level_days=120, shot_w=0.0, total_shot_w=0.3):
        # disp > 0 adds spread beyond Poisson (goal counts vary more than Poisson says)
        # shot_w > 0: rate teams partly on the chances they made (goals expected from their shots) instead of only on
        # goals, where the match has shot data (needs attach_shots columns).
        self.half_life, self.alpha, self.rho, self.disp, self.level_days = half_life_days, alpha, rho, disp, level_days
        self.shot_w, self.total_shot_w = shot_w, total_shot_w
        # total_shot_w > 0: who is stronger comes from goals, but HOW MANY goals a match should have comes from a second
        # rating that counts shots at this weight. Tested 15 Dec 2026 on 4,115 shown matches (Dec 2025 - Dec 2026): over/under
        # 2.5 and both-teams-to-score clearly better in every period, win/draw/loss unchanged. Rating on shots outright
        # (shot_w) helped totals too but made win/draw/loss slightly worse this season, so it stays off.
        self.total_model = None

    def fit(self, matches: pd.DataFrame, asof) -> "TeamModel":
        asof = pd.Timestamp(asof)
        matches = pool_lower(matches)
        neutral = matches["neutral"].fillna(0).astype(int).to_numpy() if "neutral" in matches else np.zeros(len(matches), int)
        teams = sorted(set(matches.home_id) | set(matches.away_id))
        self.idx = {t: i for i, t in enumerate(teams)}
        n = len(teams)
        # Division of each side in each match (that season's league; latest known otherwise). A team's own rating is
        # measured from its division's level, so the gap between divisions is learned from every cup tie and every
        # promoted or relegated team instead of being squeezed towards one average.
        tt = team_tiers(matches)
        latest = {}
        for (team, season), t in sorted(tt.items(), key=lambda kv: kv[0][1]):
            latest[team] = t
        for t in teams:
            if str(t).startswith("LOW:"):
                latest[t] = 9
        self.tier_now = latest
        seasons = matches["season"].to_numpy() if "season" in matches else np.zeros(len(matches), int)
        tier = lambda team, season: 9 if str(team).startswith("LOW:") else tt.get((team, season), latest.get(team, 1))
        tcol = {t: k for k, t in enumerate(TIERS)}
        nt = len(TIERS)
        ccol = 2 * n + 1 + 2 * nt
        age = (asof - matches.date).dt.days.clip(lower=0).to_numpy()
        w = 0.5 ** (age / self.half_life)
        m = len(matches)
        hg, ag = matches.home_goals.to_numpy(float), matches.away_goals.to_numpy(float)
        self.shot_coef = None
        if self.shot_w > 0 and "home_sot" in matches:
            # goals expected from shots: goals ~ a*on target + b*off target, fitted on the training matches themselves
            sh = matches.dropna(subset=["home_sot"])
            if len(sh) >= 200:
                on = np.r_[sh.home_sot, sh.away_sot]; off = np.r_[sh.home_shots - sh.home_sot, sh.away_shots - sh.away_sot]
                g = np.r_[sh.home_goals, sh.away_goals]
                self.shot_coef = np.linalg.lstsq(np.c_[on, off], g, rcond=None)[0]
                a, b = self.shot_coef; ok = matches.home_sot.notna().to_numpy(); sw = self.shot_w
                hx = a * matches.home_sot.to_numpy() + b * (matches.home_shots - matches.home_sot).to_numpy()
                ax = a * matches.away_sot.to_numpy() + b * (matches.away_shots - matches.away_sot).to_numpy()
                hg = np.where(ok, (1 - sw) * hg + sw * np.clip(hx, 0, None), hg)
                ag = np.where(ok, (1 - sw) * ag + sw * np.clip(ax, 0, None), ag)
        rows, cols, vals, y = [], [], [], []
        for k, r in enumerate(matches.itertuples(index=False)):
            hf = 0 if neutral[k] else 1           # no home advantage on a neutral ground
            for side, (att, dfn, goals, home) in enumerate(((r.home_id, r.away_id, hg[k], hf),
                                                           (r.away_id, r.home_id, ag[k], 0))):
                row = 2 * k + side
                rows += [row, row, row]; cols += [self.idx[att], n + self.idx[dfn], 2 * n]; vals += [1, 1, home]
                ta, td = tier(att, seasons[k]), tier(dfn, seasons[k])
                if ta in tcol:
                    rows.append(row); cols.append(2 * n + 1 + tcol[ta]); vals.append(1)
                if td in tcol:
                    rows.append(row); cols.append(2 * n + 1 + nt + tcol[td]); vals.append(1)
                y.append(goals)
        X = sparse.csr_matrix((vals, (rows, cols)), shape=(2 * m, ccol))
        self.reg = PoissonRegressor(alpha=self.alpha, max_iter=500).fit(X, np.array(y), sample_weight=np.repeat(w, 2))
        c = self.reg.coef_
        self.att, self.dfn, self.home_adv = c[:n].copy(), c[n:2 * n].copy(), c[2 * n]
        self.tier_att = {t: c[2 * n + 1 + tcol[t]] for t in TIERS}; self.tier_def = {t: c[2 * n + 1 + nt + tcol[t]] for t in TIERS}
        for t, i in self.idx.items():       # fold the division level into each team's rating (its latest division)
            lvl = self.tier_now.get(t, 1)
            self.att[i] += self.tier_att.get(lvl, 0.0); self.dfn[i] += self.tier_def.get(lvl, 0.0)
        self.n = n
        self.level = 1.0
        if self.level_days:   # re-centre overall goal level on the most recent matches
            recent = matches[(asof - matches.date).dt.days <= self.level_days]
            if len(recent) >= 30:
                pred = sum(sum(self.expected_goals(r.home_id, r.away_id, bool(nt))) for r, nt in
                           zip(recent.itertuples(), neutral[(asof - matches.date).dt.days.to_numpy() <= self.level_days]))
                self.level = float((recent.home_goals + recent.away_goals).sum() / pred)
        if self.total_shot_w > 0 and "home_sot" in matches and matches.home_sot.notna().sum() >= 200:
            self.total_model = TeamModel(self.half_life, self.alpha, self.rho, self.disp, self.level_days,
                                         shot_w=self.total_shot_w, total_shot_w=0).fit(matches, asof)
        return self

    def key(self, team, country=None):
        """The rating used for a team: its own; else, in a domestic cup, its country's lower-league side; else None (average)."""
        if team in self.idx:
            return team
        if country and low_id(country) in self.idx:
            return low_id(country)
        return None

    def expected_goals(self, home_id, away_id, neutral=False, country=None):
        """country: for domestic cup matches, so an unknown team gets the lower-league rating instead of the average."""
        h, w = self.key(home_id, country), self.key(away_id, country)
        a = lambda t: self.att[self.idx[t]] if t is not None else 0.0   # team never seen: average
        d = lambda t: self.dfn[self.idx[t]] if t is not None else 0.0
        b = self.reg.intercept_
        lv = getattr(self, 'level', 1.0)
        ha = 0.0 if neutral else self.home_adv
        lh, la = float(lv * np.exp(b + a(h) + d(w) + ha)), float(lv * np.exp(b + a(w) + d(h)))
        if self.total_model is not None:     # same split between the teams, total goals from the shots-aware rating
            t = sum(self.total_model.expected_goals(home_id, away_id, neutral, country)) / (lh + la)
            lh, la = lh * t, la * t
        return lh, la

    def score_matrix(self, home_id, away_id, neutral=False, country=None) -> np.ndarray:
        return self.grid(*self.expected_goals(home_id, away_id, neutral, country))

    def grid(self, lh, la) -> np.ndarray:
        """Chance of every scoreline from the two teams' expected goals."""
        g = np.arange(MAX_GOALS + 1)
        if self.disp > 0:
            r = 1.0 / self.disp
            pmf = lambda lam: stats.nbinom.pmf(g, r, r / (r + lam))
        else:
            pmf = lambda lam: stats.poisson.pmf(g, lam)
        M = np.outer(pmf(lh), pmf(la))
        # Dixon-Coles correction: low scores are not quite independent
        M[0, 0] *= 1 - lh * la * self.rho; M[0, 1] *= 1 + lh * self.rho
        M[1, 0] *= 1 + la * self.rho; M[1, 1] *= 1 - self.rho
        return M / M.sum()


# ---- markets from a score matrix M[home_goals, away_goals] ----
def outcome_probs(M):
    return {"home": float(np.tril(M, -1).sum()), "draw": float(np.trace(M)), "away": float(np.triu(M, 1).sum())}


def handicap_prob(M, line):
    """Home team's chance of covering handicap `line` (e.g. -1.5 = must win by 2+). Returns (win, push)."""
    i, j = np.indices(M.shape)
    diff = i - j + line
    return float(M[diff > 0].sum()), float(M[diff == 0].sum())


def total_prob(M, line):
    """Chance of MORE than `line` total goals. Returns (over, push)."""
    i, j = np.indices(M.shape)
    tot = i + j
    return float(M[tot > line].sum()), float(M[tot == line].sum())


def btts_prob(M):
    return float(M[1:, 1:].sum())
