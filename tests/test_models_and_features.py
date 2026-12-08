"""Model math checks + the leakage guarantees."""
import random
from datetime import datetime, timedelta, timezone

import numpy as np
from pytest import approx

from oddity import sports
from oddity.features import FeatureBuilder, elo_expected
from oddity.models import (Ensemble, MarginModel, PoissonModel, fit_logistic, normal_cdf,
                           poisson_pmf, predict_logistic)


def test_elo_example():  # CONCEPTS §7a: 1600 vs 1500 on neutral ice -> 64.0%
    assert elo_expected(1600, 1500, home_adv=0) == approx(0.640, abs=1e-3)


def test_poisson_shots_example():  # CONCEPTS §7d: lambda 3.8, over 3.5 = 52.7%
    p = poisson_pmf(3.8, 30)
    assert 1 - p[:4].sum() == approx(0.5265, abs=1e-3)
    assert 1 - p[:5].sum() == approx(0.3322, abs=1e-3)


def _flat(home, away, rate):
    return {"league_home_pts": home, "league_away_pts": away, "neutral": 0.0,
            "gf_home": rate, "ga_home": rate, "gf_away": rate, "ga_away": rate}


def test_poisson_hockey_example():  # CONCEPTS §7c: lambdas 3.3 / 2.9
    m = PoissonModel(sports.NHL).markets(_flat(3.3, 2.9, 3.1))
    assert m["exp_home"] == approx(3.3) and m["exp_away"] == approx(2.9)
    assert m["reg_home"] == approx(0.482, abs=2e-3)
    assert m["reg_tie"] == approx(0.162, abs=2e-3)
    assert m["reg_home"] + m["reg_tie"] + m["reg_away"] == approx(1.0)


def test_margin_model_basketball():  # CONCEPTS §7i: expected margin +5, sd 12.5
    f = _flat(115.0, 110.0, 112.5)
    m = MarginModel(sports.NBA).markets(f)
    assert m["margin"] == approx(5.0)
    assert m["p_home"] == approx(normal_cdf(5 / 12.5))      # ~65.5%
    assert m["p_home"] == approx(0.655, abs=1e-3)
    assert m["spreads"]["-4.5"] == approx(normal_cdf(0.5 / 12.5))  # home -4.5 barely above 50%
    assert m["fair_spread"] == -5.0


def test_neutral_site_removes_home_edge():
    f = _flat(115.0, 110.0, 112.5) | {"neutral": 1.0}
    assert MarginModel(sports.NBA).markets(f)["p_home"] == approx(0.5)


def test_logistic_recovers_known_weights():
    rng = np.random.default_rng(0)
    X = rng.normal(size=(5000, 2))
    true_w = np.array([0.2, 1.0, -0.5])
    p = predict_logistic(true_w, X)
    y = (rng.random(5000) < p).astype(float)
    w = fit_logistic(X, y, l2=0.0)
    assert np.allclose(w, true_w, atol=0.1)


def _fake_season(n_days=60, seed=1, sport="nba"):
    rnd = random.Random(seed)
    teams = ["AAA", "BBB", "CCC", "DDD", "EEE", "FFF"]
    t0 = datetime(2024, 10, 8, 23, tzinfo=timezone.utc)
    games, players, gid = [], {}, 1
    for d in range(n_days):
        rnd.shuffle(teams)
        for h, a in ((teams[0], teams[1]), (teams[2], teams[3])):
            hs, as_ = rnd.randint(95, 125), rnd.randint(95, 125)
            if hs == as_:
                hs += 1
            games.append({"sport": sport, "game_id": gid, "season": 20242025, "game_type": 2,
                          "start_time": (t0 + timedelta(days=d, hours=rnd.choice([0, 1]))).isoformat(),
                          "home": h, "away": a, "state": "FINAL", "home_score": hs, "away_score": as_,
                          "last_period": "REG", "neutral": 0, "stats_json": None})
            players[gid] = [{"game_id": gid, "team": t, "player_id": hash((t, k)) % 10**6,
                             "played": int(rnd.random() > 0.15), "game_score": rnd.uniform(0, 25), "minutes": 30}
                            for t in (h, a) for k in range(8)]
            gid += 1
    return games, players


def test_no_leakage_future_games_do_not_change_features():
    """CONCEPTS §9: a game's features must not depend on anything after it starts."""
    games, players = _fake_season()
    full = {r["game_id"]: r["features"] for r in FeatureBuilder(sports.NBA).run(games, players=players)}
    cutoff = games[len(games) // 2]
    past_only = [g for g in games if g["start_time"] <= cutoff["start_time"]]
    # Scramble the cutoff game's own score AND its players' performances: neither may matter.
    past_only = [dict(g, home_score=150, away_score=80) if g["game_id"] == cutoff["game_id"] else g for g in past_only]
    scrambled = {gid: [dict(p, game_score=99.0) if gid == cutoff["game_id"] else p for p in rows]
                 for gid, rows in players.items() if gid <= cutoff["game_id"]}
    partial = {r["game_id"]: r["features"] for r in FeatureBuilder(sports.NBA).run(past_only, players=scrambled)}
    for gid, feats in partial.items():
        assert feats == full[gid], gid


def test_same_night_results_not_used():
    """A game that started 1 hour earlier is not finished yet, so its result is unknown."""
    t = datetime(2024, 10, 8, 23, tzinfo=timezone.utc)
    early = {"sport": "nba", "game_id": 1, "season": 20242025, "game_type": 2, "start_time": t.isoformat(),
             "home": "AAA", "away": "BBB", "state": "FINAL", "home_score": 130, "away_score": 90,
             "last_period": "REG", "neutral": 0}
    late = dict(early, game_id=2, start_time=(t + timedelta(hours=1)).isoformat(), home="AAA", away="CCC")
    rows = FeatureBuilder(sports.NBA).run([early, late])
    assert rows[1]["features"]["elo_home"] == 1500.0  # AAA's win not yet "known"


def test_missing_star_lowers_availability():
    """A regular who sits out tonight shows up as a negative availability number."""
    games, players = _fake_season(n_days=40)
    star = players[1][0]["player_id"]
    team = players[1][0]["team"]
    for rows in players.values():           # make him a star who always plays
        for p in rows:
            if p["player_id"] == star:
                p["played"], p["game_score"] = 1, 30.0
    last = max(g["game_id"] for g in games if team in (g["home"], g["away"]))
    for p in players[last]:
        if p["player_id"] == star:
            p["played"] = 0                  # ...until tonight
    rows = {r["game_id"]: r for r in FeatureBuilder(sports.NBA).run(games, players=players)}
    side = "home" if rows[last]["home"] == team else "away"
    assert rows[last]["features"][f"avail_{side}"] < -10


def test_ensemble_untrained_averages():
    assert Ensemble().predict({"elo": 0.5, "score": 0.6, "logistic": 0.7}) == approx(0.6)
