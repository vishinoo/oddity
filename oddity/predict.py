"""The live pipeline for upcoming games (HOW_THE_CODE_WORKS §10):

  history -> features (point-in-time, + tonight's injury report) -> Elo / score model / logistic
          -> ensemble -> market (best price, de-vigged consensus) -> EV, edge -> paper pick
          -> saved to the prediction journal
"""
from __future__ import annotations

import json
import re
from statistics import NormalDist
from datetime import datetime, timedelta, timezone

from . import config, db, lab, market, sports
from .db import parse_time
from .features import FeatureBuilder
from .ingest import latest_odds
from .models import Ensemble, EloModel, LogisticModel, score_model

UPCOMING = {"FUT", "PRE"}


class Engine:
    """One sport's trained model stack, loaded from its latest model version."""

    def __init__(self, sport: sports.Sport, params: dict):
        self.sport = sport
        self.version = params["version"]
        self.elo = EloModel(sport)
        self.scorer = score_model(sport)
        self.logistic = LogisticModel(params["logistic"], names=params.get("logistic_names"))
        self.ensemble = Ensemble(params["ensemble"])

    @classmethod
    def load(cls, conn, sport_key: str) -> "Engine":
        sport = sports.get(sport_key)
        params = lab.latest_model(conn, sport.key)
        if params is None:
            lab.train(sport.key, verbose=False)
            params = lab.latest_model(conn, sport.key)
        return cls(sport, params)

    def run(self, f: dict) -> dict:
        score = self.scorer.markets(f)
        members = {"elo": self.elo.predict(f), "score": score["p_home"], "logistic": self.logistic.predict(f)}
        p = self.ensemble.predict(members)
        if score["kind"] == "normal":
            # Price spreads from the ensemble's view of the margin, not the score model's alone
            # (CONCEPTS §7i): margin = sd x z, where z is the normal quantile of the win probability.
            z = NormalDist().inv_cdf(min(max(p, 1e-6), 1 - 1e-6))
            score = dict(self.scorer.markets(f, margin=self.sport.margin_sd * z), score_model_margin=score["margin"])
        return {**members, "p_home": p, "score_markets": score}


def price_game(conn, game_id: int, p_home: float) -> dict:
    """Compare our probability with every book's price (CONCEPTS §2-4)."""
    raw = latest_odds(conn, game_id)
    odds = market.drop_outlier_books(raw)
    if not odds:
        return {"books": [], "ignored_books": [], "fair_home": None, "pick": None}
    fair_home = market.consensus_fair_prob([(o["home_dec"], o["away_dec"]) for o in odds])
    best_h = max(odds, key=lambda o: o["home_dec"])
    best_a = max(odds, key=lambda o: o["away_dec"])
    sides = {
        "home": {"p": p_home, "fair": fair_home, "dec": best_h["home_dec"], "book": best_h["book"]},
        "away": {"p": 1 - p_home, "fair": 1 - fair_home, "dec": best_a["away_dec"], "book": best_a["book"]},
    }
    for s in sides.values():
        s["ev"] = market.expected_value(s["p"], s["dec"])
        s["edge"] = s["p"] - s["fair"]
        s["kelly"] = market.kelly(s["p"], s["dec"])
    pick, stake = None, None
    candidates = [k for k, s in sides.items() if s["ev"] >= config.MIN_EV and s["edge"] >= config.MIN_EDGE]
    if candidates:
        pick = max(candidates, key=lambda k: sides[k]["ev"])
        frac = min(sides[pick]["kelly"] * config.KELLY_FRACTION, config.MAX_STAKE_PCT)
        stake = round(frac * config.PAPER_BANKROLL, 2)
    biggest = max(s["edge"] for s in sides.values())
    warning = None
    if biggest > config.SUSPICIOUS_EDGE:
        warning = (f"Oddity disagrees with the market by {biggest:.0%}. Gaps this large usually mean the "
                   "model is missing something (injury, lineup, news). Research it before trusting it.")
    lines = {k: odds[0].get(k) for k in ("spread", "total") if odds[0].get(k) is not None}
    return {"books": odds, "ignored_books": [o["book"] for o in raw if o not in odds],
            "fair_home": fair_home, "sides": sides, "pick": pick, "stake": stake,
            "warning": warning, "lines": lines}


def _team_names(conn, sport: str) -> dict:
    return {r["abbrev"]: dict(r) for r in conn.execute("SELECT * FROM teams WHERE sport=?", (sport,))}


def _player_names(conn) -> dict[int, str]:
    return {r[0]: r[1] for r in conn.execute("SELECT player_id, name FROM player_games GROUP BY player_id")}


def _live_injuries(sport: str) -> dict[int, float]:
    if sport != "nba":
        return {}
    from .sources import espn_nba
    try:
        return {i["athlete_id"]: i["play_prob"] for i in espn_nba.fetch_injuries() if i.get("athlete_id")}
    except Exception as e:  # injuries are a bonus; never block predictions on them
        print(f"[oddity] injury report unavailable: {e}")
        return {}


def _builder(conn, sport: sports.Sport, live: bool) -> FeatureBuilder:
    fb = FeatureBuilder(sport)
    fb.players_by_game = lab.load_players(conn, sport.key)
    if live:
        fb.injuries = _live_injuries(sport.key)
    return fb


def _run_with_notes(fb: FeatureBuilder, games: list[dict]) -> list[dict]:
    """FeatureBuilder.run, keeping each game's lineup notes (who is missing / back) alongside it."""
    rows = fb.run(games)
    for r in rows:
        r["_notes"] = fb.notes.get(r["game_id"], {})
    return rows


def _item(r: dict, engine: Engine, names: dict, pnames: dict) -> dict:
    pred = engine.run(r["features"])
    notes = {side: [dict(n, name=pnames.get(n["player_id"], str(n["player_id"]))) for n in lst]
             for side, lst in (r.get("_notes") or {}).items()}
    return {"sport": engine.sport.key,
            "game": {k: r.get(k) for k in ("game_id", "start_time", "home", "away", "venue", "state", "neutral")},
            "home_name": names.get(r["home"], {}).get("name", r["home"]),
            "away_name": names.get(r["away"], {}).get("name", r["away"]),
            "model_version": engine.version, "features": r["features"],
            **{k: pred[k] for k in ("elo", "score", "logistic", "p_home")},
            "score_markets": pred["score_markets"], "lineup_notes": notes}


def predict_upcoming(sport: str | None = None, days: int = 2, save: bool = True) -> list[dict]:
    """Predictions for every upcoming game in the next `days` days, for one sport or all."""
    keys = [sport] if sport else list(sports.SPORTS)
    now = datetime.now(timezone.utc)
    out = []
    with db.session() as conn:
        pnames = _player_names(conn)
        for key in keys:
            if not conn.execute("SELECT 1 FROM games WHERE sport=? LIMIT 1", (key,)).fetchone():
                continue
            engine = Engine.load(conn, key)
            fb = _builder(conn, engine.sport, live=True)
            names = _team_names(conn, key)
            for r in _run_with_notes(fb, lab.load_games(conn, key)):
                start = parse_time(r["start_time"])
                if r["state"] not in UPCOMING or r["game_type"] == 1:
                    continue
                if not (now - timedelta(minutes=15) <= start <= now + timedelta(days=days)):
                    continue
                item = _item(r, engine, names, pnames)
                item["market"] = price_game(conn, r["game_id"], item["p_home"])
                if save and start > now:
                    item["prediction_id"] = _journal(conn, item)
                out.append(item)
    return sorted(out, key=lambda i: i["game"]["start_time"])


def _journal(conn, item: dict) -> int:
    """Append to the prediction journal, unless nothing changed since the last entry."""
    m, s = item["market"], item["market"].get("sides", {})
    row = {
        "sport": item["sport"], "game_id": item["game"]["game_id"], "made_at": db.now_iso(),
        "model_version": item["model_version"],
        "p_elo": item["elo"], "p_score": item["score"], "p_logistic": item["logistic"],
        "p_home": item["p_home"], "exp_home": item["score_markets"]["exp_home"],
        "exp_away": item["score_markets"]["exp_away"], "fair_home": m.get("fair_home"),
        "best_home_dec": s.get("home", {}).get("dec"), "best_home_book": s.get("home", {}).get("book"),
        "best_away_dec": s.get("away", {}).get("dec"), "best_away_book": s.get("away", {}).get("book"),
        "ev_home": s.get("home", {}).get("ev"), "ev_away": s.get("away", {}).get("ev"),
        "pick": m.get("pick"), "pick_dec": s[m["pick"]]["dec"] if m.get("pick") else None,
        "stake": m.get("stake"), "features_json": json.dumps(item["features"]),
    }
    last = conn.execute("SELECT * FROM predictions WHERE game_id=? ORDER BY made_at DESC LIMIT 1",
                        (row["game_id"],)).fetchone()
    same = last is not None and all(
        last[k] == row[k] if not isinstance(row[k], float) else last[k] is not None and abs(last[k] - row[k]) < 1e-9
        for k in ("model_version", "p_home", "best_home_dec", "best_away_dec", "pick"))
    if same:
        return last["id"]
    cols = ",".join(row)
    cur = conn.execute(f"INSERT INTO predictions({cols}) VALUES({','.join('?' * len(row))})", list(row.values()))
    return cur.lastrowid


# ---------------------------------------------------------------------------
# Matchup lookup: "Lakers vs Celtics" -> a scheduled game (or a hypothetical one)
# ---------------------------------------------------------------------------

ALIASES = {
    "nhl": {"leafs": "TOR", "habs": "MTL", "sens": "OTT", "pens": "PIT", "caps": "WSH", "bolts": "TBL",
            "canes": "CAR", "jackets": "CBJ", "preds": "NSH", "hawks": "CHI", "wings": "DET", "avs": "COL",
            "knights": "VGK", "kraken": "SEA", "isles": "NYI", "nucks": "VAN"},
    "nba": {"sixers": "PHI", "76ers": "PHI", "cavs": "CLE", "mavs": "DAL", "wolves": "MIN", "blazers": "POR",
            "dubs": "GS", "warriors": "GS", "knicks": "NY", "nets": "BKN", "pels": "NO", "spurs": "SA",
            "thunder": "OKC", "celts": "BOS", "lakers": "LAL", "clips": "LAC"},
}


def resolve_team(conn, sport: str, text: str) -> str | None:
    t = text.strip().lower().removeprefix("the ")
    if not t:
        return None
    if t in ALIASES.get(sport, {}):
        return ALIASES[sport][t]
    rows = list(conn.execute("SELECT * FROM teams WHERE sport=?", (sport,)))
    for r in rows:
        if t in (r["abbrev"].lower(), r["nickname"].lower(), r["name"].lower()):
            return r["abbrev"]
    for r in rows:
        if t in r["name"].lower():
            return r["abbrev"]
    return None


def parse_matchup(conn, query: str, sport: str | None = None) -> tuple[str | None, str | None, str | None]:
    """Returns (sport, team_a, team_b). 'A at B' means B is home."""
    q = query.strip()
    m = re.match(r"^(nba|nhl)\s*[:\-]?\s+(.*)$", q, flags=re.I)
    if m:
        sport, q = m.group(1).lower(), m.group(2)
    parts = re.split(r"\s+(?:vs\.?|v\.?|at|@|versus|-)\s+", q, flags=re.I)
    if len(parts) != 2:
        return None, None, None
    candidates = [sport] if sport else [sports.DEFAULT] + [k for k in sports.SPORTS if k != sports.DEFAULT]
    found = []
    for key in candidates:
        a, b = resolve_team(conn, key, parts[0]), resolve_team(conn, key, parts[1])
        if a and b and a != b:
            found.append((key, a, b))
    if not found:
        return None, None, None
    # Names like "Kings" or "Panthers" exist in two leagues: prefer one with a game scheduled.
    for key, a, b in found:
        if find_game(conn, key, a, b):
            return key, a, b
    return found[0]


def find_game(conn, sport: str, a: str, b: str) -> dict | None:
    now = datetime.now(timezone.utc) - timedelta(hours=6)
    row = conn.execute(
        """SELECT * FROM games WHERE sport=? AND ((home=? AND away=?) OR (home=? AND away=?))
           AND start_time >= ? AND game_type IN (2,3) ORDER BY start_time LIMIT 1""",
        (sport, a, b, b, a, now.isoformat())).fetchone()
    return dict(row) if row else None


def predict_game(game_id: int) -> dict | None:
    with db.session() as conn:
        row = conn.execute("SELECT sport FROM games WHERE game_id=?", (game_id,)).fetchone()
    if not row:
        return None
    for item in predict_upcoming(row["sport"], days=30, save=False):
        if item["game"]["game_id"] == game_id:
            return item
    return None


def predict_hypothetical(sport: str, home: str, away: str) -> dict:
    """No game scheduled: price it as if played now at `home`'s arena."""
    now = datetime.now(timezone.utc)
    with db.session() as conn:
        engine = Engine.load(conn, sport)
        fb = _builder(conn, engine.sport, live=True)
        games = [g for g in lab.load_games(conn, sport) if parse_time(g["start_time"]) <= now]
        fb.run(games)
        fb.flush(now)
        season = games[-1]["season"] if games else 0
        f = fb.features_for({"home": home, "away": away, "season": season, "game_id": None}, now)
        r = {"home": home, "away": away, "game_id": None, "start_time": None, "state": "FUT",
             "features": f, "_notes": {"home": fb.last_notes_home, "away": fb.last_notes_away}}
        item = _item(r, engine, _team_names(conn, sport), _player_names(conn))
    item["game"]["hypothetical"] = True
    item["market"] = {"books": [], "ignored_books": [], "fair_home": None, "pick": None}
    return item


def ratings(sport: str = sports.DEFAULT) -> list[dict]:
    """Current Elo and scoring rates for every active team."""
    now = datetime.now(timezone.utc)
    with db.session() as conn:
        engine = Engine.load(conn, sport)
        fb = _builder(conn, engine.sport, live=False)
        games = [g for g in lab.load_games(conn, sport) if parse_time(g["start_time"]) <= now]
        names = _team_names(conn, sport)
    fb.run(games)
    fb.flush(now)
    season = games[-1]["season"] if games else None
    digits = 1 if engine.sport.unit == "points" else 2
    out = [{"team": k, "name": names.get(k, {}).get("name", k), "elo": round(t.elo, 1),
            "gf": round(t.gf or 0, digits), "ga": round(t.ga or 0, digits),
            "games": t.games, "form": f"{sum(t.recent)}-{len(t.recent) - sum(t.recent)}"}
           for k, t in fb.teams.items() if t.season == season and t.games > 0]
    return sorted(out, key=lambda x: -x["elo"])
