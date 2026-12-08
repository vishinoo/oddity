"""The feature builder: turns game history into numbers for each game, point-in-time.

This is where data leakage is prevented (CONCEPTS §9). One chronological pass walks every
game in start-time order. For each game it:

  1. "releases" results of earlier games that would really be known by puck drop / tip-off
     (start + RESULT_DELAY_HOURS <= this game's start), updating team state;
  2. snapshots each team's state into this game's feature row (BEFORE its own result);
  3. queues this game's result to be released later.

So a feature row only ever contains information that existed before that game started.
tests/test_models_and_features.py proves it: deleting all future games must not change a row.

The same pass serves backtests (every historical game) and live predictions (upcoming
games at the end of the list). Sport-specific behaviour comes from oddity/sports.py.
"""
from __future__ import annotations

import heapq
import json
import math
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta

from . import config
from .db import parse_time
from .sports import Sport

FINAL_STATES = {"FINAL", "OFF"}
ELO_START = 1500.0


@dataclass
class TeamState:
    elo: float = ELO_START
    gf: float | None = None       # recency-weighted points/goals scored per game
    ga: float | None = None       # ... allowed
    games: int = 0                # games this season
    season: int | None = None
    recent: list = field(default_factory=list)       # last 10 results (1 win / 0 loss)
    starts: list = field(default_factory=list)       # recent scheduled start times
    road_streak: int = 0          # consecutive away games (incl. scheduled)


@dataclass
class PlayerState:
    team: str
    value: float = 0.0     # recency-weighted Game Score per game played
    played: int = 0        # games played (for shrinkage toward replacement level)
    avail: float = 0.0     # recency-weighted share of his team's games he played in


REPLACEMENT_GS = 6.0       # Game Score of a typical end-of-bench replacement player
PLAYER_ALPHA = 0.035       # recency weighting for player value (Game Score)
TRADE_AVAIL = None          # availability reset on a trade (None = keep his old availability)
AVAIL_ALPHA = 0.03          # recency weighting for availability (share of games played)


@dataclass
class League:
    home_pts: float
    away_pts: float
    home_win_rate: float = 0.56
    three_pct: float = 0.36       # league 3-point %, for the shooting-luck adjustment
    n: int = 0


def elo_expected(r_home: float, r_away: float, home_adv: float) -> float:
    """CONCEPTS §7a: P(home wins) from the rating gap."""
    return 1 / (1 + 10 ** ((r_away - (r_home + home_adv)) / 400))


class FeatureBuilder:
    """`overrides` lets experiments change any Sport setting, e.g. {"elo_k": 25}."""

    def __init__(self, sport: Sport, **overrides):
        self.s = replace(sport, **overrides) if overrides else sport
        self.teams: dict[str, TeamState] = {}
        self.league = League(self.s.league_home, self.s.league_away)
        self._pending: list = []  # heap of (known_at, seq, game) results not yet released
        self._seq = 0
        self.alpha = 1 - 0.5 ** (1 / self.s.halflife_games)
        # Player availability (NBA). players_by_game: {game_id: [player rows]} from player_games.
        self.players_by_game: dict[int, list[dict]] = {}
        self.injuries: dict[int, float] = {}   # live: athlete_id -> probability he plays
        self.pstate: dict[int, PlayerState] = {}
        self.roster: dict[str, set[int]] = {}
        self.notes: dict = {}                  # game_id -> {"home": [...], "away": [...]} lineup notes
        self.last_notes_home: list = []
        self.last_notes_away: list = []

    @property
    def home_adv(self) -> float:
        return self.s.elo_home_adv

    # ---- state updates -----------------------------------------------------

    def _team(self, abbrev: str, season: int) -> TeamState:
        t = self.teams.setdefault(abbrev, TeamState())
        if t.season != season:
            # New season: regress Elo toward the mean, partially forget scoring rates.
            if t.season is not None:
                t.elo = ELO_START + (t.elo - ELO_START) * (1 - self.s.elo_regress)
                avg = (self.league.home_pts + self.league.away_pts) / 2
                if t.gf is not None:
                    t.gf = (t.gf + avg) / 2
                    t.ga = (t.ga + avg) / 2
            t.season, t.games, t.recent = season, 0, []
        return t

    def _ewma(self, old: float | None, new: float) -> float:
        return new if old is None else old + self.alpha * (new - old)

    def adjusted_scores(self, g: dict) -> tuple[float, float]:
        """Final score, optionally corrected for 3-point shooting luck (NBA).

        A team that shot 50% from three probably won't again. Swap each team's actual
        made threes for the number a league-average shooter makes on the same attempts.
        """
        hs, as_ = float(g["home_score"]), float(g["away_score"])
        if self.s.shootouts and g.get("last_period") == "SO":
            hs = as_ = min(hs, as_)  # shootout "goals" aren't real goals
        stats = game_stats(g)
        if self.s.luck_adjust and stats:
            p3 = self.league.three_pct
            for side in ("home", "away"):
                st = stats.get(side) or {}
                if "threePointFieldGoalsAttempted" in st and "threePointFieldGoalsMade" in st:
                    luck = float(self.s.luck_adjust) * 3 * (st["threePointFieldGoalsMade"] - p3 * st["threePointFieldGoalsAttempted"])
                    if side == "home":
                        hs -= luck
                    else:
                        as_ -= luck
        return hs, as_

    def _apply_result(self, g: dict) -> None:
        h, a = self._team(g["home"], g["season"]), self._team(g["away"], g["season"])
        home_won = g["home_score"] > g["away_score"]
        hadv = 0.0 if g.get("neutral") else self.home_adv
        expected = elo_expected(h.elo, a.elo, hadv)
        k = self.s.elo_k
        if self.s.shootouts and g.get("last_period") == "SO":
            k *= 0.5  # shootouts are close to coin flips
        if self.s.elo_mov:
            # Margin-of-victory multiplier: big wins move ratings more, but less so when a
            # heavy favourite wins big (that was expected), to avoid ratings running away.
            mov = abs(g["home_score"] - g["away_score"])
            winner_gap = (h.elo + hadv - a.elo) * (1 if home_won else -1)
            k *= ((mov + 3) ** 0.8) / (7.5 + 0.006 * winner_gap)
        delta = k * ((1.0 if home_won else 0.0) - expected)
        h.elo += delta
        a.elo -= delta

        hs, as_ = self.adjusted_scores(g)
        h.gf, h.ga = self._ewma(h.gf, hs), self._ewma(h.ga, as_)
        a.gf, a.ga = self._ewma(a.gf, as_), self._ewma(a.ga, hs)
        for t, won in ((h, home_won), (a, not home_won)):
            t.games += 1
            t.recent = (t.recent + [1 if won else 0])[-10:]
        lg, w = self.league, 0.003
        lg.home_pts += w * (hs - lg.home_pts)
        lg.away_pts += w * (as_ - lg.away_pts)
        lg.home_win_rate += w * ((1.0 if home_won else 0.0) - lg.home_win_rate)
        stats = game_stats(g)
        if stats:
            for side in ("home", "away"):
                st = stats.get(side) or {}
                if st.get("threePointFieldGoalsAttempted"):
                    pct = st["threePointFieldGoalsMade"] / st["threePointFieldGoalsAttempted"]
                    lg.three_pct += 0.002 * (pct - lg.three_pct)
        lg.n += 1
        self._apply_players(g)

    # ---- players -------------------------------------------------------------

    def _player_value(self, ps: PlayerState) -> float:
        """Value above replacement, shrunk toward replacement for players with few games."""
        w = ps.played / (ps.played + 5)
        return w * ps.value + (1 - w) * REPLACEMENT_GS - REPLACEMENT_GS

    def _apply_players(self, g: dict) -> None:
        rows = self.players_by_game.get(g["game_id"])
        if not rows:
            return
        by_team: dict[str, dict[int, dict]] = {}
        for r in rows:
            by_team.setdefault(r["team"], {})[r["player_id"]] = r
        for team, lines in by_team.items():
            for pid, r in lines.items():
                ps = self.pstate.get(pid)
                if ps is None:  # first sighting: assume his first game shows his usual role
                    ps = self.pstate[pid] = PlayerState(team=team, avail=1.0 if r["played"] else 0.0)
                if ps.team != team:  # traded: move him to the new roster
                    self.roster.get(ps.team, set()).discard(pid)
                    ps.team = team
                    ps.avail = TRADE_AVAIL if TRADE_AVAIL is not None else ps.avail
                self.roster.setdefault(team, set()).add(pid)
                if r["played"]:
                    ps.value = r["game_score"] if ps.played == 0 else ps.value + PLAYER_ALPHA * (r["game_score"] - ps.value)
                    ps.played += 1
            for pid in self.roster.get(team, set()):
                ps = self.pstate[pid]
                played = 1.0 if lines.get(pid, {}).get("played") else 0.0
                ps.avail += AVAIL_ALPHA * (played - ps.avail)

    def availability(self, team: str, game_id: int | None) -> tuple[float, list[dict]]:
        """How much stronger/weaker than usual this team's lineup is tonight, in Game Score units.

        Backtest: who actually suited up (the lineup is public at tip-off).
        Live: the injury report's probability that each player plays.
        """
        rows = {r["player_id"]: r for r in self.players_by_game.get(game_id, []) if r["team"] == team}
        delta, notes = 0.0, []
        for pid in self.roster.get(team, set()):
            ps = self.pstate[pid]
            val = self._player_value(ps)
            if rows:
                plays = 1.0 if rows.get(pid, {}).get("played") else 0.0
            elif pid in self.injuries:
                plays = self.injuries[pid]
            else:
                plays = ps.avail  # no news: expect his usual availability
            d = (plays - ps.avail) * val
            delta += d
            if abs(d) >= 1.5:
                notes.append({"player_id": pid, "impact": round(d, 1), "value": round(val, 1),
                              "usual_availability": round(ps.avail, 2), "plays": round(plays, 2)})
        return delta, sorted(notes, key=lambda n: n["impact"])

    def _release_until(self, t: datetime) -> None:
        while self._pending and self._pending[0][0] <= t:
            _, _, g = heapq.heappop(self._pending)
            self._apply_result(g)

    # ---- the pass ----------------------------------------------------------

    def _shrunk(self, value: float | None, games: int, prior: float) -> float:
        """Blend a team's rate with the league average; early season leans on the average."""
        if value is None:
            return prior
        w = games / (games + self.s.prior_games)
        return w * value + (1 - w) * prior

    def features_for(self, g: dict, start: datetime) -> dict:
        h, a = self._team(g["home"], g["season"]), self._team(g["away"], g["season"])
        lg = self.league
        avg = (lg.home_pts + lg.away_pts) / 2
        neutral = 1.0 if g.get("neutral") else 0.0

        def rest(t: TeamState) -> float:
            if not t.starts:
                return self.s.rest_cap_days
            return max(0.0, min(self.s.rest_cap_days, (start - t.starts[-1]).total_seconds() / 86400))

        def dense(t: TeamState) -> float:
            """Third game in four nights (including this one)."""
            window = [s for s in t.starts if (start - s).total_seconds() < 3.6 * 86400]
            return 1.0 if len(window) >= 2 else 0.0

        rest_h, rest_a = rest(h), rest(a)
        avail_h, self.last_notes_home = self.availability(g["home"], g.get("game_id"))
        avail_a, self.last_notes_away = self.availability(g["away"], g.get("game_id"))
        if g.get("game_id") is not None and (self.last_notes_home or self.last_notes_away):
            self.notes[g["game_id"]] = {"home": self.last_notes_home, "away": self.last_notes_away}
        return {
            "avail_home": avail_h,
            "avail_away": avail_a,
            "elo_home": h.elo,
            "elo_away": a.elo,
            "elo_diff": h.elo - a.elo,
            "home_adv": 0.0 if neutral else self.home_adv,
            "neutral": neutral,
            "gf_home": self._shrunk(h.gf, h.games, avg),
            "ga_home": self._shrunk(h.ga, h.games, avg),
            "gf_away": self._shrunk(a.gf, a.games, avg),
            "ga_away": self._shrunk(a.ga, a.games, avg),
            "league_home_pts": lg.home_pts,
            "league_away_pts": lg.away_pts,
            "league_home_win": lg.home_win_rate,
            "rest_home": rest_h,
            "rest_away": rest_a,
            "b2b_home": 1.0 if rest_h < self.s.b2b_days else 0.0,
            "b2b_away": 1.0 if rest_a < self.s.b2b_days else 0.0,
            "dense_home": dense(h),
            "dense_away": dense(a),
            "road_trip_away": float(min(a.road_streak + 1, 6)),
            "form_home": sum(h.recent) / len(h.recent) if h.recent else 0.5,
            "form_away": sum(a.recent) / len(a.recent) if a.recent else 0.5,
            "games_home": float(h.games),
            "games_away": float(a.games),
        }

    def run(self, games: list[dict], include_preseason: bool = False,
            players: dict[int, list[dict]] | None = None) -> list[dict]:
        """Return [{game..., 'features': {...}}] for every game, in start order.

        Preseason games are skipped (rosters are not real), but their schedule
        still counts for rest days.
        """
        if players is not None:
            self.players_by_game = players
        out = []
        for g in sorted(games, key=lambda x: (x["start_time"], x["game_id"])):
            start = parse_time(g["start_time"])
            self._release_until(start)
            if g["game_type"] != 1 or include_preseason:
                feats = self.features_for(g, start)
                out.append({**g, "features": feats})
                if g["state"] in FINAL_STATES and g["home_score"] is not None:
                    known_at = start + timedelta(hours=config.RESULT_DELAY_HOURS)
                    heapq.heappush(self._pending, (known_at, self._seq, g))
                    self._seq += 1
            # The schedule is public in advance, so rest and travel may use every scheduled game.
            h, a = self._team(g["home"], g["season"]), self._team(g["away"], g["season"])
            for t in (h, a):
                t.starts = (t.starts + [start])[-4:]
            h.road_streak = 0
            if not g.get("neutral"):
                a.road_streak += 1
        return out

    def flush(self, until: datetime) -> None:
        """Release results known by `until` (used for current team ratings)."""
        self._release_until(until)


def game_stats(g: dict) -> dict | None:
    """Box-score totals, whether the game came from a source (dict) or the database (JSON text)."""
    stats = g.get("stats") or g.get("stats_json")
    return json.loads(stats) if isinstance(stats, str) else stats


def home_won(g: dict) -> int | None:
    if g["state"] not in FINAL_STATES or g["home_score"] is None:
        return None
    if g["home_score"] == g["away_score"]:
        return None  # a tie (postponed/abandoned): no moneyline result
    return int(g["home_score"] > g["away_score"])


def logit(p: float) -> float:
    p = min(max(p, 1e-6), 1 - 1e-6)
    return math.log(p / (1 - p))
