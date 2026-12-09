"""Export a static demo of the dashboard for GitHub Pages.

GitHub Pages only serves files, and Oddity's dashboard talks to a Python server. So this
replays the dashboard's API calls through the real FastAPI app (no network server needed)
and saves each answer as a JSON file. The page then reads those files instead of the API:
the same screens, frozen at the moment of export.

    python -m oddity export-site            # writes site/
    scripts/publish-site.sh                 # export + push to the gh-pages branch

What works in the demo: search, the board, every exported matchup and team page, the
model lab, the journal and past research. Paper bets save in the visitor's browser.
What doesn't: live odds, refreshing, retraining, new research, and pricing a matchup
that isn't scheduled (those need the server).
"""
from __future__ import annotations

import json
import re
import shutil
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient

from . import config, db, sports

FINAL = {"FINAL", "OFF"}


def key(path: str) -> str:
    """API path to file name. Must match `dataKey()` in web/app.js."""
    return re.sub(r"[?&=/]", "_", path.removeprefix("/api/")) + ".json"


def export(out: Path, verbose: bool = True) -> dict:
    from .api import app  # imported here so the CLI starts fast

    client = TestClient(app)  # not used as a context manager: the background refresh loop stays off
    out = Path(out)
    if out.exists():
        shutil.rmtree(out)
    (out / "data").mkdir(parents=True)
    t0, files, index = time.time(), 0, {k: {} for k in sports.SPORTS}

    def get(path: str):
        nonlocal files
        r = client.get(path)
        if r.status_code != 200:
            return None
        data = r.json()
        (out / "data" / key(path)).write_text(json.dumps(data, separators=(",", ":")))
        files += 1
        return data

    def remember(sport: str, g: dict) -> None:
        if g and g.get("game_id"):
            index[sport][g["game_id"]] = {k: g.get(k) for k in (
                "game_id", "start_time", "state", "home", "away", "home_score", "away_score", "home_name", "away_name")}

    get("/api/status")
    for run in get("/api/research") or []:
        get(f"/api/research/{run['run_id']}")

    for sport in sports.SPORTS:
        teams = get(f"/api/teams?sport={sport}") or []
        names = {t["team"]: t["name"] for t in teams}
        for path in ("backtest", "ratings", "journal"):
            get(f"/api/{path}?sport={sport}")
        slate = get(f"/api/slate?sport={sport}&days=2") or []
        tonight = get(f"/api/tonight?sport={sport}") or []
        journal = get(f"/api/journal?sport={sport}") or {"rows": []}

        game_ids = [i["game"]["game_id"] for i in tonight + slate]
        game_ids += [r["game_id"] for r in journal.get("rows", [])]
        for t in teams:
            prof = get(f"/api/team?sport={sport}&abbr={t['team']}")
            if prof:
                game_ids += [g["game_id"] for g in prof["next"]] + [g["game_id"] for g in prof["last10"]]
        upcoming = set(i["game"]["game_id"] for i in tonight + slate)

        # The search index: every game of the last two years, straight from the database,
        # and the latest meeting of every pair of teams, so any "A vs B" search opens something.
        with db.session() as conn:
            since = (datetime.now(timezone.utc) - timedelta(days=730)).strftime("%Y-%m-%d")
            rows = conn.execute("SELECT game_id, start_time, state, home, away, home_score, away_score FROM games "
                                "WHERE sport=? AND start_time>=? ORDER BY start_time", (sport, since)).fetchall()
        latest = {}
        for r in rows:
            g = dict(r)
            if g["home"] not in names or g["away"] not in names:
                continue  # exhibition sides
            remember(sport, {**g, "home_name": names[g["home"]], "away_name": names[g["away"]]})
            if g["state"] in FINAL:
                latest[frozenset((g["home"], g["away"]))] = g["game_id"]
        game_ids += list(latest.values())

        done: set[int] = set()
        queue = list(dict.fromkeys(game_ids))
        while queue:
            gid = queue.pop(0)
            if gid in done:
                continue
            done.add(gid)
            d = get(f"/api/matchup?game_id={gid}")
            if not d:
                continue
            d["game"].setdefault("home_name", names.get(d["game"]["home"]))
            remember(sport, d["game"])
            for h in d["h2h"]:
                remember(sport, h)
            if gid in upcoming:  # one level deeper for tonight's games: their head-to-head pages
                queue += [h["game_id"] for h in d["h2h"] if h["game_id"] not in done]
        if verbose:
            print(f"[oddity] {sport}: {len(done)} matchups, {len(teams)} teams")
        (out / "data" / f"index_{sport}.json").write_text(json.dumps(list(index[sport].values()), separators=(",", ":")))

    # The page itself: the real dashboard, with relative paths and the static flag set.
    shutil.copytree(config.WEB_DIR, out / "static")
    html = (config.WEB_DIR / "index.html").read_text()
    html = html.replace('"/static/', '"static/')
    stamp = {"exported_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
             "repo": "https://github.com/vishinoo/oddity"}
    html = html.replace('<script src="static/app.js"></script>',
                        f'<script>window.ODDITY_STATIC = {json.dumps(stamp)};</script>\n<script src="static/app.js"></script>')
    (out / "index.html").write_text(html)
    (out / "404.html").write_text(html)
    (out / ".nojekyll").write_text("")  # serve files as-is, no Jekyll
    summary = {"files": files, "seconds": round(time.time() - t0, 1), "out": str(out)}
    if verbose:
        print(f"[oddity] static site: {files} data files in {summary['seconds']} s -> {out}")
    return summary
