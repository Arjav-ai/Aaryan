"""Checks for the tennis surface list and the rating code. Run: PYTHONPATH=src python3 tests/tennis_check.py"""
import copy
import numpy as np
from betsuggester import tennis_model as T
from betsuggester.tennis_surface import surface

bad = 0
def check(name, ok, detail=""):
    global bad
    bad += not ok
    print("PASS" if ok else "FAIL", name, detail)

for name, want in [("Wimbledon", "grass"), ("Roland Garros", "clay"), ("Australian Open", "hard"), ("US Open", "hard"), ("Rolex Monte-Carlo Masters", "clay"),
                   ("Lexus Eastbourne Open", "grass"), ("Oeiras 1 Jamor Indoor", "hard"), ("Rolex Paris Masters", "hard"), ("Mutua Madrid Open", "clay"), ("Swiss Indoors Basel", "hard"),
                   ("Terra Wortmann Open", "grass"), ("Internazionali BNL d'Italia", "clay"), ("Nitto ATP Finals", "hard")]:
    check(f"surface of {name} is {want}", surface(name) == want, surface(name))

# the surface layer only exists where it was tested to help
check("surface weight is on for the men and off for the women", T.SURF_W["atp"] > 0 and T.SURF_W["wta"] == 0)
e = T.Elo("atp"); e.update("a", "b", True, "clay")
check("after A beats B on clay: A is rated higher on clay than overall, B lower", e.rating("a", "clay") > e.rating("a") and e.rating("b", "clay") < e.rating("b"))
check("... and nothing changes on grass", e.rating("a", "grass") == e.rating("a") and e.rating("b", "grass") == e.rating("b"))
w = T.Elo("wta"); w.update("a", "b", True, "clay")
check("women: no surface layer", w.rating("a", "clay") == w.rating("a"))

# no peeking: changing a LATER result must not change an EARLIER prediction
import pandas as pd
df = T.load("atp"); df = df[df.state == "post"].head(3000).copy()
wf1, _ = T.walk_forward(df, "atp")
df2 = df.copy(); i = len(df2) - 5; df2.iloc[i, df2.columns.get_loc("winner")] = 3 - int(df2.iloc[i]["winner"])
wf2, _ = T.walk_forward(df2, "atp")
same = np.allclose(wf1.p.to_numpy()[:len(wf1) - 6], wf2.p.to_numpy()[:len(wf2) - 6])
check("predictions for earlier matches do not change when a later result changes", same)
check("predictions are valid chances", wf1.p.between(0.01, 0.99).all())
# symmetric: swapping players gives the complementary chance
e = T.Elo("atp"); [e.update("x", "y", True, "hard") for _ in range(5)]
check("swapping the players gives the opposite chance", abs(e.predict("x", "y", "hard") + e.predict("y", "x", "hard") - 1) < 1e-9)
print("all passed" if not bad else f"{bad} failed"); raise SystemExit(1 if bad else 0)
