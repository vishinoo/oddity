"""The worked examples from docs/CONCEPTS.md, as tests."""
from pytest import approx

from oddity import market


def test_odds_conversion():  # §1
    assert market.american_to_decimal(150) == approx(2.50)
    assert market.american_to_decimal(-150) == approx(1.6667, abs=1e-4)
    assert market.implied_prob(market.american_to_decimal(-150)) == approx(0.60)
    assert market.implied_prob(market.american_to_decimal(130)) == approx(0.4348, abs=1e-4)
    assert market.parse_odds("+114") == approx(2.14)
    assert market.parse_odds("2.11") == approx(2.11)
    assert market.decimal_to_american(2.5) == 150
    assert market.decimal_to_american(1.6667) == -150


def test_vig():  # §2
    h, a = market.american_to_decimal(-150), market.american_to_decimal(130)
    assert market.overround(h, a) == approx(1.0348, abs=1e-4)
    fair_h, fair_a = market.devig(h, a)
    assert fair_h == approx(0.580, abs=1e-3)
    assert fair_a == approx(0.420, abs=1e-3)
    std = market.american_to_decimal(-110)
    assert market.overround(std, std) == approx(1.0476, abs=1e-4)
    assert market.devig(std, std) == (approx(0.5), approx(0.5))


def test_expected_value():  # §3
    assert market.expected_value(0.57, 2.00) == approx(0.14)
    assert market.expected_value(0.50, 2.00) == approx(0.0)


def test_kelly():  # §4
    assert market.kelly(0.57, 2.00) == approx(0.14)
    assert market.kelly(0.40, 2.00) == 0.0  # never bet a -EV price


def test_clv():  # §5
    # Bet at 2.20; closing fair probability 50% (fair odds 2.00) -> 10% better than close
    assert market.clv(2.20, 0.50) == approx(0.10)
    assert market.clv(1.90, 0.50) == approx(-0.05)


def test_outlier_book_dropped():
    rows = [{"book": "A", "home_dec": 1.75, "away_dec": 2.11}, {"book": "B", "home_dec": 1.71, "away_dec": 2.16},
            {"book": "C", "home_dec": 1.74, "away_dec": 2.14}, {"book": "Swapped", "home_dec": 2.08, "away_dec": 1.75}]
    assert [r["book"] for r in market.drop_outlier_books(rows)] == ["A", "B", "C"]
