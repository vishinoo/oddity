"""NBA data from ESPN's free public scoreboard API. No key needed.

  /scoreboard?dates=YYYYMMDD  -> that day's games: scores, box-score totals and,
                                 for upcoming games, DraftKings moneyline/spread/total

Each season's response includes a calendar of game dates, so we only ask for days with games.
"""
from __future__ import annotations

import json
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime

import httpx

from ..market import parse_odds

BASE = "https://site.api.espn.com/apis/site/v2/sports/basketball/nba"
_client = httpx.Client(timeout=30, follow_redirects=True, headers={"User-Agent": "oddity-research/0.2"})

STATE = {"pre": "FUT", "in": "LIVE", "post": "FINAL"}
TYPE = {1: 1, 2: 2, 3: 3, 5: 3}  # ESPN season type -> ours (5 = play-in, counted with playoffs)
STATS = ("fieldGoalsAttempted", "fieldGoalsMade", "threePointFieldGoalsAttempted",
         "threePointFieldGoalsMade", "freeThrowsAttempted", "freeThrowsMade", "rebounds", "assists")


def _get(params: dict) -> dict:
    for attempt in range(5):
        try:
            r = _client.get(f"{BASE}/scoreboard", params=params)
            if r.status_code in (429, 500, 502, 503):
                time.sleep(1.5 * (attempt + 1))
                continue
            r.raise_for_status()
            return r.json()
        except httpx.TransportError:
            time.sleep(1.5 * (attempt + 1))
    raise RuntimeError(f"ESPN kept failing for {params}")


def parse_event(e: dict) -> dict | None:
    c = e["competitions"][0]
    sides = {t["homeAway"]: t for t in c["competitors"]}
    if set(sides) != {"home", "away"} or any("abbreviation" not in t.get("team", {}) for t in sides.values()):
        return None  # teams not decided yet (e.g. future playoff slots)
    status = c["status"]["type"]
    state = "OFF" if status.get("name") == "STATUS_POSTPONED" else STATE.get(status["state"], "FUT")
    if status["state"] == "post" and not status.get("completed"):
        state = "OFF"  # postponed/cancelled
    period = c["status"].get("period") or 0

    def team(t):
        tm = t["team"]
        return {"abbrev": tm["abbreviation"], "name": tm.get("displayName", tm["abbreviation"]),
                "nickname": tm.get("name") or tm.get("shortDisplayName", tm["abbreviation"])}

    def stats(t):
        vals = {s["name"]: s.get("displayValue") for s in t.get("statistics") or []}
        out = {}
        for k in STATS:
            try:
                out[k] = float(vals[k])
            except (KeyError, TypeError, ValueError):
                pass
        return out

    final = state == "FINAL"
    home, away = sides["home"], sides["away"]
    season_year = e["season"]["year"]
    return {
        "sport": "nba",
        "game_id": int(e["id"]),
        "season": (season_year - 1) * 10000 + season_year,
        "game_type": TYPE.get(e["season"].get("type"), 2),
        "start_time": e["date"].replace("Z", ":00Z") if len(e["date"]) == 17 else e["date"],
        "home": home["team"]["abbreviation"], "away": away["team"]["abbreviation"],
        "venue": (c.get("venue") or {}).get("fullName"),
        "neutral": 1 if c.get("neutralSite") else 0,
        "state": state,
        "home_score": int(home["score"]) if final and home.get("score") else None,
        "away_score": int(away["score"]) if final and away.get("score") else None,
        "last_period": ("OT" if period > 4 else "REG") if final else None,
        "stats": {"home": stats(home), "away": stats(away)} if final else None,
        "teams": [team(home), team(away)],
    }


def parse_odds_rows(e: dict) -> list[dict]:
    c = e["competitions"][0]
    rows = []
    for o in c.get("odds") or []:
        ml = o.get("moneyline") or {}
        try:
            h = parse_odds((ml["home"].get("close") or ml["home"]["open"])["odds"])
            a = parse_odds((ml["away"].get("close") or ml["away"]["open"])["odds"])
        except (KeyError, TypeError, ValueError):
            continue
        rows.append({"game_id": int(e["id"]), "book": o["provider"].get("name", "ESPN"),
                     "home_dec": round(h, 4), "away_dec": round(a, 4),
                     "spread": o.get("spread"), "total": o.get("overUnder")})
    return rows


def fetch_day(day: date) -> tuple[list[dict], list[dict], dict]:
    data = _get({"dates": day.strftime("%Y%m%d")})
    games, odds = [], []
    for e in data.get("events", []):
        g = parse_event(e)
        if g:
            games.append(g)
            odds.extend(parse_odds_rows(e))
    return games, odds, data


def fetch_season(season: int, on_progress=None) -> list[dict]:
    end_year = season % 10000
    # Any mid-season date returns that season's calendar of game days.
    _, _, data = fetch_day(date(end_year, 1, 15))
    cal = data["leagues"][0].get("calendar") or []
    days = sorted({datetime.fromisoformat(d.replace("Z", "+00:00")).date() for d in cal})
    # ESPN's calendar dates are US-local days at 07:00Z; query the local date.
    games: dict[int, dict] = {}
    with ThreadPoolExecutor(max_workers=6) as pool:
        for i, (gs, _, _) in enumerate(pool.map(fetch_day, days)):
            for g in gs:
                if g["season"] == season:
                    games[g["game_id"]] = g
            if on_progress and i % 20 == 0:
                on_progress(days[i])
    return list(games.values())


def fetch_scoreboard(day: date) -> tuple[list[dict], list[dict]]:
    games, odds, _ = fetch_day(day)
    return games, odds


# ---------------------------------------------------------------------------
# Players: who played, how much and how well (for the availability feature)
# ---------------------------------------------------------------------------

def _num(s: str) -> float:
    try:
        return float(str(s).replace("+", ""))
    except ValueError:
        return 0.0


def _made_att(s: str) -> tuple[float, float]:
    try:
        m, a = str(s).split("-")
        return float(m), float(a)
    except ValueError:
        return 0.0, 0.0


def game_score(st: dict) -> float:
    """John Hollinger's Game Score: one number for a player's box-score line (~10 = average game)."""
    return (st["PTS"] + 0.4 * st["FGM"] - 0.7 * st["FGA"] - 0.4 * (st["FTA"] - st["FTM"])
            + 0.7 * st["OREB"] + 0.3 * st["DREB"] + st["STL"] + 0.7 * st["AST"] + 0.7 * st["BLK"]
            - 0.4 * st["PF"] - st["TO"])


def _get_summary(game_id: int) -> dict | None:
    """ESPN sometimes answers python's HTTP client with 403 after many requests while still
    serving curl, so fall back to curl before giving up."""
    for attempt in range(3):
        try:
            r = _client.get(f"{BASE}/summary", params={"event": game_id}, timeout=15)
            if r.status_code == 200:
                return r.json()
        except httpx.HTTPError:
            pass
        try:
            out = subprocess.run(["curl", "-sf", "--compressed", "--max-time", "15",
                                  f"{BASE}/summary?event={game_id}"], capture_output=True, timeout=20)
            if out.returncode == 0 and out.stdout:
                return json.loads(out.stdout)
        except (OSError, subprocess.SubprocessError, ValueError):
            pass
        time.sleep(1 + attempt)
    return None


def fetch_players(game_id: int) -> list[dict]:
    data = _get_summary(game_id)
    if data is None:
        return []
    rows = []
    for team in data.get("boxscore", {}).get("players", []):
        abbrev = team["team"]["abbreviation"]
        block = team["statistics"][0]
        labels = block.get("labels") or block.get("names") or []
        for a in block.get("athletes", []):
            played = not a.get("didNotPlay") and bool(a.get("stats"))
            st = dict(zip(labels, a.get("stats") or []))
            row = {"game_id": game_id, "team": abbrev, "player_id": int(a["athlete"]["id"]),
                   "name": a["athlete"].get("displayName", ""), "starter": int(bool(a.get("starter"))),
                   "played": int(played), "minutes": 0.0, "game_score": 0.0, "plus_minus": 0.0,
                   "reason": a.get("reason")}
            if played:
                fgm, fga = _made_att(st.get("FG", "0-0"))
                ftm, fta = _made_att(st.get("FT", "0-0"))
                vals = {"PTS": _num(st.get("PTS", 0)), "FGM": fgm, "FGA": fga, "FTM": ftm, "FTA": fta,
                        "OREB": _num(st.get("OREB", 0)), "DREB": _num(st.get("DREB", 0)), "STL": _num(st.get("STL", 0)),
                        "AST": _num(st.get("AST", 0)), "BLK": _num(st.get("BLK", 0)), "PF": _num(st.get("PF", 0)),
                        "TO": _num(st.get("TO", 0))}
                row.update(minutes=_num(st.get("MIN", 0)), game_score=round(game_score(vals), 2),
                           plus_minus=_num(st.get("+/-", 0)))
            rows.append(row)
    return rows


INJURY_PLAY_PROB = {"out": 0.0, "doubtful": 0.25, "questionable": 0.5, "day-to-day": 0.6, "probable": 0.9}


def fetch_injuries() -> list[dict]:
    """Current injury report: [{team, player_id, name, status, play_prob, comment, date}]."""
    r = _client.get(f"{BASE}/injuries")
    r.raise_for_status()
    out = []
    for team in r.json().get("injuries", []):
        for inj in team.get("injuries", []):
            ath = inj.get("athlete") or {}
            status = (inj.get("status") or "").strip()
            team_abbrev = (ath.get("team") or {}).get("abbreviation")
            out.append({"team": team_abbrev, "team_name": team.get("displayName"),
                        "player_id": int(inj["id"]) if str(inj.get("id", "")).isdigit() else None,
                        "athlete_id": int((ath.get("links") or [{}])[0].get("href", "/id/0/").split("/id/")[-1].split("/")[0] or 0)
                        if ath.get("links") else None,
                        "name": ath.get("displayName", ""), "status": status,
                        "play_prob": INJURY_PLAY_PROB.get(status.lower(), 0.5),
                        "comment": inj.get("shortComment"), "date": inj.get("date")})
    return out
