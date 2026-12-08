"""The web API (FastAPI) + the dashboard's static files.

While the server runs, a background loop snapshots odds and settles finished games
every REFRESH_MINUTES. Odds snapshots are what make line movement and CLV possible.
"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import bets, config, db, explore, ingest, journal, lab, predict, sports
from .research import orchestrator


async def refresh_once() -> dict:
    snap = await asyncio.to_thread(ingest.snapshot_odds)
    preds = await asyncio.to_thread(predict.predict_upcoming, None, 2, True)
    settled = await asyncio.to_thread(journal.settle)
    explore.clear_cache()
    return {**snap, "predictions": len(preds), "settled": settled}


async def refresh_loop():
    while True:
        try:
            await refresh_once()
        except Exception as e:  # network blips shouldn't kill the server
            print(f"[oddity] refresh failed: {e}")
        await asyncio.sleep(config.REFRESH_MINUTES * 60)


@asynccontextmanager
async def lifespan(app: FastAPI):
    task = asyncio.create_task(refresh_loop())
    yield
    task.cancel()


app = FastAPI(title="Oddity", lifespan=lifespan)


@app.get("/api/status")
def status():
    with db.session() as conn:
        counts = {t: conn.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
                  for t in ("games", "odds_snapshots", "predictions", "settlements", "research_runs", "player_games")}
        models = {k: lab.latest_model(conn, k) for k in sports.SPORTS}
        last = db.get_meta(conn, "last_refresh")
    return {"counts": counts, "last_refresh": last, "research_model": config.RESEARCH_MODEL,
            "default_sport": sports.DEFAULT,
            "sports": [{"key": s.key, "name": s.name, "unit": s.unit} for s in sports.SPORTS.values()],
            "models": {k: {f: m[f] for f in ("version", "trained_through", "logistic_explained",
                                              "ensemble_explained", "n_train")} if m else None
                       for k, m in models.items()}}


@app.post("/api/refresh")
async def refresh():
    return await refresh_once()


@app.get("/api/slate")
def slate(sport: str = sports.DEFAULT, days: int = 2):
    return predict.predict_upcoming(sport, days=days, save=False)


@app.get("/api/game/{game_id}")
def game(game_id: int):
    item = predict.predict_game(game_id)
    with db.session() as conn:
        g = conn.execute("SELECT * FROM games WHERE game_id=?", (game_id,)).fetchone()
        if not g:
            raise HTTPException(404, "unknown game")
        history = [dict(r) for r in conn.execute(
            "SELECT book, home_dec, away_dec, captured_at FROM odds_snapshots WHERE game_id=? ORDER BY captured_at",
            (game_id,))]
        preds = [dict(r) for r in conn.execute(
            "SELECT id, made_at, model_version, p_home, fair_home, pick, pick_dec, stake FROM predictions "
            "WHERE game_id=? ORDER BY made_at", (game_id,))]
        runs = [dict(r) for r in conn.execute(
            "SELECT run_id, status, created_at FROM research_runs WHERE game_id=? ORDER BY run_id DESC", (game_id,))]
    return {"game": dict(g), "prediction": item, "odds_history": history, "journal": preds, "research_runs": runs}


class ResearchRequest(BaseModel):
    query: str | None = None
    game_id: int | None = None
    sport: str | None = None


_tasks: set = set()


@app.post("/api/research")
async def research(req: ResearchRequest):
    try:
        item = await asyncio.to_thread(orchestrator.resolve, req.query, req.game_id, req.sport)
    except ValueError as e:
        raise HTTPException(400, str(e))
    g = item["game"]
    run_id = orchestrator.create_run(req.query or f"{g['away']} at {g['home']}", g.get("game_id"), item["sport"])

    async def job():
        try:
            await orchestrator.run(None, g.get("game_id"), run_id=run_id) if g.get("game_id") else \
                await orchestrator.run(req.query, None, run_id=run_id)
        except Exception as e:
            orchestrator.save_run(run_id, g.get("game_id"), f"Research failed: {e}", "error", str(e), [])

    task = asyncio.create_task(job())
    _tasks.add(task)
    task.add_done_callback(_tasks.discard)
    return {"run_id": run_id, "prediction": item}


@app.get("/api/research")
def research_list():
    return orchestrator.list_runs()


@app.get("/api/research/{run_id}")
def research_get(run_id: int):
    run = orchestrator.get_run(run_id)
    if not run:
        raise HTTPException(404, "unknown run")
    return run


@app.get("/api/backtest")
def backtest(sport: str = sports.DEFAULT):
    with db.session() as conn:
        row = conn.execute("SELECT * FROM backtests WHERE sport=? ORDER BY id DESC LIMIT 1", (sport,)).fetchone()
    return {"model_version": row["model_version"], "created_at": row["created_at"],
            **json.loads(row["summary_json"])} if row else {"error": "run `python -m oddity train` first"}


@app.post("/api/train")
async def train(sport: str = sports.DEFAULT):
    result = await asyncio.to_thread(lab.train, sport, False)
    explore.clear_cache()
    return {"version": result["version"]}


@app.get("/api/ratings")
def ratings(sport: str = sports.DEFAULT):
    return predict.ratings(sport)


@app.get("/api/journal")
def journal_view(sport: str | None = None):
    return journal.performance(sport)


app.mount("/static", StaticFiles(directory=config.WEB_DIR), name="static")


class BetIn(BaseModel):
    game_id: int | None = None
    side: str | None = None
    price: float | None = None   # decimal (1.91) or American (-110)
    stake: float | None = None
    note: str | None = None


@app.get("/api/bets")
def bets_list(sport: str | None = None):
    """Your paper bets (editable), with settlement and totals."""
    return bets.ledger(sport)


@app.post("/api/bets")
def bets_create(b: BetIn):
    if b.game_id is None or b.side is None or b.price is None or b.stake is None:
        raise HTTPException(400, "give game_id, side, price and stake")
    try:
        return bets.create(b.game_id, b.side, b.price, b.stake, b.note or "")
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.patch("/api/bets/{bet_id}")
def bets_update(bet_id: int, b: BetIn):
    try:
        return bets.update(bet_id, side=b.side, price=b.price, stake=b.stake, note=b.note)
    except LookupError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/bets/{bet_id}")
def bets_delete(bet_id: int):
    if not bets.delete(bet_id):
        raise HTTPException(404, "unknown bet")
    return {"deleted": bet_id}


@app.get("/api/teams")
def teams(sport: str = sports.DEFAULT):
    """Team list with logos and colours, for search suggestions and badges."""
    b = explore.brand(sport)
    with db.session() as conn:
        names = explore._real_teams(conn, sport)
    return [{"team": k, "name": v, "brand": b.get(k)} for k, v in sorted(names.items(), key=lambda x: x[1])]


@app.get("/api/search")
def search(q: str, sport: str = sports.DEFAULT):
    return explore.search(q, sport)


@app.get("/api/team")
def team(abbr: str, sport: str = sports.DEFAULT):
    return explore.team_profile(sport, abbr.upper())


@app.get("/api/tonight")
def tonight(sport: str = sports.DEFAULT):
    return explore.tonight(sport)


@app.get("/api/matchup")
def matchup(sport: str | None = None, a: str | None = None, b: str | None = None, game_id: int | None = None):
    """The dossier: pass a game_id, or two teams ('a' visits 'b' when no game is scheduled)."""
    if game_id is None and not (a and b):
        raise HTTPException(400, "give game_id, or a and b")
    try:
        return explore.matchup(sport, a, b, game_id)
    except ValueError as e:
        raise HTTPException(404, str(e))


@app.get("/")
def index():
    return FileResponse(config.WEB_DIR / "index.html")
