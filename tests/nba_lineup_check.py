"""Checks for the NBA line-up ratings and bookmaker blend (betsuggester.nba_lineup).

Usage: PYTHONPATH=src python3 tests/nba_lineup_check.py
"""
import numpy as np
import pandas as pd

from betsuggester import nba_lineup as L

ok = 0


def check(cond, msg):
    global ok
    assert cond, msg
    ok += 1


# 1) features only use earlier games: a player's first game sees him as new; his stats are learnt after it
st = L.PlayerState(np.full(len(L.STATS), 0.3))
check(not st.known("A") and st.mpg("A") == L.NEW_MPG, "unknown player gets the default minutes")
st.update("A", 30, np.array([30, 6, 4, 2, 1, 1, 2], float))
check(st.known("A") and abs(st.mpg("A") - 30) < 1e-9, "minutes learnt after his first game")
r = st.rates("A")
check(0.3 < r[0] < 1.0, "rates shrink toward the bench rate until he has played enough minutes")
st.update("A", 0, np.zeros(len(L.STATS)))
check(abs(st.mpg("A") - 30) < 1e-9, "a game he did not play does not change his numbers")

# 2) a line-up's minutes add up to 240, and a player who sits does not count
st.update("B", 10, np.array([4, 2, 1, 0, 0, 0, 1], float))
f_both = L.team_features(st, ["A", "B"])
f_a_out = L.team_features(st, ["A", "B"], [0.0, 1.0])
check(f_both[0] > f_a_out[0], "losing the high scorer lowers the projected points")
check(abs(f_a_out[-1] - 10) < 1e-9, "usual minutes of the remaining player")

# 3) blend: no line -> our model; a line -> 85% of the way to it
m, t, sdm, sdt = L.blend(6.0, 220.0, None)
check((m, t, sdm, sdt) == (6.0, 220.0, L.SD_MARGIN, L.SD_TOTAL), "no line: model unchanged")
m, t, sdm, sdt = L.blend(6.0, 220.0, {"spread": -10.0, "total": 230.0})
check(abs(m - (10 + L.W_MODEL * (6 - 10))) < 1e-9 and abs(t - (230 + L.W_MODEL * (220 - 230))) < 1e-9, "blend toward the line")
check(sdm == L.SD_MARGIN_BLEND and sdt == L.SD_TOTAL_BLEND, "blend uses the tighter spread of results")
m, t, _, _ = L.blend(6.0, 220.0, {"spread": -10.0, "total": None})
check(abs(t - 220) < 1e-9, "missing total line keeps our total")

# 4) roster: a player traded away belongs to his new team; a player not seen for 45+ days is left out
P = {"asof": pd.Timestamp("2026-12-17"),
     "latest": pd.DataFrame({"team": ["X", "Y", "X"], "date": pd.to_datetime(["2026-12-15", "2026-12-15", "2026-10-01"])},
                            index=["Stays", "Traded", "Gone"])}
ros = L.roster(P, "X", {"stays": {"status": "Out"}}, lambda s: s.lower(), lambda s: 1.0 if s == "Out" else 0.0)
check([p for p, _, _ in ros] == ["Stays"], "roster: current team only, recent players only")
check(ros[0][1] == 0.0 and ros[0][2] == "Out", "a player ruled out has no chance of playing")

# 5) the fitted model on the real data: a star ruled out lowers his team's margin
try:
    from betsuggester.nba_injury_adjust import p_out
    from betsuggester.predict import norm
    Pr = L.prepare()
    lt = Pr["latest"]; recent = lt[(Pr["asof"] - lt.date).dt.days <= 20]
    team = recent.team.value_counts().index[0]
    star = max(recent[recent.team == team].index, key=lambda p: Pr["st"].mpg(p) * Pr["st"].rates(p)[0])
    opp = next(t for t in recent.team.unique() if t != team)
    a = L.game(Pr, team, opp, 0.0, 225.0, {}, norm, p_out)
    b = L.game(Pr, team, opp, 0.0, 225.0, {norm(star): {"status": "Out"}}, norm, p_out)
    check(a and b and b["m"] < a["m"] - 0.5, f"{star} ruled out lowers {team}'s margin ({a['m']:.1f} -> {b['m']:.1f})")
    check(b["notes"] and b["notes"][0]["player"] == star and b["notes"][0]["pts"] < 0, "the note names him with a negative effect")
except FileNotFoundError:
    print("(no database: skipped the real-data check)")

print(f"nba_lineup_check: {ok} checks passed")
