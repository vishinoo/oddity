"""The prediction models. Plain math (numpy only), no AI. See CONCEPTS §7.

Every model answers the same question: P(home team wins, including overtime),
which is how moneylines are settled.

  EloModel        rating gap -> probability                                 (§7a)
  score model     expected score for each side -> full distribution         (§7c, §7d)
                    PoissonModel (hockey: goals are rare counts)
                    MarginModel  (basketball: final margin is ~bell-shaped)
  LogisticModel   many features, learned weights -> probability             (§7b)
  Ensemble        blends the three, learned on out-of-sample data           (§7h, §8)
"""
from __future__ import annotations

import math

import numpy as np

from .features import elo_expected, logit
from .sports import Sport

MAX_GOALS = 12


def normal_cdf(x: float) -> float:
    return 0.5 * (1 + math.erf(x / math.sqrt(2)))


# ---------------------------------------------------------------------------
# Elo (§7a)
# ---------------------------------------------------------------------------

class EloModel:
    """Elo win probability. With player data, tonight's lineup shifts the rating gap:
    each Game Score point of missing talent is worth `avail_elo` Elo points (CONCEPTS §7j)."""
    name = "elo"

    def __init__(self, sport: Sport | None = None):
        self.avail_elo = sport.avail_elo if sport else 0.0

    def predict(self, f: dict) -> float:
        shift = self.avail_elo * (f.get("avail_home", 0.0) - f.get("avail_away", 0.0))
        return elo_expected(f["elo_home"] + shift, f["elo_away"], f["home_adv"])


# ---------------------------------------------------------------------------
# Expected score: shared by both score models
# ---------------------------------------------------------------------------

def expected_scores(f: dict, avail_pts: float = 0.0) -> tuple[float, float]:
    """expected home score = league home average x (home attack / avg) x (away defence / avg)

    On a neutral site both sides use the overall league average. `avail_pts` turns tonight's
    lineup change (Game Score units) into points: a team missing 10 points of Game Score
    scores about 10 x avail_pts fewer.
    """
    lh, la = f["league_home_pts"], f["league_away_pts"]
    avg = (lh + la) / 2
    if f.get("neutral"):
        lh = la = avg
    exp_h = lh * (f["gf_home"] / avg) * (f["ga_away"] / avg)
    exp_a = la * (f["gf_away"] / avg) * (f["ga_home"] / avg)
    return exp_h + avail_pts * f.get("avail_home", 0.0), exp_a + avail_pts * f.get("avail_away", 0.0)


# ---------------------------------------------------------------------------
# Poisson (§7c) — hockey
# ---------------------------------------------------------------------------

def poisson_pmf(lam: float, n: int = MAX_GOALS) -> np.ndarray:
    k = np.arange(n + 1)
    logp = k * math.log(lam) - lam - np.array([math.lgamma(i + 1) for i in k])
    p = np.exp(logp)
    p[-1] += max(0.0, 1 - p.sum())  # lump the tail into the last bucket
    return p


class PoissonModel:
    """Every scoreline gets a probability; add up the ones you care about."""
    name = "score"
    label = "Poisson goals"

    def __init__(self, sport: Sport | None = None):
        self.sport = sport

    def markets(self, f: dict) -> dict:
        lam_h, lam_a = (max(x, 0.5) for x in expected_scores(f))
        g = np.outer(poisson_pmf(lam_h), poisson_pmf(lam_a))
        i, j = np.indices(g.shape)
        reg_home, reg_tie = g[i > j].sum(), g[i == j].sum()
        ot_home = lam_h / (lam_h + lam_a)  # sudden-death OT: faster scorer more likely to win it
        totals = i + j + (i == j)          # a regulation tie always adds one goal
        lines = self.sport.total_lines if self.sport else (5.5, 6.5)
        return {
            "kind": "poisson",
            "p_home": float(reg_home + reg_tie * ot_home),
            "exp_home": lam_h, "exp_away": lam_a,
            "reg_home": float(reg_home), "reg_tie": float(reg_tie), "reg_away": float(g[i < j].sum()),
            "spreads": {"-1.5": float(g[i - j >= 2].sum()), "+1.5": float(1 - g[j - i >= 2].sum())},
            "over": {str(line): float(g[totals > line].sum()) for line in lines},
            "grid": g[:8, :8].round(4).tolist(),
        }

    def predict(self, f: dict) -> float:
        return self.markets(f)["p_home"]


# ---------------------------------------------------------------------------
# Points margin (§7d) — basketball
# ---------------------------------------------------------------------------

class MarginModel:
    """Final margin ~ Normal(mean = expected home score - expected away score, sd = margin_sd).

    P(home wins)      = P(margin > 0)
    P(home covers -s) = P(margin > s)
    P(over L)         = P(total > L), total ~ Normal(sum of expected scores, total_sd)
    """
    name = "score"
    label = "Points margin"

    def __init__(self, sport: Sport):
        self.sport = sport

    def markets(self, f: dict, margin: float | None = None) -> dict:
        """`margin` overrides the expected margin. The app passes the margin implied by the
        final ensemble probability, so spreads agree with the headline win probability."""
        exp_h, exp_a = expected_scores(f, self.sport.avail_pts)
        mu, sd = exp_h - exp_a, self.sport.margin_sd
        total, tsd = exp_h + exp_a, self.sport.total_sd
        if margin is not None:
            mu = margin
            exp_h, exp_a = total / 2 + mu / 2, total / 2 - mu / 2
        return {
            "kind": "normal",
            "p_home": normal_cdf(mu / sd),
            "exp_home": exp_h, "exp_away": exp_a, "margin": mu, "margin_sd": sd, "total": total, "total_sd": tsd,
            # spread s for the home side: P(home margin + s > 0)
            "spreads": {f"{s:+g}": normal_cdf((mu + s) / sd) for s in self.sport.spread_lines},
            "over": {str(line): 1 - normal_cdf((line - total) / tsd) for line in self.sport.total_lines},
            "fair_spread": round(-mu * 2) / 2,   # the line where each side is 50/50
            "fair_total": round(total * 2) / 2,
        }

    def predict(self, f: dict) -> float:
        return self.markets(f)["p_home"]


def score_model(sport: Sport):
    return PoissonModel(sport) if sport.score_model == "poisson" else MarginModel(sport)


# ---------------------------------------------------------------------------
# Logistic regression (§7b), trained with Newton's method + L2 regularization
# ---------------------------------------------------------------------------

LOGISTIC_FEATURES = [
    ("elo_diff", lambda f: (f["elo_diff"] + f["home_adv"]) / 100),
    ("rating_diff", lambda f: (f["gf_home"] - f["ga_home"]) - (f["gf_away"] - f["ga_away"])),
    ("rest_diff", lambda f: f["rest_home"] - f["rest_away"]),
    ("b2b_home", lambda f: f["b2b_home"]),
    ("b2b_away", lambda f: f["b2b_away"]),
    ("dense_home", lambda f: f["dense_home"]),
    ("dense_away", lambda f: f["dense_away"]),
    ("road_trip_away", lambda f: f["road_trip_away"]),
    ("form_diff", lambda f: f["form_home"] - f["form_away"]),
    ("neutral", lambda f: f["neutral"]),
    ("avail_diff", lambda f: (f.get("avail_home", 0.0) - f.get("avail_away", 0.0)) / 10),
]


def feature_matrix(rows: list[dict], names: list[str] | None = None) -> np.ndarray:
    fns = [fn for n, fn in LOGISTIC_FEATURES if names is None or n in names]
    return np.array([[fn(r) for fn in fns] for r in rows], dtype=float)


def fit_logistic(X: np.ndarray, y: np.ndarray, l2: float = 1.0, iters: int = 25) -> np.ndarray:
    """Maximum-likelihood logistic regression. Returns weights, intercept first."""
    Xb = np.hstack([np.ones((len(X), 1)), X])
    w = np.zeros(Xb.shape[1])
    reg = np.full(Xb.shape[1], l2)
    reg[0] = 0.0  # don't shrink the intercept
    for _ in range(iters):
        p = 1 / (1 + np.exp(-(Xb @ w)))
        grad = Xb.T @ (p - y) + reg * w
        hess = (Xb * (p * (1 - p))[:, None]).T @ Xb + np.diag(reg)
        step = np.linalg.solve(hess, grad)
        w -= step
        if np.abs(step).max() < 1e-8:
            break
    return w


def predict_logistic(w: np.ndarray, X: np.ndarray) -> np.ndarray:
    Xb = np.hstack([np.ones((len(X), 1)), X])
    return 1 / (1 + np.exp(-(Xb @ w)))


class LogisticModel:
    name = "logistic"

    def __init__(self, weights: list[float] | None = None, names: list[str] | None = None, l2: float = 1.0):
        self.w = np.array(weights) if weights is not None else None
        self.names = names or [n for n, _ in LOGISTIC_FEATURES]
        self.l2 = l2

    def fit(self, feature_rows: list[dict], outcomes: list[int]) -> "LogisticModel":
        self.w = fit_logistic(feature_matrix(feature_rows, self.names), np.array(outcomes, dtype=float), self.l2)
        return self

    def predict(self, f: dict) -> float:
        return float(predict_logistic(self.w, feature_matrix([f], self.names))[0])

    def explain(self) -> dict:
        return dict(zip(["intercept", *self.names], [round(float(x), 4) for x in self.w]))


# ---------------------------------------------------------------------------
# Ensemble (§7h) — "stacking": a small logistic regression on the models' log-odds.
# Trained only on predictions the models made out-of-sample, so it learns how much
# to trust each one. It also acts as a calibration layer (§8).
# ---------------------------------------------------------------------------

class Ensemble:
    name = "ensemble"
    members = ("elo", "score", "logistic")

    def __init__(self, weights: list[float] | None = None):
        self.w = np.array(weights) if weights is not None else None

    @staticmethod
    def _X(member_probs: list[dict]) -> np.ndarray:
        return np.array([[logit(m[k]) for k in Ensemble.members] for m in member_probs])

    def fit(self, member_probs: list[dict], outcomes: list[int]) -> "Ensemble":
        self.w = fit_logistic(self._X(member_probs), np.array(outcomes, dtype=float), l2=5.0)
        return self

    def predict(self, member_prob: dict) -> float:
        if self.w is None:  # not trained yet: simple average
            return sum(member_prob[k] for k in self.members) / len(self.members)
        return float(predict_logistic(self.w, self._X([member_prob]))[0])

    def explain(self) -> dict:
        if self.w is None:
            return {"note": "untrained: equal average"}
        return dict(zip(["intercept", *self.members], [round(float(x), 4) for x in self.w]))
