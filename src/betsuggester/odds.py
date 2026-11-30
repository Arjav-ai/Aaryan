"""Free bookmaker prices: ESPN's scoreboards carry DraftKings' game odds (moneyline, spread, total; soccer also the draw).
Player-prop prices are NOT available this way. Prices are decimal; lines are from the home team's side.

Usage: python -m betsuggester.odds        (adds a "book" entry to every upcoming game in the predictions files)
"""
import datetime as dt
import json
from pathlib import Path

from . import espn

FILES = {"nba": ("data/predictions.json", "basketball/nba", {}), "nfl": ("data/predictions_nfl.json", "football/nfl", {}),
         "cfb": ("data/predictions_cfb.json", "football/college-football", {"groups": 80}), "football": ("data/predictions_soccer.json", None, {})}


def dec(a):
    """American odds ('-110', '+240', 295) -> decimal odds. None if unusable."""
    try:
        a = float(str(a).replace("+", ""))
    except (TypeError, ValueError):
        return None
    if a == 0:
        return None
    return round(1 + a / 100, 3) if a > 0 else round(1 + 100 / abs(a), 3)


def _line(s):
    """'+1.5' / 'o239.5' / 'u239.5' -> float"""
    try:
        return float(str(s).lstrip("ou").replace("+", ""))
    except (TypeError, ValueError):
        return None


def _close(side):
    return ((side or {}).get("close") or {}) if isinstance(side, dict) else {}


def parse(comp: dict) -> dict | None:
    """One competition's odds -> {provider, ml:{home,away,draw}, spread:{line,home,away}, total:{line,over,under}} (decimal)."""
    od = (comp.get("odds") or [None])[0]
    if not od:
        return None
    out = {"provider": (od.get("provider") or {}).get("displayName") or "DraftKings"}
    ml = od.get("moneyline") or {}
    m = {k: dec(_close(ml.get(k)).get("odds")) for k in ("home", "away", "draw")}
    if m["draw"] is None and (od.get("drawOdds") or {}).get("moneyLine") is not None:
        m["draw"] = dec(od["drawOdds"]["moneyLine"])
    m = {k: v for k, v in m.items() if v}
    if m:
        out["ml"] = m
    ps = od.get("pointSpread") or {}
    h, a = _close(ps.get("home")), _close(ps.get("away"))
    if _line(h.get("line")) is not None and dec(h.get("odds")) and dec(a.get("odds")):
        out["spread"] = {"line": _line(h["line"]), "home": dec(h["odds"]), "away": dec(a["odds"])}
    tt = od.get("total") or {}
    o, u = _close(tt.get("over")), _close(tt.get("under"))
    line = _line(o.get("line")) if o.get("line") else od.get("overUnder")
    if line is not None and dec(o.get("odds")) and dec(u.get("odds")):
        out["total"] = {"line": float(line), "over": dec(o["odds"]), "under": dec(u["odds"])}
    return out if len(out) > 1 else None


def attach():
    """Fetch every needed scoreboard first (8 at a time: the slow part is waiting for ESPN), then attach prices to each file."""
    from concurrent.futures import ThreadPoolExecutor
    now = dt.datetime.now(dt.timezone.utc)
    files, need = {}, {}
    for sport, (path, espn_path, extra) in FILES.items():
        f = Path(path)
        if not f.exists():
            continue
        d = json.loads(f.read_text()); files[sport] = (f, d)
        for g in d["games"]:
            start = dt.datetime.fromisoformat(g["start"].replace("Z", "+00:00"))
            if start <= now:
                continue
            sp = espn_path or f"soccer/{g['league']}"
            for day in (start.date(), start.date() - dt.timedelta(days=1)):    # US evening games belong to the previous UTC date
                need[(sp, day)] = (sport, extra)

    def fetch(k):
        (sp, day), (sport, extra) = k
        try:
            return k[0], espn.get(sp + "/scoreboard", ttl=0, pace=False, dates=day.strftime("%Y%m%d"), limit=400, **extra)
        except Exception as e:   # one bad page only costs that day's prices
            print(f"  {sport} {day}: skipped ({e})"); return k[0], None

    with ThreadPoolExecutor(8) as pool:
        pages = dict(pool.map(fetch, need.items()))
    books = {}
    for sb in pages.values():
        for ev in (sb or {}).get("events", []):
            b = parse(ev["competitions"][0])
            if b:
                books[ev["id"]] = b
    for sport, (f, d) in files.items():
        n = 0
        for g in d["games"]:
            if str(g["id"]) in books:
                g["book"] = books[str(g["id"])]; n += 1
            else:
                g.pop("book", None)
        f.write_text(json.dumps(d, separators=(",", ":")))
        print(f"{sport}: DraftKings prices attached to {n} of {len(d['games'])} games")


if __name__ == "__main__":
    attach()
