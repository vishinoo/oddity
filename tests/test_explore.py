"""Search and dossier helpers: pure functions, no network."""
from oddity.explore import match_brand, summarize_team


def _g(i, home, away, hs, as_, season=2026):
    return {"game_id": i, "season": season, "start_time": f"2026-11-{i:02d}T00:00:00Z", "home": home, "away": away,
            "home_score": hs, "away_score": as_, "last_period": "REG"}


def test_summarize_team_record_streak_and_splits():
    finals = [_g(1, "BOS", "NYK", 110, 100), _g(2, "NYK", "BOS", 120, 99), _g(3, "BOS", "MIA", 101, 95),
              _g(4, "MIA", "BOS", 90, 104), _g(5, "LAL", "MIA", 100, 90), _g(6, "BOS", "LAL", 90, 99, season=2025)]
    s = summarize_team("BOS", finals, 2026)
    assert s["record"] == [3, 1]
    assert s["home_record"] == [2, 0] and s["away_record"] == [1, 1]
    assert s["streak"] == "W2"
    assert s["last10"][0]["game_id"] == 4  # newest first
    assert s["ppg"] == round((110 + 99 + 101 + 104) / 4, 1)


def test_match_brand_by_name_then_nickname_then_abbreviation():
    espn = [
        {"displayName": "Montréal Canadiens", "name": "Canadiens", "abbreviation": "MTL", "color": "af1e2d", "logos": [
            {"rel": ["full", "default"], "href": "a.png"}, {"rel": ["full", "dark"], "href": "a-dark.png"}]},
        {"displayName": "Utah Mammoth", "name": "Mammoth", "abbreviation": "UTAH", "color": "000000", "logos": []},
        {"displayName": "Tampa Bay Lightning", "name": "Lightning", "abbreviation": "TB", "color": "002868", "logos": []},
    ]
    ours = {"MTL": "Montreal Canadiens", "UTA": "Utah Mammoth", "TBL": "Tampa Bay Lightning", "XXX": "Team Nobody"}
    out = match_brand(ours, espn)
    assert out["MTL"]["logo_dark"] == "a-dark.png" and out["MTL"]["color"] == "#af1e2d"
    assert "UTA" in out and "TBL" in out and "XXX" not in out
