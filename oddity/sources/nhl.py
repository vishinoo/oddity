"""Client for the free public NHL API (api-web.nhle.com). No key needed.

Two endpoints do almost everything:
  /schedule/{date}  -> a week of games, with final scores once played
  /score/{date}     -> one day of games, with live moneyline odds from several books
"""
from __future__ import annotations

import time
from datetime import date, timedelta

import httpx

from .. import config
from ..market import overround, parse_odds

_client = httpx.Client(base_url=config.NHL_WEB, timeout=20, follow_redirects=True,
                       headers={"User-Agent": "oddity-research/0.1"})


def _get(path: str) -> dict:
    for attempt in range(4):
        try:
            r = _client.get(path)
            if r.status_code == 429:
                time.sleep(2 ** attempt)
                continue
            r.raise_for_status()
            return r.json()
        except httpx.TransportError:
            if attempt == 3:
                raise
            time.sleep(2 ** attempt)
    raise RuntimeError(f"NHL API kept rate-limiting {path}")


def _team(t: dict) -> dict:
    nickname = (t.get("commonName") or t.get("name") or {}).get("default", t["abbrev"])
    place = (t.get("placeName") or {}).get("default", "")
    return {"abbrev": t["abbrev"], "nickname": nickname,
            "name": f"{place} {nickname}".strip()}


def parse_game(g: dict) -> dict:
    home, away = g["homeTeam"], g["awayTeam"]
    return {
        "sport": "nhl",
        "game_id": g["id"],
        "season": g["season"],
        "game_type": g["gameType"],
        "start_time": g["startTimeUTC"],
        "home": home["abbrev"],
        "away": away["abbrev"],
        "venue": (g.get("venue") or {}).get("default"),
        "state": g["gameState"],
        "home_score": home.get("score"),
        "away_score": away.get("score"),
        "last_period": (g.get("gameOutcome") or {}).get("lastPeriodType"),
        "neutral": 1 if g.get("neutralSite") else 0,
        "stats": None,
        "teams": [_team(home), _team(away)],
    }


def fetch_week(day: date) -> dict:
    return _get(f"/schedule/{day.isoformat()}")


def fetch_season(season: int, on_progress=None) -> list[dict]:
    """Every game of a season (preseason through playoffs), walking week by week."""
    start_year = season // 10000
    first = fetch_week(date(start_year, 10, 1))
    begin = date.fromisoformat(first.get("preSeasonStartDate") or first["regularSeasonStartDate"])
    end = date.fromisoformat(first.get("playoffEndDate") or first["regularSeasonEndDate"])
    games, day = [], begin
    while day <= end:
        week = fetch_week(day)
        for d in week["gameWeek"]:
            games.extend(parse_game(g) for g in d["games"] if g["season"] == season)
        if on_progress:
            on_progress(day)
        nxt = week.get("nextStartDate")
        day = date.fromisoformat(nxt) if nxt else day + timedelta(days=7)
    return games


def fetch_scoreboard(day: date) -> tuple[list[dict], list[dict]]:
    """Games for one day plus each game's moneyline prices.

    Returns (games, odds) where odds rows are {game_id, book, home_dec, away_dec}.
    Prices are filtered to two-way markets with a sane margin: some partners quote
    3-way regulation markets in the same field, which would look like free money.
    """
    data = _get(f"/score/{day.isoformat()}")
    books = {p["partnerId"]: p["name"] for p in data.get("oddsPartners", [])}
    games, odds = [], []
    for g in data.get("games", []):
        games.append(parse_game(g))
        home_odds = {o["providerId"]: o["value"] for o in g["homeTeam"].get("odds") or []}
        away_odds = {o["providerId"]: o["value"] for o in g["awayTeam"].get("odds") or []}
        for pid in home_odds.keys() & away_odds.keys():
            try:
                h, a = parse_odds(home_odds[pid]), parse_odds(away_odds[pid])
            except ValueError:
                continue
            if h <= 1 or a <= 1 or not (1.0 <= overround(h, a) <= config.MAX_OVERROUND):
                continue
            odds.append({"game_id": g["id"], "book": books.get(pid, f"book{pid}"),
                         "home_dec": round(h, 4), "away_dec": round(a, 4)})
    return games, odds
