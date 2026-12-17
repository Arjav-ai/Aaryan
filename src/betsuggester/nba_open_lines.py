"""Opening and closing DraftKings lines for past NBA games (ESPN keeps both), for the opening-line test.

Bookmakers post a softer first line and sharp money moves it to the closing number. If our model knows which way
the line will move, betting early at the opening number is where an edge could come from.

Usage: python -m betsuggester.nba_open_lines          (download what is missing into table nba_lines_oc)
"""
from concurrent.futures import ThreadPoolExecutor

import pandas as pd

from . import espn
from .db import connect

COLS = ["open_spread", "close_spread", "open_total", "close_total", "open_hml", "open_aml", "close_hml", "close_aml"]


def _num(x):
    if x is None:
        return None
    s = str(x).strip().lstrip("ou").replace("+", "")
    if s.upper() in ("EVEN", "EV"):
        return 100.0
    try:
        return float(s)
    except ValueError:
        return None


def fetch_one(espn_id):
    try:
        s = espn.get("basketball/nba/summary", pace=False, event=espn_id)
    except Exception:          # a missing game page: skip it, we only need most games
        return None
    for p in s.get("pickcenter") or []:
        ps, tt, ml = p.get("pointSpread") or {}, p.get("total") or {}, p.get("moneyline") or {}
        h, o = ps.get("home") or {}, tt.get("over") or {}
        g = lambda d, k, f: _num(((d.get(k) or {}).get(f)))
        row = {"provider": (p.get("provider") or {}).get("name"),
               "open_spread": g(h, "open", "line"), "close_spread": g(h, "close", "line"),
               "open_total": g(o, "open", "line"), "close_total": g(o, "close", "line"),
               "open_hml": g(ml.get("home") or {}, "open", "odds"), "open_aml": g(ml.get("away") or {}, "open", "odds"),
               "close_hml": g(ml.get("home") or {}, "close", "odds"), "close_aml": g(ml.get("away") or {}, "close", "odds")}
        if row["open_spread"] is not None and row["close_spread"] is not None:
            return row
    return None


def main():
    conn = connect()
    conn.execute("""CREATE TABLE IF NOT EXISTS nba_lines_oc (game_id TEXT PRIMARY KEY, espn_id TEXT, provider TEXT,
                    open_spread REAL, close_spread REAL, open_total REAL, close_total REAL,
                    open_hml REAL, open_aml REAL, close_hml REAL, close_aml REAL)""")
    have = {r[0] for r in conn.execute("SELECT game_id FROM nba_lines_oc")}
    todo = pd.read_sql_query("SELECT game_id, espn_id FROM nba_lines WHERE espn_id IS NOT NULL", conn)
    todo = todo[~todo.game_id.isin(have)]
    print(f"{len(todo)} games to look up")
    with ThreadPoolExecutor(8) as pool:
        rows = list(pool.map(fetch_one, todo.espn_id))
    n = 0
    with conn:
        for (gid, eid), r in zip(todo.itertuples(index=False, name=None), rows):
            if r:
                conn.execute("INSERT OR REPLACE INTO nba_lines_oc VALUES (?,?,?,?,?,?,?,?,?,?,?)", (gid, eid, r["provider"], *[r[c] for c in COLS])); n += 1
    print(f"saved opening and closing lines for {n} games")


if __name__ == "__main__":
    main()
