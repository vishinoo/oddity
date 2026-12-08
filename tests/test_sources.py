"""Parsing real-shaped source payloads (no network)."""
from oddity.sources import espn_nba


EVENT = {
    "id": "401705119", "date": "2025-01-16T00:00Z", "season": {"year": 2025, "type": 2},
    "competitions": [{
        "neutralSite": False, "venue": {"fullName": "Kaseya Center"},
        "status": {"period": 5, "type": {"state": "post", "completed": True, "name": "STATUS_FINAL"}},
        "competitors": [
            {"homeAway": "home", "score": "119", "team": {"abbreviation": "MIA", "displayName": "Miami Heat", "name": "Heat"},
             "statistics": [{"name": "threePointFieldGoalsAttempted", "displayValue": "35"},
                            {"name": "threePointFieldGoalsMade", "displayValue": "13"}]},
            {"homeAway": "away", "score": "125", "team": {"abbreviation": "NY", "displayName": "New York Knicks", "name": "Knicks"},
             "statistics": []}],
        "odds": [{"provider": {"name": "Draft Kings"}, "spread": -4.5, "overUnder": 216.5,
                  "moneyline": {"home": {"close": {"odds": "-190"}}, "away": {"close": {"odds": "+160"}}}}],
    }],
}


def test_parse_espn_event():
    g = espn_nba.parse_event(EVENT)
    assert g["sport"] == "nba" and g["season"] == 20242025
    assert (g["home"], g["away"], g["home_score"], g["away_score"]) == ("MIA", "NY", 119, 125)
    assert g["last_period"] == "OT" and g["state"] == "FINAL"
    assert g["start_time"] == "2025-01-16T00:00:00Z"
    assert g["stats"]["home"]["threePointFieldGoalsMade"] == 13.0


def test_parse_espn_odds():
    [o] = espn_nba.parse_odds_rows(EVENT)
    assert o["home_dec"] == round(1 + 100 / 190, 4) and o["away_dec"] == 2.6
    assert o["spread"] == -4.5 and o["total"] == 216.5


def test_game_score():
    line = {"PTS": 20, "FGM": 8, "FGA": 15, "FTM": 4, "FTA": 5, "OREB": 1, "DREB": 5, "STL": 1,
            "AST": 5, "BLK": 0, "PF": 2, "TO": 3}
    assert round(espn_nba.game_score(line), 2) == 15.2  # Hollinger: 20+3.2-6.3-0.4+0.7+1.5+1+3.5-0.8-3
