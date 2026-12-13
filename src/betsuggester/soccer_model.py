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
                 "ksa.kings.cup"}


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


def load_matches() -> pd.DataFrame:
    df = pd.read_sql_query("SELECT * FROM soccer_matches ORDER BY date", connect())
    df["date"] = pd.to_datetime(df["date"])
    return df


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
    def __init__(self, half_life_days=300, alpha=1e-3, rho=-0.05, disp=0.0, level_days=120, country_days=0, country_k=150.0):
        # disp > 0 adds spread beyond Poisson (goal counts vary more than Poisson says)
        self.half_life, self.alpha, self.rho, self.disp, self.level_days = half_life_days, alpha, rho, disp, level_days
        self.country_days, self.country_k = country_days, country_k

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
        rows, cols, vals, y = [], [], [], []
        for k, r in enumerate(matches.itertuples(index=False)):
            hf = 0 if neutral[k] else 1           # no home advantage on a neutral ground
            for side, (att, dfn, goals, home) in enumerate(((r.home_id, r.away_id, r.home_goals, hf),
                                                           (r.away_id, r.home_id, r.away_goals, 0))):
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
        self.clevel, self.country_of = {}, {}
        if self.country_days and "league" in matches:
            self._fit_country_levels(matches, asof)
        return self

    def _fit_country_levels(self, matches, asof):
        """Goal level per country. Ratings are pulled towards the average, so a league whose clubs only play each other
        (Turkey, Saudi Arabia) ends up forecast too close to the overall goal level: high-scoring leagues too low.
        The fix is the country's recent league goals / goals the model expects, shrunk towards 1 (country_k goals of
        prior), used only when both clubs belong to that country."""
        dom = matches[~matches.league.str.startswith("uefa") & ~matches.league.isin(DOMESTIC_CUPS)]
        for r in dom.sort_values("date")[["league", "home_id", "away_id"]].itertuples(index=False):
            c = r.league.split(".")[0]
            self.country_of[r.home_id] = c; self.country_of[r.away_id] = c
        recent = dom[((asof - dom.date).dt.days <= self.country_days) & dom.league.str.endswith(".1")]
        for c, g in recent.groupby(recent.league.str.split(".").str[0]):
            pred = sum(sum(self.expected_goals(r.home_id, r.away_id)) for r in g.itertuples())
            actual = float((g.home_goals + g.away_goals).sum())
            self.clevel[c] = (actual + self.country_k) / (pred + self.country_k)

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
        cof = getattr(self, 'country_of', {})
        c = cof.get(home_id, country)
        if c is not None and cof.get(away_id, c) == c:      # both clubs from one country: its goal level
            lv *= getattr(self, 'clevel', {}).get(c, 1.0)
        ha = 0.0 if neutral else self.home_adv
        return float(lv * np.exp(b + a(h) + d(w) + ha)), float(lv * np.exp(b + a(w) + d(h)))

    def score_matrix(self, home_id, away_id, neutral=False, country=None) -> np.ndarray:
        lh, la = self.expected_goals(home_id, away_id, neutral, country)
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
