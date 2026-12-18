"""Keep a frozen copy of what the models predicted BEFORE each game, so they can be marked against real results later
(a forward test: nothing here can be tuned after the fact).

Usage: python -m betsuggester.predlog
Each refresh overwrites the entry of a game that has not started yet; once it has started the entry is frozen.
Entries older than 150 days are dropped. File: data/prediction_log.json
"""
import datetime as dt
import json
import math
from pathlib import Path

LOG = Path("data/prediction_log.json")
FILES = {"nba": "data/predictions.json", "nfl": "data/predictions_nfl.json", "cfb": "data/predictions_cfb.json",
         "tennis": "data/predictions_tennis.json", "football": "data/predictions_soccer.json"}
KEEP_DAYS = 150


def _ndtr(z):
    return 0.5 * math.erfc(-z / math.sqrt(2))


def _ml(mu, sd):                       # the page's moneyline formula
    h = 1 - _ndtr((0.5 - mu) / sd); a = _ndtr((-0.5 - mu) / sd)
    return h / (h + a)


def game_entry(sport, g):
    e = {"sport": sport, "id": str(g["id"]), "start": g["start"], "date": g.get("date"), "home": g.get("home"), "away": g.get("away")}
    if g.get("grid"):                                  # football: scoreline grid
        grid = g["grid"]; n = len(grid)
        e["p_home"] = round(sum(grid[i][j] for i in range(n) for j in range(n) if i > j), 4)
        e["p_draw"] = round(sum(grid[i][i] for i in range(n)), 4)
        e["mu_total"] = round(sum(grid[i][j] * (i + j) for i in range(n) for j in range(n)), 3)
        e["p_over25"] = round(sum(grid[i][j] for i in range(n) for j in range(n) if i + j > 2.5), 4)
        if g.get("xg_home") is not None:                 # each side's expected goals, for the match report
            e["xg_home"], e["xg_away"] = g["xg_home"], g["xg_away"]
    elif g.get("nba"):
        nb = g["nba"]
        e["p_home"] = round(g["p_home"] if sport == "tennis" else _ml(nb["mu_margin"], nb["sd_margin"]), 4)
        e["mu_total"], e["sd_total"] = nb["mu_total"], nb["sd_total"]
        if sport != "tennis":                            # expected margin, for the match report's expected points per team
            e["mu_margin"], e["sd_margin"] = nb.get("mu_margin"), nb.get("sd_margin")
        if g.get("early"):                               # "Bet early" label (NBA), checked against the closing line later
            e["early"] = dict(g["early"])
    else:
        return None
    return e


PUBLISHED = Path("data/prediction_log_published.json")   # the copy on the page, fetched by the scheduled run before refreshing


def merge(a: dict, b: dict) -> dict:
    """Union of two logs. Scheduled runs cannot push to GitHub, so the newest log lives on the published page; the
    repository copy may be older or newer. For a game in both, the entry saved last ('at') wins, with its props."""
    out = {"games": dict(a["games"]), "props": dict(a["props"])}
    for k, e in b["games"].items():
        prev = out["games"].get(k)
        if prev is None or e.get("at", "") > prev.get("at", ""):
            if prev and prev.get("early") and (not e.get("early") or prev["early"].get("at", "") < e["early"].get("at", "~")):
                e = {**e, "early": prev["early"]}          # keep the first "Bet early" flag (and its settled lines)
            out["games"][k] = e
            out["props"][k] = b["props"].get(k, [])
        elif e.get("early") and (not prev.get("early") or e["early"].get("at", "") < prev["early"].get("at", "~")):
            out["games"][k] = {**prev, "early": e["early"]}
    rv = {**(b.get("reviews") or {}), **(a.get("reviews") or {})}   # saved monthly reviews: a month is written once
    if rv:
        out["reviews"] = rv
    return out


def settle_early(log, now):
    """For finished games that carried a "Bet early" label, save DraftKings' opening and closing lines (ESPN keeps both)."""
    from .nba_open_lines import fetch_one
    todo = [e for e in log["games"].values() if e.get("early") and "close" not in e["early"]
            and dt.datetime.fromisoformat(e["start"].replace("Z", "+00:00")) < now - dt.timedelta(hours=4)]
    n = 0
    for e in todo:
        try:
            r = fetch_one(e["id"])
        except Exception as err:          # one game page failing must not stop the log; it is tried again next run
            print(f"closing line for {e['id']} not fetched ({err})")
            continue
        if r:
            e["early"]["open"], e["early"]["close"] = r["open_spread"], r["close_spread"]; n += 1
    if todo:
        print(f"bet early: closing lines saved for {n} of {len(todo)} finished games")


def main():
    log = json.loads(LOG.read_text()) if LOG.exists() else {"games": {}, "props": {}}
    if PUBLISHED.exists():
        try:
            log = merge(log, json.loads(PUBLISHED.read_text()))
        except (ValueError, KeyError) as err:
            print(f"published prediction log unreadable, ignored ({err})")
    now = dt.datetime.now(dt.timezone.utc)
    added = 0
    for sport, path in FILES.items():
        f = Path(path)
        if not f.exists():
            continue
        d = json.loads(f.read_text())
        upcoming = {}
        for g in d["games"]:
            start = dt.datetime.fromisoformat(g["start"].replace("Z", "+00:00"))
            if start <= now:
                continue                                # already started: keep what was logged before
            e = game_entry(sport, g)
            if e:
                e["at"] = now.isoformat(timespec="seconds")
                key = f"{sport}:{g['id']}"
                old = log["games"].get(key) or {}
                if old.get("early"):                     # the FIRST "Bet early" flag stands: later refreshes see a line that has
                    e["early"] = old["early"]            # already moved, and dropping the flag then would hide the trial's hits
                elif e.get("early"):
                    e["early"]["at"] = e["at"]
                log["games"][key] = e; upcoming[str(g["id"])] = key; added += 1
        for key in {k for k in upcoming.values()}:
            log["props"][key] = []                      # rebuilt below from the current file
        for p in d.get("players", []):
            key = upcoming.get(str(p["game"]))
            if key is None:
                continue
            for stat, v in p["stats"].items():
                log["props"][key].append([p["name"], stat, v["mu"], v["alpha"]])
    settle_early(log, now)
    cutoff = (now - dt.timedelta(days=KEEP_DAYS)).isoformat()
    for k in [k for k, e in log["games"].items() if e["start"] < cutoff[:16]]:
        log["games"].pop(k, None); log["props"].pop(k, None)
    LOG.parent.mkdir(parents=True, exist_ok=True)
    LOG.write_text(json.dumps(log, separators=(",", ":")))
    print(f"prediction log: {len(log['games'])} games ({added} refreshed now), {sum(len(v) for v in log['props'].values())} prop predictions, {LOG.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
