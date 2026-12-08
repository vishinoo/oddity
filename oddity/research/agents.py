"""The research agents: one narrow job each (CONCEPTS §10).

Web agents (news, stats, injury, social, market, contrarian) are Claude with web search.
Local agents (historical, weather) need no AI: they read our database or know the rules.

To plug in a different search backend (e.g. another agent you've built), write a
provider with the same `run(agent, prompt) -> (text, citations)` shape; see providers.py.
"""
from __future__ import annotations

from dataclasses import dataclass

OUTPUT_FORMAT = """
Return ONLY a ```json block shaped like:
{"observations": [
  {"claim": "one specific, checkable fact in one sentence",
   "category": "injury|lineup|news|stat|sentiment|odds|history|schedule|other",
   "entity": "team or player it is about",
   "stance": "favours_home|favours_away|neutral",
   "source_type": "official|reporter|major_media|data|social|other",
   "source_name": "who published it",
   "url": "link to the exact page",
   "published_at": "YYYY-MM-DD or null"}
]}
Rules: 3 to 8 observations. Only facts you found in sources during this search, each with its URL.
Do not predict the winner or give a probability. Prefer the most recent information.
Mark opinions and rumours as source_type "social" even if repeated by many people.
"""


@dataclass
class AgentSpec:
    name: str
    title: str
    brief: str


WEB_AGENTS = [
    AgentSpec("news", "News Agent",
              "Find recent news for both teams from the last 7 days: coaching changes, trades, call-ups, "
              "suspensions, travel, anything that changes who plays or how."),
    AgentSpec("injury", "Injury Agent", "{injury_brief}"),
    AgentSpec("stats", "Statistics Agent", "{stats_brief}"),
    AgentSpec("social", "Social Agent",
              "Search Reddit (team subreddits, {subreddit}) and fan/expert discussion about this game and "
              "both teams' recent play. Report what people are saying and whether it contains any NEW "
              "information (lineup hints, injury rumours). Label all of it source_type social."),
    AgentSpec("market", "Market Agent",
              "Find betting market coverage of this game: line movement, public betting percentages, "
              "notable sharp action reported by betting media. Report numbers with their source."),
]

CONTRARIAN = AgentSpec(
    "contrarian", "Contrarian Agent",
    "Your ONLY job is to find evidence AGAINST the current lean described below. Look for reasons the "
    "favoured side could lose: {contrarian_hint}, schedule spot, regression in shooting, injuries, "
    "matchup problems. Do not repeat the case for the lean.")

SPORT_BRIEFS = {
    "nba": {
        "injury_brief": "Find the current injury report and expected lineups for both teams. Focus on stars and "
                        "starters: who is OUT, QUESTIONABLE or resting (load management, back-to-backs), and anyone "
                        "returning from injury or on a minutes restriction.",
        "stats_brief": "Find advanced stats for both teams this season and over the last 10 games: offensive, "
                       "defensive and net rating, pace, three-point rate and accuracy, and how each team has played "
                       "with and without its injured players.",
        "subreddit": "r/nba",
        "contrarian_hint": "star rest or late scratches, three-point shooting that is running hot",
    },
    "nhl": {
        "injury_brief": "Find the current injury report and expected lineups for both teams, especially the "
                        "probable or confirmed STARTING GOALIES. Note players listed day-to-day or returning.",
        "stats_brief": "Find advanced stats for both teams this season and over the last 10 games: expected goals "
                       "share (xGF%), power play %, penalty kill %, save percentage of the likely starting goalies.",
        "subreddit": "r/hockey",
        "contrarian_hint": "goalie risk, save-percentage luck",
    },
}


def web_prompt(spec: AgentSpec, ctx: dict) -> str:
    brief = spec.brief.format(**SPORT_BRIEFS[ctx["sport"]])
    extra = ""
    if spec.name == "contrarian":
        extra = f"\nCURRENT LEAN: {ctx['lean']}\nWHAT THE OTHER AGENTS FOUND:\n{ctx['findings']}\n"
    return (f"You are the {spec.title} in a sports research team.\n"
            f"GAME: {ctx['away_name']} at {ctx['home_name']} ({ctx['sport'].upper()}), {ctx['when']}.\n"
            f"Home team: {ctx['home_name']}. Away team: {ctx['away_name']}. Today is {ctx['today']}.\n"
            f"TASK: {brief}\n{extra}{OUTPUT_FORMAT}")


SYNTH_SYSTEM = """You write research memos for a quantitative sports research platform.
The numbers (model probabilities, market prices, EV) come from math models and are given to you.
NEVER invent or adjust a probability. Your job is to organise the evidence, flag contradictions and
explain what the models cannot see. Cite observations as [#id] right after the sentence they support.
Be concise and specific. No hype, no betting advice beyond describing the numbers."""

SYNTH_TEMPLATE = """GAME: {away_name} at {home_name}, {when}

MODEL OUTPUT (from Oddity's math models; do not change these):
{model_block}

OBSERVATIONS (id | agent | source_type | stance | claim):
{obs_block}

Write a markdown memo with exactly these sections:
## Summary
(3 sentences: what the models think, what the market thinks, the single most important open question)
## Model vs market
## Key factors
## Lineups and injuries
## Case for {home_name}
## Case for {away_name}
## Contradictions
(conflicting claims between sources; say which source is more reliable and why; "None found" if none)
## What the model can't see
(facts from the observations that the models' inputs ignore, e.g. late scratches, goalie or minutes news, and which way they push)
## Uncertainties
"""
