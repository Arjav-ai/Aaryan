"""Player photos for the page: NBA and the top 5 European football leagues, from ESPN headshots.

The page cannot load images from other sites, and a published page holds a limited number of files, so every photo is
shrunk to a 64x64 WebP and packed into one file, data/photos.json: {"nba": {name: data-URI}, "football": {name: data-URI}},
only for players currently on the page. Downloaded photos (and "no photo" answers) are kept in data/photos_cache.json so a
refresh only fetches new players.

NBA: ESPN athlete ids come from the 30 team rosters, matched by name (accents and suffixes ignored).
Football: the ESPN athlete id is already in the database. ESPN has photos for only a small share of football players
(about 1 in 20 in a sample of the top 5 leagues); the rest show their club crest on the page.

Usage: python -m betsuggester.photos
"""
import base64
import io
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import requests

from . import espn
from .db import connect
from .nba_espn_ingest import norm

OUT = Path("data/photos.json")
CACHE = Path("data/photos_cache.json")
URL = "https://a.espncdn.com/combiner/i?img=/i/headshots/{sport}/players/full/{id}.png&w=128&h=93&scale=crop"
TOP5 = ("eng.1", "esp.1", "ger.1", "ita.1", "fra.1")
SIZE = 64


def shrink(png: bytes) -> str:
    """Head-and-shoulders square crop (top centre), 64x64 WebP, as a data URI (about 2-3 KB)."""
    from PIL import Image
    im = Image.open(io.BytesIO(png)).convert("RGBA")
    w, h = im.size
    side = min(w, h)
    left = (w - side) // 2
    im = im.crop((left, 0, left + side, side)).resize((SIZE, SIZE), Image.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, "WEBP", quality=72, method=6)
    return "data:image/webp;base64," + base64.b64encode(buf.getvalue()).decode()


def fetch(sport: str, athlete_id: str):
    """data URI, or "" when ESPN has no photo (cached so it is not asked again), or None on a network error (retry next time)."""
    try:
        r = requests.get(URL.format(sport=sport, id=athlete_id), timeout=30, headers={"User-Agent": "Mozilla/5.0"})
    except requests.RequestException:
        return None
    if r.status_code == 200 and r.headers.get("content-type", "").startswith("image/") and len(r.content) > 500:
        try:
            return shrink(r.content)
        except (OSError, ValueError):
            return ""
    return "" if r.status_code == 404 else None


def nba_ids() -> dict:
    """normalised player name -> ESPN athlete id, from every team roster."""
    out = {}
    teams = espn.get("basketball/nba/teams", ttl=86400)["sports"][0]["leagues"][0]["teams"]
    for t in teams:
        roster = espn.get(f"basketball/nba/teams/{t['team']['id']}/roster", ttl=86400)
        for a in roster.get("athletes", []):
            out[norm(a["displayName"])] = str(a["id"])
    return out


def main():
    cache = json.loads(CACHE.read_text()) if CACHE.exists() else {}
    want = []                                          # (sport key, espn path sport, name, athlete id)
    nba_file, fb_file = Path("data/predictions.json"), Path("data/predictions_soccer.json")
    if nba_file.exists():
        ids = nba_ids()
        short = {}                                     # first initial + surname, for nicknames ("Ron Holland" = "Ronald Holland II")
        for n, i in ids.items():
            w = n.split()
            short.setdefault((w[0][:1], w[-1]), []).append(i)
        for p in json.loads(nba_file.read_text())["players"]:
            w = norm(p["name"]).split()
            alt = short.get((w[0][:1], w[-1]), []) if w else []
            i = ids.get(norm(p["name"])) or (alt[0] if len(alt) == 1 else None)
            if i:
                want.append(("nba", "nba", p["name"], i))
    if fb_file.exists():
        d = json.loads(fb_file.read_text())
        top_games = {g["id"] for g in d["games"] if g.get("league") in TOP5}
        names = {p["name"] for p in d["players"] if p["game"] in top_games}
        conn = connect()
        q = "SELECT player, player_id FROM soccer_player_games WHERE league IN (%s)" % ",".join("?" * len(TOP5))
        pid = {n: str(i) for n, i in conn.execute(q, TOP5)}
        want += [("football", "soccer", n, pid[n]) for n in sorted(names) if n in pid]
    todo = sorted({(s, i) for _, s, _, i in want if f"{s}:{i}" not in cache})
    with ThreadPoolExecutor(8) as pool:
        got = list(pool.map(lambda x: fetch(*x), todo))
    for (s, i), v in zip(todo, got):
        if v is not None:
            cache[f"{s}:{i}"] = v
    CACHE.write_text(json.dumps(cache, separators=(",", ":")))
    out = {"nba": {}, "football": {}}
    for key, s, name, i in want:
        v = cache.get(f"{s}:{i}")
        if v:
            out[key][name] = v
    OUT.write_text(json.dumps(out, separators=(",", ":")))
    n = {k: len(v) for k, v in out.items()}
    print(f"photos: NBA {n['nba']} of {sum(1 for w in want if w[0] == 'nba')}, football {n['football']} of "
          f"{sum(1 for w in want if w[0] == 'football')} (top 5 leagues); fetched {len(todo)} new; {OUT.stat().st_size // 1024} KB")


if __name__ == "__main__":
    sys.exit(main())
