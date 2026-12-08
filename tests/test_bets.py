"""Your paper bets: odds parsing, settlement, the late-bet rule, edit and delete."""
import pytest

from oddity import bets, db


@pytest.fixture()
def fresh_db(tmp_path, monkeypatch):
    monkeypatch.setattr(db.config, "DATA_DIR", tmp_path)
    monkeypatch.setattr(db.config, "DB_PATH", tmp_path / "t.db")
    with db.session() as conn:
        for gid, start, state, hs, as_ in [(1, "2099-01-01T00:00:00Z", "FUT", None, None),
                                           (2, "2020-01-01T00:00:00Z", "FINAL", 110, 100)]:
            conn.execute("""INSERT INTO games(game_id, sport, season, game_type, start_time, home, away, state,
                            home_score, away_score, last_period, updated_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
                         (gid, "nba", 2026, 2, start, "BOS", "NYK", state, hs, as_, "REG", start))
        conn.execute("INSERT INTO odds_snapshots(game_id, book, home_dec, away_dec, captured_at) VALUES(2,'X',1.80,2.10,'2019-12-31T20:00:00Z')")
    return tmp_path


def test_parse_price_decimal_and_american():
    assert bets.parse_price(1.91) == 1.91
    assert bets.parse_price(-110) == pytest.approx(1.9091, abs=1e-4)
    assert bets.parse_price(150) == 2.5
    with pytest.raises(ValueError):
        bets.parse_price(0.9)


def test_create_edit_delete_and_late_rule(fresh_db):
    b = bets.create(1, "home", 2.0, 10, "lean")
    assert b["status"] == "pending" and not b["late"]
    b = bets.update(b["id"], price=-120, note="fixed price")
    assert b["price"] == pytest.approx(1.8333, abs=1e-4) and b["note"] == "fixed price"
    late = bets.create(2, "home", 1.8, 10)  # game already played: logged late
    assert late["late"] and late["status"] == "won" and late["pnl"] == 8.0 and late["clv"] is not None
    led = bets.ledger("nba")
    assert led["summary"]["bets"] == 1 and led["summary"]["late"] == 1 and led["summary"]["pnl"] == 0
    assert bets.delete(b["id"]) and not bets.delete(b["id"])
    with pytest.raises(ValueError):
        bets.create(1, "over", 2.0, 10)
