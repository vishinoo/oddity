"""Search and the matchup dossier: everything Oddity knows about a game, in one place.

- `brand`    team logos and colours (ESPN's public team list, cached for a week)
- `search`   free text -> teams, a matchup, upcoming and recent games
- `team_profile`  record, splits, streak, last 10, scoring, rank, next games
- `matchup`  prediction + market + both profiles + head-to-head + odds history + research

Nothing here invents a number: it only gathers what the models, the market and the
database already hold, so the dossier stays consistent with the board.
"""
from __future__ import annotations

import json
import subprocess
import time
import unicodedata
from datetime import datetime, timedelta, timezone

import httpx

from . import bets, db, predict, sports
from .db import parse_time

ESPN_TEAMS = {"nba": "basketball/nba", "nhl": "hockey/nhl"}
BRAND_TTL = 7 * 24 * 3600
_cache: dict[tuple, tuple[float, object]] = {}


def _cached(key: tuple, ttl: float, fn):
    """Tiny in-process cache: the model pass takes ~1-2 s, and search calls it often."""
    hit = _cache.get(key)
    if hit and time.time() - hit[0] < ttl:
        return hit[1]
    value = fn()
    _cache[key] = (time.time(), value)
    return value


def clear_cache() -> None:
    """Called after each odds refresh and each retrain, so the dossier never shows stale prices."""
    _cache.clear()


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s or "").encode("ascii", "ignore").decode().lower()
    return " ".join(s.replace(".", "").split())


# ---------------------------------------------------------------- branding

def _real_teams(conn, sport: str) -> dict[str, str]:
    """Teams with at least 10 games (drops all-star and international exhibition sides)."""
    rows = conn.execute(
        """SELECT t.abbrev, t.name FROM teams t WHERE t.sport=? AND
           (SELECT COUNT(*) FROM games g WHERE g.sport=t.sport AND (g.home=t.abbrev OR g.away=t.abbrev)) >= 10""",
        (sport,))
    return {r["abbrev"]: r["name"] for r in rows}


def match_brand(ours: dict[str, str], espn: list[dict]) -> dict[str, dict]:
    """Match ESPN's team list to our abbreviations by full name, then nickname, then abbreviation."""
    by_name = {_norm(t["displayName"]): t for t in espn}
    by_nick = {_norm(t.get("name", "")): t for t in espn}
    by_abbr = {t["abbreviation"].upper(): t for t in espn}
    out = {}
    for abbr, name in ours.items():
        t = by_name.get(_norm(name)) or by_nick.get(_norm(name).split(" ")[-1]) or by_abbr.get(abbr)
        if not t:
            continue
        logos = {tuple(l.get("rel", [])): l["href"] for l in t.get("logos", [])}
        out[abbr] = {
            "logo": logos.get(("full", "default")) or next(iter(logos.values()), None),
            "logo_dark": logos.get(("full", "dark")) or logos.get(("full", "default")),
            "color": "#" + (t.get("color") or "666666"),
            "alt": "#" + (t.get("alternateColor") or "999999"),
            "short": t.get("shortDisplayName") or t.get("name"),
        }
    return out


def brand(sport: str) -> dict[str, dict]:
    with db.session() as conn:
        raw = db.get_meta(conn, f"brand_{sport}")
        if raw:
            saved = json.loads(raw)
            if time.time() - saved.get("at", 0) < BRAND_TTL and saved.get("teams"):
                return saved["teams"]
        ours = _real_teams(conn, sport)
    url = f"https://site.api.espn.com/apis/site/v2/sports/{ESPN_TEAMS[sport]}/teams"
    try:
        try:
            r = httpx.get(url, timeout=15)
            r.raise_for_status()
            data = r.json()
        except Exception:  # ESPN sometimes refuses httpx; curl gets through (see espn_nba._get_summary)
            data = json.loads(subprocess.run(["curl", "-sf", "--compressed", "--max-time", "15", url],
                                             capture_output=True, check=True, text=True).stdout)
        espn = [x["team"] for x in data["sports"][0]["leagues"][0]["teams"]]
    except Exception as e:  # logos are decoration: never fail a page over them
        print(f"[oddity] team branding unavailable: {e}")
        return json.loads(raw)["teams"] if raw else {}
    teams = match_brand(ours, espn)
    with db.session() as conn:
        db.set_meta(conn, f"brand_{sport}", json.dumps({"at": time.time(), "teams": teams}))
    return teams


# ---------------------------------------------------------------- team profiles

def summarize_team(abbr: str, finals: list[dict], season: int | None) -> dict:
    """Record, splits, streak and last 10 from finished games (oldest first)."""
    mine = [g for g in finals if abbr in (g["home"], g["away"]) and g["home_score"] is not None
            and g["home_score"] != g["away_score"]]
    this = [g for g in mine if season is None or g["season"] == season]

    def row(g):
        home = g["home"] == abbr
        us, them = (g["home_score"], g["away_score"]) if home else (g["away_score"], g["home_score"])
        return {"game_id": g["game_id"], "date": g["start_time"], "opp": g["away"] if home else g["home"],
                "home": home, "us": us, "them": them, "won": us > them, "ot": g.get("last_period") not in (None, "REG")}

    rows = [row(g) for g in this]
    wins = sum(r["won"] for r in rows)
    home_rows, away_rows = [r for r in rows if r["home"]], [r for r in rows if not r["home"]]
    streak, kind = 0, None
    for r in reversed(rows):
        if kind is None:
            kind = r["won"]
        if r["won"] != kind:
            break
        streak += 1
    last10 = rows[-10:]
    n = len(rows) or 1
    return {
        "record": [wins, len(rows) - wins],
        "home_record": [sum(r["won"] for r in home_rows), sum(not r["won"] for r in home_rows)],
        "away_record": [sum(r["won"] for r in away_rows), sum(not r["won"] for r in away_rows)],
        "streak": f"{'W' if kind else 'L'}{streak}" if rows else "–",
        "last10": last10[::-1],
        "last10_record": [sum(r["won"] for r in last10), sum(not r["won"] for r in last10)],
        "ppg": round(sum(r["us"] for r in rows) / n, 1),
        "opp_ppg": round(sum(r["them"] for r in rows) / n, 1),
        "margin": round(sum(r["us"] - r["them"] for r in rows) / n, 1),
        "games": len(rows),
    }


def _finals(conn, sport: str) -> list[dict]:
    return [dict(r) for r in conn.execute(
        """SELECT game_id, season, start_time, home, away, home_score, away_score, last_period FROM games
           WHERE sport=? AND state IN ('FINAL','OFF') AND game_type IN (2,3) ORDER BY start_time""", (sport,))]


def _ratings(sport: str) -> dict[str, dict]:
    rows = _cached(("ratings", sport), 600, lambda: predict.ratings(sport))
    return {r["team"]: dict(r, rank=i + 1) for i, r in enumerate(rows)}


def team_profile(sport: str, abbr: str, conn=None) -> dict:
    own = conn is None
    conn = conn or db.connect()
    try:
        finals = _finals(conn, sport)
        season = finals[-1]["season"] if finals else None
        name = conn.execute("SELECT name FROM teams WHERE sport=? AND abbrev=?", (sport, abbr)).fetchone()
        nxt = [dict(r) for r in conn.execute(
            """SELECT game_id, start_time, home, away FROM games WHERE sport=? AND (home=? OR away=?)
               AND state NOT IN ('FINAL','OFF') AND start_time >= ? ORDER BY start_time LIMIT 3""",
            (sport, abbr, abbr, (datetime.now(timezone.utc) - timedelta(hours=4)).isoformat()))]
    finally:
        if own:
            conn.close()
    rating = _ratings(sport).get(abbr, {})
    return {"team": abbr, "name": name["name"] if name else abbr, "sport": sport,
            **summarize_team(abbr, finals, season), "elo": rating.get("elo"), "rank": rating.get("rank"),
            "teams_ranked": len(_ratings(sport)), "next": nxt, "brand": brand(sport).get(abbr)}


# ---------------------------------------------------------------- search

def _team_hits(conn, sport: str, q: str) -> list[str]:
    qn = _norm(q)
    if not qn:
        return []
    exact = predict.resolve_team(conn, sport, q)
    hits = [exact] if exact else []
    for abbr, name in _real_teams(conn, sport).items():
        n = _norm(name)
        if abbr not in hits and (qn == abbr.lower() or any(w.startswith(qn) for w in n.split()) or (len(qn) > 3 and qn in n)):
            hits.append(abbr)
    return hits


def _game_row(g: dict, names: dict) -> dict:
    return {"game_id": g["game_id"], "sport": g["sport"], "start_time": g["start_time"], "state": g["state"],
            "home": g["home"], "away": g["away"], "home_score": g["home_score"], "away_score": g["away_score"],
            "home_name": names.get(g["home"], g["home"]), "away_name": names.get(g["away"], g["away"])}


def search(q: str, sport: str | None = None, limit: int = 8) -> dict:
    """Free text to teams, a matchup, and games. Tries the chosen sport first, then the other."""
    keys = [sport or sports.DEFAULT] + [k for k in sports.SPORTS if k != (sport or sports.DEFAULT)]
    now = datetime.now(timezone.utc).isoformat()
    with db.session() as conn:
        found_sport, a, b = predict.parse_matchup(conn, q, sport)
        teams, games = [], []
        for key in keys:
            names = _real_teams(conn, key)
            hits = [a, b] if (found_sport == key and a and b) else _team_hits(conn, key, q)
            if not hits:
                continue
            marks = ",".join("?" * len(hits))
            if len(hits) >= 2 and found_sport == key:
                where, args = "((home=? AND away=?) OR (home=? AND away=?))", (a, b, b, a)
            else:
                where, args = f"(home IN ({marks}) OR away IN ({marks}))", (*hits, *hits)
            upcoming = conn.execute(
                f"SELECT * FROM games WHERE sport=? AND {where} AND state NOT IN ('FINAL','OFF') AND start_time>=? "
                "AND game_type IN (2,3) ORDER BY start_time LIMIT ?", (key, *args, now[:10], limit))
            recent = conn.execute(
                f"SELECT * FROM games WHERE sport=? AND {where} AND state IN ('FINAL','OFF') AND game_type IN (2,3) "
                "ORDER BY start_time DESC LIMIT ?", (key, *args, limit))
            b_all = brand(key)
            teams += [{"team": h, "sport": key, "name": names.get(h, h), "brand": b_all.get(h)} for h in hits[:6]]
            games += [dict(_game_row(dict(g), names), when="upcoming") for g in upcoming]
            games += [dict(_game_row(dict(g), names), when="recent") for g in recent]
            if teams:
                break
    matchup = {"sport": found_sport, "a": a, "b": b} if found_sport and a and b else None
    return {"query": q, "teams": teams, "matchup": matchup, "games": games}


# ---------------------------------------------------------------- the dossier

def _upcoming(sport: str) -> list[dict]:
    return _cached(("slate", sport), 300, lambda: predict.predict_upcoming(sport, days=14, save=False))


def matchup(sport: str | None = None, a: str | None = None, b: str | None = None, game_id: int | None = None) -> dict:
    """Everything about one game (or a hypothetical meeting) in one response. Cached for two minutes."""
    d = _cached(("matchup", sport, a, b, game_id), 120, lambda: _matchup(sport, a, b, game_id))
    # Your bets change whenever you log or edit one, so they are never cached.
    return {**d, "my_bets": bets.for_game(d["game"]["game_id"]) if d["game"].get("game_id") else []}


def _matchup(sport, a, b, game_id) -> dict:
    with db.session() as conn:
        if game_id is not None:
            g = conn.execute("SELECT * FROM games WHERE game_id=?", (game_id,)).fetchone()
            if not g:
                raise ValueError("unknown game")
            g = dict(g)
            sport, home, away = g["sport"], g["home"], g["away"]
        else:
            sport = sport or sports.DEFAULT
            g = predict.find_game(conn, sport, a, b)
            home, away = (g["home"], g["away"]) if g else (b, a)  # "A at B" / "A vs B": B hosts
    item = None
    if g and g["state"] not in ("FINAL", "OFF"):
        # Price a scheduled game for its own date (rest, back-to-backs), however far out it is.
        days = max(14, (parse_time(g["start_time"]) - datetime.now(timezone.utc)).days + 2)
        slate = _upcoming(sport) if days <= 14 else _cached(
            ("slate", sport, days), 600, lambda: predict.predict_upcoming(sport, days=days, save=False))
        item = next((i for i in slate if i["game"]["game_id"] == g["game_id"]), None)
    if item is None and (not g or g["state"] not in ("FINAL", "OFF")):
        item = predict.predict_hypothetical(sport, home, away)
    with db.session() as conn:
        names = _real_teams(conn, sport)
        h2h = [dict(r) for r in conn.execute(
            """SELECT * FROM games WHERE sport=? AND ((home=? AND away=?) OR (home=? AND away=?))
               AND state IN ('FINAL','OFF') AND game_type IN (2,3) ORDER BY start_time DESC LIMIT 10""",
            (sport, home, away, away, home))]
        odds, runs, box, called = [], [], None, None
        if g:
            box = json.loads(g["stats_json"]) if g.get("stats_json") else None
            # What Oddity wrote down before tip-off, and how it settled (the journal, CONCEPTS §8).
            row = conn.execute(
                """SELECT p.p_home, p.fair_home, p.pick, p.pick_dec, p.made_at, s.pnl, s.clv, s.home_won
                   FROM predictions p LEFT JOIN settlements s ON s.prediction_id = p.id
                   WHERE p.game_id=? AND p.made_at < ? ORDER BY p.made_at DESC LIMIT 1""",
                (g["game_id"], g["start_time"])).fetchone()
            called = dict(row) if row else None
            odds = [dict(r) for r in conn.execute(
                "SELECT book, home_dec, away_dec, spread, total, captured_at FROM odds_snapshots WHERE game_id=? ORDER BY captured_at",
                (g["game_id"],))]
            runs = [dict(r) for r in conn.execute(
                "SELECT run_id, status, created_at FROM research_runs WHERE game_id=? ORDER BY run_id DESC", (g["game_id"],))]
        home_p, away_p = team_profile(sport, home, conn), team_profile(sport, away, conn)
    return {"sport": sport, "game": _game_row(g, names) if g else {"game_id": None, "home": home, "away": away,
                                                                       "home_name": names.get(home, home), "away_name": names.get(away, away),
                                                                       "start_time": None, "state": "FUT", "hypothetical": True},
            "prediction": item, "home": home_p, "away": away_p,
            "h2h": [_game_row(x, names) for x in h2h], "odds_history": odds, "research_runs": runs,
            "box_score": box, "journal": called}


def tonight(sport: str) -> list[dict]:
    """The slate for the home page tiles: the next four days, with branding attached."""
    b = brand(sport)
    cutoff = datetime.now(timezone.utc) + timedelta(days=4)
    items = [i for i in _upcoming(sport) if parse_time(i["game"]["start_time"]) <= cutoff]
    for i in items:
        i["brand"] = {"home": b.get(i["game"]["home"]), "away": b.get(i["game"]["away"])}
    return items
