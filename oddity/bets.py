"""Your own paper bets: the part of the journal you can write in (CONCEPTS §12).

Oddity's predictions are locked the moment they are made, because a record you can
edit after the fact proves nothing. Your bets are different: log one from any game,
fix a typo in the price, add a note, delete it. Each bet settles from the final score,
and gets closing line value from the last prices Oddity saw before tip-off.

One honesty rule survives: a bet saved after its game started is marked `late` and left
out of the totals, since you already knew part of the answer.
"""
from __future__ import annotations

from . import db, market
from .features import FINAL_STATES
from .ingest import latest_odds

SIDES = ("home", "away")


def parse_price(value) -> float:
    """Decimal odds (1.91) or American odds (-110, +150) to decimal."""
    x = float(value)
    if abs(x) >= 100:
        return round(1 + (x / 100 if x > 0 else 100 / -x), 4)
    if x <= 1.0:
        raise ValueError("odds must be above 1.00 (decimal) or ±100 and beyond (American)")
    return round(x, 4)


def _check(side: str, stake: float) -> None:
    if side not in SIDES:
        raise ValueError("side must be 'home' or 'away'")
    if not stake or stake <= 0:
        raise ValueError("stake must be more than $0")


def create(game_id: int, side: str, price, stake: float, note: str = "") -> dict:
    price, stake = parse_price(price), float(stake)
    _check(side, stake)
    with db.session() as conn:
        g = conn.execute("SELECT sport FROM games WHERE game_id=?", (game_id,)).fetchone()
        if not g:
            raise LookupError("unknown game")
        now = db.now_iso()
        cur = conn.execute(
            "INSERT INTO my_bets(sport, game_id, side, price, stake, note, created_at, updated_at) VALUES(?,?,?,?,?,?,?,?)",
            (g["sport"], game_id, side, price, stake, (note or "").strip()[:500], now, now))
        bet_id = cur.lastrowid
    return get(bet_id)


def update(bet_id: int, **fields) -> dict:
    with db.session() as conn:
        row = conn.execute("SELECT * FROM my_bets WHERE id=?", (bet_id,)).fetchone()
        if not row:
            raise LookupError("unknown bet")
        side = fields.get("side") or row["side"]
        price = parse_price(fields["price"]) if fields.get("price") is not None else row["price"]
        stake = float(fields["stake"]) if fields.get("stake") is not None else row["stake"]
        note = (fields["note"] if fields.get("note") is not None else row["note"]).strip()[:500]
        _check(side, stake)
        conn.execute("UPDATE my_bets SET side=?, price=?, stake=?, note=?, updated_at=? WHERE id=?",
                     (side, price, stake, note, db.now_iso(), bet_id))
    return get(bet_id)


def delete(bet_id: int) -> bool:
    with db.session() as conn:
        return conn.execute("DELETE FROM my_bets WHERE id=?", (bet_id,)).rowcount > 0


def _settle(conn, r: dict) -> dict:
    """Result, P/L and CLV, worked out when read, so an edit is always reflected."""
    r["late"] = r["created_at"] >= r["start_time"]
    r["status"], r["pnl"], r["clv"] = "pending", None, None
    if r["state"] in FINAL_STATES and r["home_score"] is not None and r["home_score"] != r["away_score"]:
        won = (r["home_score"] > r["away_score"]) == (r["side"] == "home")
        r["status"] = "won" if won else "lost"
        r["pnl"] = round(r["stake"] * (r["price"] - 1) if won else -r["stake"], 2)
    close = market.drop_outlier_books(latest_odds(conn, r["game_id"], before=r["start_time"]))
    fair = market.consensus_fair_prob([(o["home_dec"], o["away_dec"]) for o in close])
    if fair is not None and r["state"] in FINAL_STATES:
        r["clv"] = round(market.clv(r["price"], fair if r["side"] == "home" else 1 - fair), 4)
    return r


_SELECT = """SELECT b.*, g.home, g.away, g.start_time, g.state, g.home_score, g.away_score, g.last_period
             FROM my_bets b JOIN games g ON g.game_id = b.game_id"""


def get(bet_id: int) -> dict:
    with db.session() as conn:
        row = conn.execute(_SELECT + " WHERE b.id=?", (bet_id,)).fetchone()
        return _settle(conn, dict(row)) if row else None


def for_game(game_id: int) -> list[dict]:
    with db.session() as conn:
        return [_settle(conn, dict(r)) for r in conn.execute(_SELECT + " WHERE b.game_id=? ORDER BY b.id", (game_id,))]


def ledger(sport: str | None = None) -> dict:
    """Every bet, newest game first, plus totals over the ones placed before tip-off."""
    with db.session() as conn:
        rows = [_settle(conn, dict(r)) for r in conn.execute(
            _SELECT + " WHERE (? IS NULL OR b.sport=?) ORDER BY g.start_time DESC, b.id DESC", (sport, sport))]
    counted = [r for r in rows if not r["late"]]
    done = [r for r in counted if r["status"] != "pending"]
    staked = sum(r["stake"] for r in done)
    pnl = sum(r["pnl"] for r in done)
    clvs = [r["clv"] for r in done if r["clv"] is not None]
    return {"rows": rows, "summary": {
        "bets": len(counted), "settled": len(done), "pending": len(counted) - len(done),
        "late": len(rows) - len(counted), "wins": sum(r["status"] == "won" for r in done),
        "staked": round(staked, 2), "pnl": round(pnl, 2), "roi": round(pnl / staked, 4) if staked else None,
        "avg_clv": round(sum(clvs) / len(clvs), 4) if clvs else None}}
