"""Every tunable number in Oddity lives here, so you can find and change them in one place.

Concept references point at docs/CONCEPTS.md.
"""
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.environ.get("ODDITY_DATA_DIR", ROOT / "data"))
DB_PATH = DATA_DIR / "oddity.db"
WEB_DIR = ROOT / "web"

# --- Data sources -----------------------------------------------------------
NHL_WEB = "https://api-web.nhle.com/v1"  # free, no key: schedules, scores, live odds
HISTORY_SEASONS = [20212022, 20222023, 20232024, 20242025, 20252026]  # + current season

# A finished game's result only becomes "known" this many hours after puck drop.
# The feature builder uses it to avoid leakage from games still in progress (CONCEPTS §9).
RESULT_DELAY_HOURS = 4

# --- Elo (CONCEPTS §7a) -----------------------------------------------------
ELO_START = 1500.0
ELO_K = 14.0            # how fast ratings react to a result (tuned on 2021-23 only: `oddity tune-elo`)
ELO_HOME_ADV = 20.0     # rating points added to the home team (tuned the same way)
ELO_SEASON_REGRESS = 1 / 3  # pull ratings 1/3 back toward 1500 between seasons

# --- Scoring-rate tracking for Poisson (CONCEPTS §7c) ------------------------
EWMA_HALFLIFE_GAMES = 12  # recent games count more; weight halves every 12 games
PRIOR_GAMES = 8           # shrink early-season rates toward league average as if
                          # the team had already played this many average games

# --- Walk-forward training (CONCEPTS §9) -------------------------------------
RETRAIN_EVERY_DAYS = 30
MIN_TRAIN_GAMES = 600

# --- Paper trading rules (CONCEPTS §3-4, §13) --------------------------------
PAPER_BANKROLL = 1000.0
MIN_EDGE = 0.025        # our prob must beat the fair market prob by 2.5 points...
MIN_EV = 0.03           # ...and expected value must be at least +3%
KELLY_FRACTION = 0.25   # quarter Kelly
MAX_STAKE_PCT = 0.02    # never stake more than 2% of bankroll on one game
SUSPICIOUS_EDGE = 0.07   # flag (don't hide) edges this big: CONCEPTS §3 rule of thumb
MAX_OVERROUND = 1.12    # ignore book prices whose margin looks wrong (e.g. 3-way markets)

# --- Research agents (CONCEPTS §10) ------------------------------------------
RESEARCH_MODEL = os.environ.get("ODDITY_RESEARCH_MODEL", "claude-opus-5-5")
RESEARCH_EFFORT = os.environ.get("ODDITY_RESEARCH_EFFORT", "medium")
RESEARCH_MAX_SEARCHES = 5  # web searches per agent

# Background refresh while the server runs (odds snapshots build CLV history)
REFRESH_MINUTES = 15
