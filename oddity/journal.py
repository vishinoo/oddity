"""Settling predictions and measuring performance (CONCEPTS §5, §8, §11, §12).

The "official" prediction for a game is the last one made before puck drop.
Earlier ones stay in the journal (they show how our view and the price moved).
"""
from __future__ import annotations

import math

from . import db, market
from .features import FINAL_STATES
from .ingest import latest_odds


def settle() -> int:
    """Attach results and closing prices to predictions for finished games."""
    n = 0
    with db.session() as conn:
        rows = conn.execute(
            """SELECT p.*, g.state, g.home_score, g.away_score, g.start_time
               FROM predictions p JOIN games g USING(game_id)
               LEFT JOIN settlements s ON s.prediction_id = p.id
               WHERE s.prediction_id IS NULL""").fetchall()
        for p in rows:
            if p["state"] not in FINAL_STATES or p["home_score"] is None or p["home_score"] == p["away_score"]:
                continue
            home_won = int(p["home_score"] > p["away_score"])
            close = market.drop_outlier_books(latest_odds(conn, p["game_id"], before=p["start_time"]))
            close_fair = market.consensus_fair_prob([(o["home_dec"], o["away_dec"]) for o in close])
            pnl = clv = None
            if p["pick"]:
                won = home_won == (1 if p["pick"] == "home" else 0)
                pnl = p["stake"] * (p["pick_dec"] - 1) if won else -p["stake"]
                if close_fair is not None:
                    side_fair = close_fair if p["pick"] == "home" else 1 - close_fair
                    clv = market.clv(p["pick_dec"], side_fair)
            conn.execute("INSERT INTO settlements VALUES(?,?,?,?,?,?)",
                         (p["id"], db.now_iso(), home_won, close_fair, pnl, clv))
            n += 1
    return n


def _official(conn, sport: str | None = None):
    return conn.execute(
        """SELECT p.*, s.home_won, s.close_fair_home, s.pnl, s.clv, s.settled_at,
                  g.home, g.away, g.start_time, g.home_score, g.away_score, g.last_period
           FROM predictions p
           JOIN (SELECT p2.game_id, MAX(p2.made_at) AS t FROM predictions p2
                 JOIN games g2 USING(game_id) WHERE p2.made_at < g2.start_time GROUP BY p2.game_id) last
             ON p.game_id = last.game_id AND p.made_at = last.t
           JOIN games g ON g.game_id = p.game_id
           LEFT JOIN settlements s ON s.prediction_id = p.id
           WHERE (? IS NULL OR p.sport = ?)
           ORDER BY g.start_time DESC""", (sport, sport)).fetchall()


def performance(sport: str | None = None) -> dict:
    with db.session() as conn:
        rows = [dict(r) for r in _official(conn, sport)]
    settled = [r for r in rows if r["home_won"] is not None]
    bets = [r for r in settled if r["pick"]]

    def ll(p, y):
        p = min(max(p, 1e-6), 1 - 1e-6)
        return -(y * math.log(p) + (1 - y) * math.log(1 - p))

    with_market = [r for r in settled if r["fair_home"] is not None]
    staked = sum(r["stake"] for r in bets)
    pnl = sum(r["pnl"] for r in bets)
    clvs = [r["clv"] for r in bets if r["clv"] is not None]
    return {
        "predictions": len(rows), "settled": len(settled), "pending": len(rows) - len(settled),
        "model_log_loss": round(sum(ll(r["p_home"], r["home_won"]) for r in settled) / len(settled), 4) if settled else None,
        # The honest benchmark: is our probability better than the market's own (vig-free) one?
        "model_vs_market": {
            "n": len(with_market),
            "model_log_loss": round(sum(ll(r["p_home"], r["home_won"]) for r in with_market) / len(with_market), 4) if with_market else None,
            "market_log_loss": round(sum(ll(r["fair_home"], r["home_won"]) for r in with_market) / len(with_market), 4) if with_market else None,
        },
        "paper": {
            "bets": len(bets), "wins": sum(1 for r in bets if r["pnl"] > 0),
            "staked": round(staked, 2), "pnl": round(pnl, 2),
            "roi": round(pnl / staked, 4) if staked else None,
            "avg_clv": round(sum(clvs) / len(clvs), 4) if clvs else None,
            "beat_close_pct": round(sum(c > 0 for c in clvs) / len(clvs), 4) if clvs else None,
        },
        "rows": rows[:200],
    }
