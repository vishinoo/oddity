"""Market math: odds, vig, expected value, Kelly, closing line value.

Pure functions, no I/O, no AI. Every formula here is explained in docs/CONCEPTS.md §1-5,
and tests/test_market.py checks them against the worked examples in that file.
"""
from __future__ import annotations


# --- §1 Odds formats -------------------------------------------------------

def american_to_decimal(american: float) -> float:
    """+150 -> 2.50, -150 -> 1.667"""
    if american > 0:
        return 1 + american / 100
    return 1 + 100 / abs(american)


def decimal_to_american(dec: float) -> int:
    if dec >= 2:
        return round((dec - 1) * 100)
    return round(-100 / (dec - 1))


def parse_odds(text: str) -> float:
    """Accept '2.11', '+114' or '-138' and return decimal odds."""
    text = text.strip()
    if text.startswith(("+", "-")):
        return american_to_decimal(float(text))
    return float(text)


def implied_prob(dec: float) -> float:
    """The probability that makes this price break even."""
    return 1 / dec


# --- §2 The vig ------------------------------------------------------------

def overround(home_dec: float, away_dec: float) -> float:
    """Sum of implied probabilities. 1.0 = no margin; 1.048 = standard -110/-110."""
    return implied_prob(home_dec) + implied_prob(away_dec)


def devig(home_dec: float, away_dec: float) -> tuple[float, float]:
    """Proportional normalization: scale implied probs so they add to 100%."""
    ph, pa = implied_prob(home_dec), implied_prob(away_dec)
    total = ph + pa
    return ph / total, pa / total


def consensus_fair_prob(prices: list[tuple[float, float]]) -> float | None:
    """Average de-vigged home probability across several books."""
    fair = [devig(h, a)[0] for h, a in prices]
    return sum(fair) / len(fair) if fair else None


def drop_outlier_books(rows: list[dict], tolerance: float = 0.08) -> list[dict]:
    """Remove books whose de-vigged price is far from the other books' median.

    Bad data looks exactly like edge: a book with its sides swapped shows up as a
    huge "+EV" bet. The raw rows stay in the database; we just don't price off them.
    Rows are dicts with home_dec / away_dec.
    """
    if len(rows) < 3:
        return rows
    fair = [devig(r["home_dec"], r["away_dec"])[0] for r in rows]
    keep = []
    for i, r in enumerate(rows):
        others = sorted(fair[:i] + fair[i + 1:])
        mid = len(others) // 2
        median = others[mid] if len(others) % 2 else (others[mid - 1] + others[mid]) / 2
        if abs(fair[i] - median) <= tolerance:
            keep.append(r)
    return keep


# --- §3 Expected value -----------------------------------------------------

def expected_value(p: float, dec: float) -> float:
    """Average profit per $1 staked if our probability p is right."""
    return p * (dec - 1) - (1 - p)


# --- §4 Kelly --------------------------------------------------------------

def kelly(p: float, dec: float) -> float:
    """Full-Kelly fraction of bankroll. 0 when the bet is not +EV."""
    b = dec - 1
    return max(0.0, (b * p - (1 - p)) / b)


# --- §5 Closing line value -------------------------------------------------

def clv(bet_dec: float, closing_fair_prob: float) -> float:
    """How much better our price was than the no-vig closing price.

    +0.05 means we got 5% more payout than the market's final fair price.
    """
    return bet_dec * closing_fair_prob - 1
