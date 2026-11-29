"""Checks for the recalibration step in scorecard.py. Run: PYTHONPATH=src python3 tests/calibrate_check.py"""
import numpy as np
from betsuggester import scorecard as S

rng = np.random.default_rng(7)
bad = 0
def check(name, ok, detail=""):
    global bad
    bad += not ok
    print("PASS" if ok else "FAIL", name, detail)

def make(n, days, bias=0.0, informative=True, flat_rate=0.4):
    p = rng.uniform(0.25, 0.65, n)
    truth = np.clip(p + bias * -1, 0.02, 0.98) if informative else np.full(n, flat_rate)   # bias > 0 means the model says too high
    y = (rng.uniform(size=n) < truth).astype(float)
    return [(float(pi), float(yi), f"2026-12-{(i % days) + 1:02d}") for i, (pi, yi) in enumerate(zip(p, y))]

r = S.calibrate(make(5000, 10))
check("a well calibrated model is marked ok with no correction", r["status"] == "ok" and r["a"] is None, str(r))
r = S.calibrate(make(5000, 10, bias=0.10))
check("a model that says 10 points too high is adjusted downward", r["status"] == "adjusted" and r["a"] < 0, str(r))
p = np.array([x[0] for x in make(5000, 10, bias=0.10)])
recs = make(6000, 10, bias=0.10); p = np.array([x[0] for x in recs]); y = np.array([x[1] for x in recs]); r = S.calibrate(recs)
q = 1 / (1 + np.exp(-(np.log(p / (1 - p)) + r["a"])))
check("after the correction the average chance is within 1.5 points of what happened", abs(q.mean() - y.mean()) < 0.015, f"{q.mean():.3f} vs {y.mean():.3f}")
check("the correction is smaller than the raw gap would suggest only when data is thin (shrunk)", abs(S.calibrate(make(400, 10, bias=0.10))["a"] or 0) < abs(r["a"]))
r = S.calibrate(make(60, 10, bias=0.2))
check("under 100 predictions: still collecting, never adjusted", r["status"] == "collecting" and r["a"] is None, str(r))
r = S.calibrate(make(5000, 3, bias=0.2))
check("lots of predictions from only 3 game days: still collecting", r["status"] == "collecting" and r["a"] is None, str(r))
r = S.calibrate(make(3000, 10, informative=False))
check("a model no better than the average rate is marked weak", r["status"] == "weak", str(r))
r = S.calibrate(make(8000, 10, bias=0.2))
check("the correction never exceeds the cap (0.6 on the log-odds scale)", abs(r["a"]) <= S.MAX_SHIFT + 1e-9, str(r))
print("all passed" if not bad else f"{bad} failed"); raise SystemExit(1 if bad else 0)
