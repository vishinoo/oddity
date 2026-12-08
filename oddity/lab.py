"""The model lab: walk-forward backtesting, scoring, experiments and training the live model.

Walk-forward (CONCEPTS §9) copies real life: step through history 30 days at a time;
at each step train only on games already finished, then predict the next 30 days.
Every prediction in the backtest was therefore made "out of sample".

The ensemble is trained the same way, on the other models' out-of-sample predictions.
"""
from __future__ import annotations

import json
from datetime import timedelta

import numpy as np

from . import config, db, sports
from .db import parse_time
from .features import FeatureBuilder, home_won
from .models import Ensemble, EloModel, LogisticModel, score_model
from .sports import Sport

RETRAIN_EVERY_DAYS = 30
MODELS = ("baseline", "elo", "score", "logistic", "ensemble")


def load_games(conn, sport: str) -> list[dict]:
    rows = conn.execute("SELECT * FROM games WHERE sport=? ORDER BY start_time, game_id", (sport,))
    return [dict(r) for r in rows]


def load_players(conn, sport: str) -> dict[int, list[dict]]:
    """Player box-score lines grouped by game (NBA only; empty for other sports)."""
    out: dict[int, list[dict]] = {}
    if sport != "nba":
        return out
    for r in conn.execute("SELECT game_id, team, player_id, played, game_score, minutes FROM player_games"):
        out.setdefault(r["game_id"], []).append(dict(r))
    return out


# ---------------------------------------------------------------------------
# Scoring (CONCEPTS §8)
# ---------------------------------------------------------------------------

def brier(p: np.ndarray, y: np.ndarray) -> float:
    return float(np.mean((p - y) ** 2))


def log_loss(p: np.ndarray, y: np.ndarray) -> float:
    p = np.clip(p, 1e-6, 1 - 1e-6)
    return float(-np.mean(y * np.log(p) + (1 - y) * np.log(1 - p)))


def calibration(p: np.ndarray, y: np.ndarray, n_bins: int = 10) -> list[dict]:
    """Equal-count bins: each dot on the chart holds the same number of games."""
    order = np.argsort(p)
    out = []
    for chunk in np.array_split(order, n_bins):
        if len(chunk):
            out.append({"n": int(len(chunk)), "predicted": round(float(p[chunk].mean()), 4),
                        "actual": round(float(y[chunk].mean()), 4)})
    return out


def score(records: list[dict], key: str) -> dict:
    p = np.array([r[key] for r in records])
    y = np.array([r["y"] for r in records], dtype=float)
    return {"n": len(records), "brier": round(brier(p, y), 5), "log_loss": round(log_loss(p, y), 5),
            "accuracy": round(float(np.mean((p > 0.5) == (y == 1))), 4),
            "calibration": calibration(p, y)}


# ---------------------------------------------------------------------------
# Walk-forward
# ---------------------------------------------------------------------------

def walk_forward(games: list[dict], sport: Sport, overrides: dict | None = None,
                 features: list[str] | None = None, l2: float = 1.0,
                 players: dict[int, list[dict]] | None = None) -> list[dict]:
    fb = FeatureBuilder(sport, **(overrides or {}))
    rows = fb.run(games, players=players)
    done = [r for r in rows if home_won(r) is not None and r["game_type"] in (2, 3)]
    elo, scorer = EloModel(fb.s), score_model(fb.s)
    records = []
    for r in done:
        f = r["features"]
        records.append({"game_id": r["game_id"], "season": r["season"], "start": r["start_time"],
                        "home": r["home"], "away": r["away"], "y": home_won(r),
                        "margin": r["home_score"] - r["away_score"],
                        "features": f, "baseline": f["league_home_win"],
                        "elo": elo.predict(f), "score": scorer.predict(f)})
    if not records:
        return []

    def known(rec):
        return parse_time(rec["start"]) + timedelta(hours=config.RESULT_DELAY_HOURS)

    t = parse_time(records[0]["start"])
    end = parse_time(records[-1]["start"]) + timedelta(days=1)
    i = 0
    while t < end:
        t_next = t + timedelta(days=RETRAIN_EVERY_DAYS)
        past = [rec for rec in records[:i] if known(rec) <= t]
        logistic = None
        if len(past) >= sport.min_train_games:
            logistic = LogisticModel(names=features, l2=l2).fit([p["features"] for p in past], [p["y"] for p in past])
        ens_train = [p for p in past if "logistic" in p]
        ensemble = Ensemble()
        if len(ens_train) >= sport.min_train_games:
            ensemble.fit(ens_train, [p["y"] for p in ens_train])
        while i < len(records) and parse_time(records[i]["start"]) < t_next:
            rec = records[i]
            if logistic is not None:
                rec["logistic"] = logistic.predict(rec["features"])
                if ensemble.w is not None:
                    rec["ensemble"] = ensemble.predict(rec)
            i += 1
        t = t_next
    return records


def summarize(records: list[dict], sport: Sport, settings: dict | None = None) -> dict:
    evaluated = [r for r in records if "ensemble" in r]
    if not evaluated:
        return {"error": "not enough history to backtest", "n_games": len(records)}
    by_season = {}
    for season in sorted({r["season"] for r in evaluated}):
        sub = [r for r in evaluated if r["season"] == season]
        by_season[str(season)] = {**{k: score(sub, k)["log_loss"] for k in MODELS},
                                  "accuracy": score(sub, "ensemble")["accuracy"], "n": len(sub)}
    return {"sport": sport.key, "evaluated_from": evaluated[0]["start"], "evaluated_to": evaluated[-1]["start"],
            "n_games": len(evaluated), "models": {k: score(evaluated, k) for k in MODELS},
            "by_season": by_season, "settings": settings or {}}


def evaluate(sport_key: str, games: list[dict] | None = None, overrides: dict | None = None,
             features: list[str] | None = None, l2: float = 1.0, since: str | None = None,
             players: dict[int, list[dict]] | None = None) -> dict:
    """One experiment: a walk-forward backtest with some settings changed.

    `since` restricts scoring to games from that date on, so every variant is
    compared on exactly the same games.
    """
    sport = sports.get(sport_key)
    if games is None:
        with db.session() as conn:
            games = load_games(conn, sport_key)
    records = walk_forward(games, sport, overrides, features, l2, players)
    if since:
        records = [r for r in records if r["start"] >= since]
    ev = [r for r in records if "ensemble" in r]
    return {k: {"log_loss": score(ev, k)["log_loss"], "accuracy": score(ev, k)["accuracy"]} for k in MODELS} | {"n": len(ev)}


def tune_elo(games: list[dict], sport: Sport, tune_seasons: list[int], grid: dict) -> list[dict]:
    """Grid-search Elo settings using ONLY the given seasons, so later seasons stay an honest
    test (tuning on the test set is a form of overfitting, CONCEPTS §9)."""
    results = []
    for k in grid["elo_k"]:
        for hadv in grid["elo_home_adv"]:
            fb = FeatureBuilder(sport, elo_k=k, elo_home_adv=hadv)
            rows = [r for r in fb.run(games) if r["season"] in tune_seasons and home_won(r) is not None
                    and r["game_type"] in (2, 3)]
            p = np.array([EloModel(sport).predict(r["features"]) for r in rows])
            y = np.array([home_won(r) for r in rows], dtype=float)
            results.append({"elo_k": k, "elo_home_adv": hadv, "log_loss": round(log_loss(p, y), 5),
                            "accuracy": round(float(np.mean((p > 0.5) == (y == 1))), 4)})
    return sorted(results, key=lambda x: x["log_loss"])


# ---------------------------------------------------------------------------
# Train the live model and record a backtest
# ---------------------------------------------------------------------------

def train(sport_key: str = sports.DEFAULT, verbose: bool = True) -> dict:
    sport = sports.get(sport_key)
    with db.session() as conn:
        games = load_games(conn, sport_key)
        players = load_players(conn, sport_key)
    if verbose:
        print(f"{sport.name}: walk-forward backtest over {len(games)} games...")
    records = walk_forward(games, sport, players=players)
    summary = summarize(records, sport)
    logistic = LogisticModel().fit([r["features"] for r in records], [r["y"] for r in records])
    oos = [r for r in records if "logistic" in r]
    ensemble = Ensemble().fit(oos, [r["y"] for r in oos]) if len(oos) >= sport.min_train_games else Ensemble()
    trained_through = records[-1]["start"] if records else "none"
    version = f"{sport.key}-{db.now_iso()[:16].replace(':', '').replace('-', '')}"
    params = {"sport": sport.key, "logistic": logistic.w.tolist(), "logistic_names": logistic.names,
              "ensemble": ensemble.w.tolist() if ensemble.w is not None else None,
              "logistic_explained": logistic.explain(), "ensemble_explained": ensemble.explain(),
              "n_train": len(records)}
    with db.session() as conn:
        conn.execute("INSERT INTO model_versions(version, sport, created_at, trained_through, params_json) "
                     "VALUES(?,?,?,?,?)", (version, sport.key, db.now_iso(), trained_through, json.dumps(params)))
        conn.execute("INSERT INTO backtests(sport, created_at, model_version, summary_json) VALUES(?,?,?,?)",
                     (sport.key, db.now_iso(), version, json.dumps(summary)))
    if verbose:
        print_summary(summary)
        print(f"\nSaved model {version} (trained on {len(records)} games through {trained_through[:10]})")
        print("Logistic weights:", params["logistic_explained"])
        print("Ensemble weights:", params["ensemble_explained"])
    return {"version": version, "summary": summary, "params": params}


def print_summary(s: dict) -> None:
    if "error" in s:
        print(s["error"])
        return
    print(f"\nOut-of-sample results, {s['n_games']} games ({s['evaluated_from'][:10]} to {s['evaluated_to'][:10]})")
    print(f"{'model':<10}{'log loss':>10}{'brier':>9}{'accuracy':>10}")
    for name, m in s["models"].items():
        print(f"{name:<10}{m['log_loss']:>10.4f}{m['brier']:>9.4f}{m['accuracy']:>10.1%}")
    print("(lower log loss / brier is better; a coin flip scores 0.6931 / 0.25)")


def latest_model(conn, sport: str) -> dict | None:
    row = conn.execute("SELECT * FROM model_versions WHERE sport=? ORDER BY created_at DESC LIMIT 1",
                       (sport,)).fetchone()
    if not row:
        return None
    return {"version": row["version"], "trained_through": row["trained_through"], **json.loads(row["params_json"])}
