"""Research parsing and the orchestrator, with a fake provider (no network, no credentials)."""
import asyncio

from oddity.research.observation import parse_observations
from oddity.research import orchestrator


def test_parse_observations_from_json_block():
    text = 'Here you go:\n```json\n{"observations": [{"claim": "Goalie X starts", "category": "lineup", ' \
           '"source_type": "official", "url": "https://x"}, {"claim": "fans are nervous", ' \
           '"source_type": "social", "category": "weird"}]}\n```'
    obs = parse_observations("injury", text)
    assert [o.claim for o in obs] == ["Goalie X starts", "fans are nervous"]
    assert obs[0].confidence == 0.95 and obs[1].confidence == 0.35  # confidence set by rule
    assert obs[1].category == "other"


def test_parse_garbage_returns_nothing():
    assert parse_observations("news", "no json here") == []


class FakeProvider:
    def __init__(self):
        self.calls = []

    async def ask(self, prompt, system=None, web=True):
        self.calls.append((prompt, web))
        if not web:
            return "## Summary\nThe goalie matters [#3].", []
        return ('```json\n{"observations": [{"claim": "Starter confirmed", "category": "lineup", '
                '"stance": "favours_home", "source_type": "reporter", "url": "https://example.com/a"}]}\n```', [])


def test_orchestrator_end_to_end_with_fake_provider(tmp_path, monkeypatch):
    item = {"sport": "nba",
            "game": {"game_id": 1, "start_time": "2026-12-08T00:00:00Z", "home": "BOS", "away": "LAL"},
            "home_name": "Boston Celtics", "away_name": "Los Angeles Lakers", "model_version": "vtest",
            "p_home": 0.6, "elo": 0.58, "score": 0.61, "logistic": 0.6,
            "score_markets": {"kind": "normal", "exp_home": 116.0, "exp_away": 111.0},
            "lineup_notes": {"home": [], "away": [{"player_id": 9, "name": "Star Player", "impact": -12.0,
                                                    "value": 15.0, "usual_availability": 0.9, "plays": 0.0}]},
            "features": {"b2b_home": 0.0, "b2b_away": 1.0, "elo_home": 1550, "elo_away": 1500,
                         "gf_home": 116.0, "ga_home": 110.0, "gf_away": 112.0, "ga_away": 113.0,
                         "form_home": 0.6, "form_away": 0.4},
            "market": {"fair_home": None, "pick": None, "books": []}}
    monkeypatch.setattr("oddity.config.DB_PATH", tmp_path / "t.db")
    monkeypatch.setattr(orchestrator, "resolve", lambda q, g: item)
    fake = FakeProvider()
    run_id = asyncio.run(orchestrator.run("Lakers at Celtics", provider=fake))
    run = orchestrator.get_run(run_id)
    assert run["status"] == "done"
    assert len(fake.calls) == 7  # 5 web agents + contrarian + writer
    agents = {s["agent"] for s in run["sources"]}
    assert {"schedule", "lineup", "news", "injury", "contrarian"} <= agents
    assert "(NBA)" in fake.calls[0][0] and "r/nba" in fake.calls[3][0]  # sport-aware prompts
    assert "Star Player" in fake.calls[-1][0]  # lineup news reaches the memo writer
    assert "](" in run["report_md"] or "[#3]" in run["report_md"]  # citation linked when it has a URL
