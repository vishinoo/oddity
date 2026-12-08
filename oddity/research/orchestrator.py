"""Runs a full research job for one matchup (HOW_THE_CODE_WORKS §4).

  1. resolve "Oilers vs Leafs" -> scheduled game (or hypothetical)
  2. get the math models' numbers (the AI never changes these)
  3. local agents: head-to-head history + schedule spot, from our own database
  4. web agents in parallel: news, injury, stats, social, market
  5. contrarian agent: told the current lean + findings, hunts for evidence against it
  6. writer: turns observations + numbers into a cited memo
  7. everything saved: research_runs + research_sources (append-only)

Without Claude credentials, steps 4-6 are skipped and a data-only report is written.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime, timezone

from .. import db, predict
from ..db import parse_time
from .agents import CONTRARIAN, SYNTH_SYSTEM, SYNTH_TEMPLATE, WEB_AGENTS, web_prompt
from .observation import Observation, parse_observations
from .providers import ClaudeWebProvider, ResearchProvider, ResearchUnavailable


# ---------------------------------------------------------------------------
# Step 1-2: resolve and price
# ---------------------------------------------------------------------------

def resolve(query: str | None = None, game_id: int | None = None, sport: str | None = None) -> dict:
    with db.session() as conn:
        if game_id is None:
            sport, a, b = predict.parse_matchup(conn, query or "", sport)
            if not a or not b:
                raise ValueError(f"Couldn't find two teams in {query!r}. Try 'Lakers vs Celtics'.")
            game = predict.find_game(conn, sport, a, b)
            if game is None:
                # "A at B" means B is home; otherwise assume the second team is home.
                return predict.predict_hypothetical(sport, home=b, away=a)
            game_id = game["game_id"]
    item = predict.predict_game(game_id)
    if item is None:
        raise ValueError("That game has already started or finished.")
    return item


def describe_numbers(item: dict) -> str:
    m, home, away = item["market"], item["home_name"], item["away_name"]
    sm = item["score_markets"]
    unit = "points" if sm["kind"] == "normal" else "goals"
    lines = [
        f"- Ensemble P({home} wins, incl. overtime): {item['p_home']:.1%}  (Elo {item['elo']:.1%}, "
        f"score model {item['score']:.1%}, logistic {item['logistic']:.1%})",
        f"- Expected {unit}: {home} {sm['exp_home']:.1f}, {away} {sm['exp_away']:.1f}",
    ]
    for side, name in (("home", home), ("away", away)):
        for n in (item.get("lineup_notes") or {}).get(side, []):
            verb = "missing" if n["impact"] < 0 else "back"
            lines.append(f"- Lineup ({name}): {n['name']} {verb}, worth {n['impact']:+.1f} Game Score vs usual")
    if m.get("fair_home") is not None:
        s = m["sides"]
        lines += [
            f"- Market consensus (vig removed): {home} {m['fair_home']:.1%}",
            f"- Best price {home}: {s['home']['dec']:.2f} at {s['home']['book']} (EV {s['home']['ev']:+.1%}); "
            f"{away}: {s['away']['dec']:.2f} at {s['away']['book']} (EV {s['away']['ev']:+.1%})",
            f"- Paper pick: {m['pick'] or 'none (no edge above thresholds)'}",
        ]
        if m.get("warning"):
            lines.append(f"- WARNING: {m['warning']}")
    else:
        lines.append("- No sportsbook prices captured yet for this game.")
    return "\n".join(lines)


def lean_text(item: dict) -> str:
    fav = item["home_name"] if item["p_home"] >= 0.5 else item["away_name"]
    p = max(item["p_home"], 1 - item["p_home"])
    return f"The models favour {fav} at {p:.0%}."


# ---------------------------------------------------------------------------
# Step 3: local agents (no AI)
# ---------------------------------------------------------------------------

def historical_agent(item: dict) -> list[Observation]:
    home, away = item["game"]["home"], item["game"]["away"]
    with db.session() as conn:
        rows = conn.execute(
            """SELECT * FROM games WHERE sport=? AND ((home=? AND away=?) OR (home=? AND away=?))
               AND state IN ('OFF','FINAL') AND game_type IN (2,3) AND home_score IS NOT NULL
               ORDER BY start_time DESC LIMIT 10""",
            (item["sport"], home, away, away, home)).fetchall()
    if not rows:
        return []
    wins = sum(1 for r in rows if (r["home"] == home) == (r["home_score"] > r["away_score"]))
    last = rows[0]
    obs = [Observation(agent="historical", category="history", entity=item["home_name"], source_type="data",
                       source_name=f"Oddity database ({item['sport'].upper()} results)",
                       claim=f"{item['home_name']} are {wins}-{len(rows) - wins} in the last {len(rows)} meetings "
                             f"(regular season + playoffs). Head-to-head records are small samples and weakly predictive."),

           Observation(agent="historical", category="history", source_type="data", source_name=f"Oddity database ({item['sport'].upper()} results)",
                       claim=f"Last meeting {last['start_time'][:10]}: {last['away']} {last['away_score']} at "
                             f"{last['home']} {last['home_score']} ({last['last_period']}).")]
    return [o.normalise() for o in obs]


def schedule_agent(item: dict) -> list[Observation]:
    f, obs = item["features"], []
    unit = "points" if item["score_markets"]["kind"] == "normal" else "goals"
    for side, name in (("home", item["home_name"]), ("away", item["away_name"])):
        for n in (item.get("lineup_notes") or {}).get(side, []):
            missing = n["impact"] < 0
            obs.append(Observation(
                agent="lineup", category="lineup", entity=n["name"], source_type="official" if n["plays"] in (0, 1) else "data",
                source_name="ESPN injury report + Oddity player model",
                stance=("favours_away" if side == "home" else "favours_home") if missing else
                       ("favours_home" if side == "home" else "favours_away"),
                claim=f"{n['name']} ({name}) {'is expected to miss' if missing else 'is expected back for'} this game "
                      f"(chance to play {n['plays']:.0%} vs usual {n['usual_availability']:.0%}); worth about "
                      f"{abs(n['impact']):.1f} Game Score to the lineup."))
    for side, name in (("home", item["home_name"]), ("away", item["away_name"])):
        if f[f"b2b_{side}"]:
            obs.append(Observation(agent="schedule", category="schedule", entity=name, source_type="data",
                                   source_name="NHL schedule",
                                   stance="favours_away" if side == "home" else "favours_home",
                                   claim=f"{name} are on the second night of a back-to-back. Historically this "
                                         f"costs a team a few points of win probability and often means rest days for stars."))
        obs.append(Observation(agent="schedule", category="stat", entity=name, source_type="data",
                               source_name="Oddity Elo / scoring model",
                               claim=f"{name}: Elo {f[f'elo_{side}']:.0f}, scoring {f[f'gf_{side}']:.1f} / allowing "
                                     f"{f[f'ga_{side}']:.1f} {unit} per game (recency-weighted), last-10 win rate "
                                     f"{f[f'form_{side}']:.0%}."))
    return [o.normalise() for o in obs]


# ---------------------------------------------------------------------------
# Reports
# ---------------------------------------------------------------------------

def _obs_lines(obs: list[tuple[int, Observation]]) -> str:
    return "\n".join(f"{i} | {o.agent} | {o.source_type} | {o.stance} | {o.claim}" for i, o in obs)


def link_citations(report: str, obs: dict[int, Observation]) -> str:
    def repl(m):
        o = obs.get(int(m.group(1)))
        if o and o.url:
            return f"[[{m.group(1)}]]({o.url})"
        return m.group(0)
    return re.sub(r"\[#(\d+)\]", repl, report)


def basic_report(item: dict, obs: list[tuple[int, Observation]], note: str) -> str:
    lines = [f"## Summary", f"{lean_text(item)} {note}", "", "## Model vs market", describe_numbers(item), "",
             "## Evidence from Oddity's own data"]
    lines += [f"- {o.claim} [#{i}]" for i, o in obs]
    return "\n".join(lines)


# ---------------------------------------------------------------------------
# The job
# ---------------------------------------------------------------------------

async def run(query: str | None = None, game_id: int | None = None,
              provider: ResearchProvider | None = None, run_id: int | None = None) -> int:
    item = await asyncio.to_thread(resolve, query, game_id)
    g = item["game"]
    if run_id is None:
        run_id = create_run(query or f"{g['away']} at {g['home']}", g.get("game_id"), item["sport"])
    ctx = {"sport": item["sport"], "home_name": item["home_name"], "away_name": item["away_name"],
           "when": g["start_time"][:16].replace("T", " ") + " UTC" if g.get("start_time") else "hypothetical matchup",
           "today": datetime.now(timezone.utc).date().isoformat(), "lean": lean_text(item)}

    observations: list[Observation] = historical_agent(item) + schedule_agent(item)
    status, error = "done", None
    try:
        provider = provider or ClaudeWebProvider()
        results = await asyncio.gather(*(provider.ask(web_prompt(a, ctx)) for a in WEB_AGENTS),
                                       return_exceptions=True)
        for spec, res in zip(WEB_AGENTS, results):
            if isinstance(res, ResearchUnavailable):
                raise res
            if isinstance(res, Exception):
                observations.append(Observation(agent=spec.name, claim=f"{spec.title} failed: {res}",
                                                source_type="other").normalise())
                continue
            text, cites = res
            found = parse_observations(spec.name, text)
            for o in found:  # fill a missing URL from the response's own citations
                if not o.url and cites:
                    o.url = cites[0]["url"]
            observations += found
        ctx["findings"] = "\n".join(f"- ({o.agent}) {o.claim}" for o in observations)
        text, cites = await provider.ask(web_prompt(CONTRARIAN, ctx))
        observations += parse_observations("contrarian", text)
        numbered = list(enumerate(observations, start=1))
        report, _ = await provider.ask(
            SYNTH_TEMPLATE.format(model_block=describe_numbers(item), obs_block=_obs_lines(numbered), **ctx),
            system=SYNTH_SYSTEM, web=False)
        report = link_citations(report, dict(numbered)) or basic_report(item, numbered, "")
    except ResearchUnavailable as e:
        status, error = "unavailable", str(e)
        numbered = list(enumerate(observations, start=1))
        report = basic_report(item, numbered, "Web research is off: " + str(e))
    except Exception as e:  # keep what we have; never lose the run
        status, error = "error", f"{type(e).__name__}: {e}"
        numbered = list(enumerate(observations, start=1))
        report = basic_report(item, numbered, f"Research stopped early ({error}).")

    header = f"# {item['away_name']} at {item['home_name']}\n_{ctx['when']} · model {item['model_version']}_\n\n"
    save_run(run_id, g.get("game_id"), header + report, status, error, observations)
    return run_id


def create_run(query: str, game_id: int | None, sport: str = "nba") -> int:
    with db.session() as conn:
        cur = conn.execute("INSERT INTO research_runs(sport, game_id, query, status, created_at) VALUES(?,?,?,?,?)",
                           (sport, game_id, query, "running", db.now_iso()))
        return cur.lastrowid


def save_run(run_id, game_id, report, status, error, observations: list[Observation]) -> None:
    stamp = db.now_iso()
    with db.session() as conn:
        for o in observations:
            conn.execute(
                """INSERT INTO research_sources(run_id, game_id, agent, claim, category, entity, stance, source_type,
                   source_name, url, published_at, collected_at, confidence) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (run_id, game_id, o.agent, o.claim, o.category, o.entity, o.stance, o.source_type,
                 o.source_name, o.url, o.published_at, stamp, o.confidence))
        conn.execute("UPDATE research_runs SET status=?, report_md=?, error=? WHERE run_id=?",
                     (status, report, error, run_id))


def get_run(run_id: int) -> dict | None:
    with db.session() as conn:
        run = conn.execute("SELECT * FROM research_runs WHERE run_id=?", (run_id,)).fetchone()
        if not run:
            return None
        sources = [dict(r) for r in conn.execute(
            "SELECT * FROM research_sources WHERE run_id=? ORDER BY id", (run_id,))]
    return {**dict(run), "sources": sources}


def list_runs(limit: int = 20) -> list[dict]:
    with db.session() as conn:
        return [dict(r) for r in conn.execute(
            "SELECT run_id, sport, game_id, query, status, created_at FROM research_runs ORDER BY run_id DESC LIMIT ?",
            (limit,))]
