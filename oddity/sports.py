"""Sport definitions: everything that differs between leagues lives here.

The engine (features, models, market, journal) is the same for every sport.
A Sport says where the data comes from and how scoring behaves.
NBA is the default. NHL stays available.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Sport:
    key: str
    name: str
    unit: str                  # "points" / "goals"
    seasons: tuple[int, ...]   # history to download, e.g. 20242025 = the 2024-25 season
    score_model: str           # "normal" (points margin) or "poisson" (goal counts)

    # Elo (CONCEPTS §7a)
    elo_k: float
    elo_home_adv: float
    elo_regress: float         # share pulled back to 1500 between seasons
    elo_mov: bool              # scale updates by margin of victory

    # Scoring rates
    halflife_games: float      # recency weighting of points/goals for and against
    prior_games: float         # early-season shrink toward league average
    league_home: float         # starting league averages
    league_away: float

    # Schedule
    rest_cap_days: float
    b2b_days: float            # rest below this = back-to-back

    # Score model spread (normal model only)
    margin_sd: float = 0.0
    total_sd: float = 0.0
    spread_lines: tuple[float, ...] = ()
    total_lines: tuple[float, ...] = ()

    # Training
    min_train_games: int = 600
    shootouts: bool = False    # NHL: shootout results count half in Elo
    avail_pts: float = 0.0     # NBA: points of margin per Game Score point of missing/returning players
    avail_elo: float = 0.0     # the same lineup change expressed in Elo points
    luck_adjust: float = 0.0   # NBA: share of 3-point shooting luck removed from margins (0 = off, 1 = all)


NBA = Sport(
    key="nba", name="NBA", unit="points", score_model="normal",
    seasons=(20202021, 20212022, 20222023, 20232024, 20242025, 20252026),
    # Tuned by walk-forward experiments (docs/CONCEPTS.md §9): home edge 50 Elo points,
    # 40% pull back to average each summer, recent form weighted over ~10 games.
    elo_k=20.0, elo_home_adv=50.0, elo_regress=0.4, elo_mov=True,
    halflife_games=10, prior_games=3, league_home=114.0, league_away=111.5,
    rest_cap_days=4, b2b_days=1.5,
    margin_sd=12.5, total_sd=18.0, spread_lines=(-7.5, -4.5, -1.5, 1.5, 4.5, 7.5),
    total_lines=(215.5, 225.5, 235.5),
    min_train_games=800, luck_adjust=0.75, avail_pts=0.12, avail_elo=3.5,
)

NHL = Sport(
    key="nhl", name="NHL", unit="goals", score_model="poisson",
    seasons=(20212022, 20222023, 20232024, 20242025, 20252026),
    elo_k=14.0, elo_home_adv=20.0, elo_regress=1 / 3, elo_mov=False,
    halflife_games=12, prior_games=8, league_home=3.1, league_away=2.9,
    rest_cap_days=4, b2b_days=1.5,
    total_lines=(5.5, 6.5), min_train_games=600, shootouts=True,
)

SPORTS = {s.key: s for s in (NBA, NHL)}
DEFAULT = "nba"


def get(key: str | None) -> Sport:
    return SPORTS[(key or DEFAULT).lower()]
