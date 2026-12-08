"""Pull data from each league's source into the database.

- ingest_season: historical games and scores (used to train and backtest models)
- snapshot_odds: current prices for upcoming games, appended as new rows every time
"""
from __future__ import annotations

import json
from collections import Counter
from datetime import date, datetime, timedelta, timezone

from . import db, sports
from .sources import espn_nba, nhl

SOURCES = {"nba": espn_nba, "nhl": nhl}


def current_season(today: date | None = None) -> int:
    today = today or datetime.now(timezone.utc).date()
    start = today.year if today.month >= 8 else today.year - 1
    return start * 10000 + start + 1


def upsert_games(conn, games: list[dict]) -> int:
    stamp = db.now_iso()
    for g in games:
        for t in g["teams"]:
            conn.execute(
                "INSERT INTO teams(sport, abbrev, name, nickname) VALUES(?,?,?,?) "
                "ON CONFLICT(sport, abbrev) DO UPDATE SET nickname=excluded.nickname, "
                "name=CASE WHEN length(excluded.name) > length(teams.name) THEN excluded.name ELSE teams.name END",
                (g["sport"], t["abbrev"], t["name"], t["nickname"]),
            )
        row = {**g, "updated_at": stamp, "neutral": g.get("neutral", 0),
               "stats_json": json.dumps(g["stats"]) if g.get("stats") else None}
        conn.execute(
            """INSERT INTO games(game_id, sport, season, game_type, start_time, home, away, venue, state,
                                 home_score, away_score, last_period, neutral, stats_json, updated_at)
               VALUES(:game_id,:sport,:season,:game_type,:start_time,:home,:away,:venue,:state,
                      :home_score,:away_score,:last_period,:neutral,:stats_json,:updated_at)
               ON CONFLICT(game_id) DO UPDATE SET
                 start_time=excluded.start_time, state=excluded.state,
                 home_score=excluded.home_score, away_score=excluded.away_score,
                 last_period=excluded.last_period, neutral=excluded.neutral,
                 stats_json=COALESCE(excluded.stats_json, games.stats_json),
                 updated_at=excluded.updated_at""",
            row,
        )
    return len(games)


def drop_exhibitions(games: list[dict]) -> list[dict]:
    """All-star and exhibition 'teams' play once or twice a season; real teams play dozens."""
    count = Counter()
    for g in games:
        count[g["home"]] += 1
        count[g["away"]] += 1
    return [g for g in games if count[g["home"]] >= 10 and count[g["away"]] >= 10]


def ingest_season(sport: str, season: int, verbose: bool = True) -> int:
    def progress(day):
        if verbose:
            print(f"  {sport.upper()} {season}: {day}", end="\r", flush=True)
    games = drop_exhibitions(SOURCES[sport].fetch_season(season, on_progress=progress))
    with db.session() as conn:
        n = upsert_games(conn, games)
    if verbose:
        print(f"  {sport.upper()} {season}: {n} games            ")
    return n


def ingest_history(sport: str, verbose: bool = True) -> None:
    spec = sports.get(sport)
    for season in sorted(set(spec.seasons) | {current_season()}):
        ingest_season(sport, season, verbose)


def snapshot_odds(sport: str | None = None, days_ahead: int = 2) -> dict:
    """Record current prices for games today and the next few days, for one or all sports.
    Also refreshes scores for those days (and yesterday, to catch late finishes)."""
    today = datetime.now(timezone.utc).date()
    keys = [sport] if sport else list(SOURCES)
    n_games = n_odds = 0
    stamp = db.now_iso()
    with db.session() as conn:
        for key in keys:
            for offset in range(-1, days_ahead + 1):
                try:
                    games, odds = SOURCES[key].fetch_scoreboard(today + timedelta(days=offset))
                except Exception as e:  # one league's outage shouldn't stop the others
                    print(f"[oddity] {key} scoreboard failed: {e}")
                    continue
                known = {r[0] for r in conn.execute("SELECT abbrev FROM teams WHERE sport=?", (key,))}
                games = [g for g in games if not known or (g["home"] in known and g["away"] in known)]
                n_games += upsert_games(conn, games)
                ids = {g["game_id"] for g in games}
                for o in odds:
                    if o["game_id"] not in ids:
                        continue
                    conn.execute(
                        "INSERT INTO odds_snapshots(game_id, book, home_dec, away_dec, spread, total, captured_at) "
                        "VALUES(?,?,?,?,?,?,?)",
                        (o["game_id"], o["book"], o["home_dec"], o["away_dec"],
                         o.get("spread"), o.get("total"), stamp),
                    )
                    n_odds += 1
        db.set_meta(conn, "last_refresh", stamp)
    return {"games": n_games, "odds_rows": n_odds, "at": stamp}


def latest_odds(conn, game_id: int, before: str | None = None) -> list[dict]:
    """Most recent price from each book, optionally only snapshots taken before a time."""
    rows = conn.execute(
        """SELECT o.* FROM odds_snapshots o
           JOIN (SELECT book, MAX(captured_at) AS t FROM odds_snapshots
                 WHERE game_id=? AND (? IS NULL OR captured_at < ?) GROUP BY book) last
             ON o.book=last.book AND o.captured_at=last.t
           WHERE o.game_id=?""",
        (game_id, before, before, game_id),
    ).fetchall()
    return [dict(r) for r in rows]


def ingest_players(sport: str = "nba", verbose: bool = True) -> int:
    """Fetch player box scores for every finished game that doesn't have them yet."""
    if sport != "nba":
        return 0
    from concurrent.futures import ThreadPoolExecutor
    with db.session() as conn:
        todo = [r[0] for r in conn.execute(
            """SELECT game_id FROM games WHERE sport='nba' AND state='FINAL' AND game_type IN (2,3)
               AND game_id NOT IN (SELECT DISTINCT game_id FROM player_games) ORDER BY start_time""")]
    if verbose:
        print(f"  fetching player box scores for {len(todo)} games...")
    done = 0
    for i in range(0, len(todo), 200):
        batch = todo[i:i + 200]
        with ThreadPoolExecutor(max_workers=8) as pool:
            results = list(pool.map(lambda gid: _safe_players(gid), batch))
        with db.session() as conn:
            for rows in results:
                conn.executemany(
                    """INSERT OR REPLACE INTO player_games(game_id, team, player_id, name, starter, played, minutes,
                       game_score, plus_minus, reason) VALUES(:game_id,:team,:player_id,:name,:starter,:played,
                       :minutes,:game_score,:plus_minus,:reason)""", rows)
        done += len(batch)
        if verbose:
            print(f"  players: {done}/{len(todo)}", end="\r", flush=True)
    if verbose:
        print()
    return done


def _safe_players(game_id: int) -> list[dict]:
    try:
        return espn_nba.fetch_players(game_id)
    except Exception:
        return []
