"""The database: SQLite file at data/oddity.db.

Design rule (HOW_THE_CODE_WORKS §8): anything that changes over time is stored
append-only with a timestamp — odds snapshots, research observations, predictions.
We never overwrite what we knew at a given moment, so history can be replayed honestly.

SQLite is used so there is nothing to install. The SQL is plain enough to move to
PostgreSQL later.
"""
import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS teams (
    sport       TEXT NOT NULL,          -- "nba" / "nhl"
    abbrev      TEXT NOT NULL,
    name        TEXT NOT NULL,          -- "Boston Celtics"
    nickname    TEXT NOT NULL,          -- "Celtics"
    PRIMARY KEY (sport, abbrev)
);

-- One row per game. Schedule info + final score once the game is over.
CREATE TABLE IF NOT EXISTS games (
    game_id     INTEGER PRIMARY KEY,    -- the source's id (NHL API or ESPN; they never collide)
    sport       TEXT NOT NULL,
    season      INTEGER NOT NULL,
    game_type   INTEGER NOT NULL,       -- 1 preseason, 2 regular season, 3 playoffs
    start_time  TEXT NOT NULL,          -- UTC ISO-8601
    home        TEXT NOT NULL,
    away        TEXT NOT NULL,
    venue       TEXT,
    state       TEXT NOT NULL,          -- FUT / PRE / LIVE / CRIT / FINAL / OFF
    home_score  INTEGER,
    away_score  INTEGER,
    last_period TEXT,                   -- REG / OT / SO
    neutral     INTEGER NOT NULL DEFAULT 0,  -- 1 = neutral site, no home advantage
    stats_json  TEXT,                   -- box-score totals when the source has them (NBA)
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS games_start ON games(sport, start_time);

-- Every price we have ever seen. Append-only: line movement and CLV come from here.
CREATE TABLE IF NOT EXISTS odds_snapshots (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    game_id     INTEGER NOT NULL,
    book        TEXT NOT NULL,
    home_dec    REAL NOT NULL,          -- decimal odds, moneyline (incl. overtime)
    away_dec    REAL NOT NULL,
    spread      REAL,                   -- home spread when the source gives one (NBA)
    total       REAL,                   -- over/under line when given
    captured_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS odds_game ON odds_snapshots(game_id, captured_at);

-- One row per research request.
CREATE TABLE IF NOT EXISTS research_runs (
    run_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    sport       TEXT NOT NULL DEFAULT 'nba',
    game_id     INTEGER,
    query       TEXT NOT NULL,
    status      TEXT NOT NULL,          -- running / done / unavailable / error
    report_md   TEXT,
    error       TEXT,
    created_at  TEXT NOT NULL
);

-- Observations from research agents: a claim with a paper trail (CONCEPTS §10).
CREATE TABLE IF NOT EXISTS research_sources (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    run_id       INTEGER NOT NULL,
    game_id      INTEGER,
    agent        TEXT NOT NULL,
    claim        TEXT NOT NULL,
    category     TEXT NOT NULL,
    entity       TEXT,
    stance       TEXT,                  -- favours_home / favours_away / neutral
    source_type  TEXT NOT NULL,         -- official / reporter / major_media / social / data / other
    source_name  TEXT,
    url          TEXT,
    published_at TEXT,
    collected_at TEXT NOT NULL,
    confidence   REAL NOT NULL
);

-- Trained model parameters, versioned. Every prediction says which version made it.
CREATE TABLE IF NOT EXISTS model_versions (
    version     TEXT PRIMARY KEY,
    sport       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    trained_through TEXT NOT NULL,      -- latest game start used in training
    params_json TEXT NOT NULL
);

-- Every prediction ever made. Append-only: this is the prediction journal (CONCEPTS §12).
CREATE TABLE IF NOT EXISTS predictions (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    sport         TEXT NOT NULL,
    game_id       INTEGER NOT NULL,
    made_at       TEXT NOT NULL,
    model_version TEXT NOT NULL,
    p_elo         REAL NOT NULL,        -- each model's P(home wins, incl. OT/SO)
    p_score       REAL NOT NULL,        -- score model: Poisson (NHL) or points margin (NBA)
    p_logistic    REAL NOT NULL,
    p_home        REAL NOT NULL,        -- the ensemble's final answer
    exp_home      REAL NOT NULL,        -- expected points/goals
    exp_away      REAL NOT NULL,
    fair_home     REAL,                 -- market consensus, vig removed (NULL = no odds)
    best_home_dec REAL, best_home_book TEXT,
    best_away_dec REAL, best_away_book TEXT,
    ev_home       REAL, ev_away REAL,
    pick          TEXT,                 -- 'home' / 'away' / NULL (no bet)
    pick_dec      REAL,
    stake         REAL,                 -- paper money
    features_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS pred_game ON predictions(game_id, made_at);

-- What happened, added after the game (CONCEPTS §5, §12).
CREATE TABLE IF NOT EXISTS settlements (
    prediction_id INTEGER PRIMARY KEY,
    settled_at    TEXT NOT NULL,
    home_won      INTEGER NOT NULL,
    close_fair_home REAL,               -- closing consensus, vig removed
    pnl           REAL,                 -- paper profit/loss (NULL if no bet)
    clv           REAL                  -- closing line value of the pick (NULL if no bet)
);

CREATE TABLE IF NOT EXISTS backtests (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sport       TEXT NOT NULL,
    created_at  TEXT NOT NULL,
    model_version TEXT,
    summary_json TEXT NOT NULL
);

-- One row per player per game (NBA): who played, minutes, Game Score. Feeds the availability feature.
CREATE TABLE IF NOT EXISTS player_games (
    game_id     INTEGER NOT NULL,
    team        TEXT NOT NULL,
    player_id   INTEGER NOT NULL,
    name        TEXT NOT NULL,
    starter     INTEGER NOT NULL,
    played      INTEGER NOT NULL,       -- 0 = did not play (injury, rest, coach's decision)
    minutes     REAL NOT NULL,
    game_score  REAL NOT NULL,
    plus_minus  REAL NOT NULL,
    reason      TEXT,
    PRIMARY KEY (game_id, player_id)
);

-- Your own paper bets: logged by hand from the dashboard, editable, settled from the game result.
-- Kept apart from `predictions`, which are Oddity's locked, written-before-tip-off record (CONCEPTS §12).
CREATE TABLE IF NOT EXISTS my_bets (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    sport       TEXT NOT NULL,
    game_id     INTEGER NOT NULL,
    side        TEXT NOT NULL,          -- 'home' / 'away' (moneyline)
    price       REAL NOT NULL,          -- decimal odds you got
    stake       REAL NOT NULL,          -- paper dollars
    note        TEXT NOT NULL DEFAULT '',
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS my_bets_game ON my_bets(game_id);

CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


def parse_time(s: str) -> datetime:
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def _columns(conn, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _migrate_v1(conn) -> None:
    """Databases made by the first (hockey-only) version had no sport column. Upgrade in place."""
    if "games" not in {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}:
        return
    if "sport" in _columns(conn, "games"):
        return
    conn.executescript("""
        ALTER TABLE games ADD COLUMN sport TEXT NOT NULL DEFAULT 'nhl';
        ALTER TABLE games ADD COLUMN neutral INTEGER NOT NULL DEFAULT 0;
        ALTER TABLE games ADD COLUMN stats_json TEXT;
        DROP INDEX IF EXISTS games_start;
        ALTER TABLE teams RENAME TO teams_v1;
        CREATE TABLE teams (sport TEXT NOT NULL, abbrev TEXT NOT NULL, name TEXT NOT NULL,
                            nickname TEXT NOT NULL, PRIMARY KEY (sport, abbrev));
        INSERT INTO teams SELECT 'nhl', abbrev, name, nickname FROM teams_v1;
        DROP TABLE teams_v1;
        ALTER TABLE odds_snapshots ADD COLUMN spread REAL;
        ALTER TABLE odds_snapshots ADD COLUMN total REAL;
        ALTER TABLE predictions ADD COLUMN sport TEXT NOT NULL DEFAULT 'nhl';
        ALTER TABLE predictions RENAME COLUMN p_poisson TO p_score;
        ALTER TABLE predictions RENAME COLUMN lam_home TO exp_home;
        ALTER TABLE predictions RENAME COLUMN lam_away TO exp_away;
        ALTER TABLE model_versions ADD COLUMN sport TEXT NOT NULL DEFAULT 'nhl';
        ALTER TABLE backtests ADD COLUMN sport TEXT NOT NULL DEFAULT 'nhl';
        ALTER TABLE research_runs ADD COLUMN sport TEXT NOT NULL DEFAULT 'nhl';
    """)


def connect() -> sqlite3.Connection:
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config.DB_PATH, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    _migrate_v1(conn)
    conn.executescript(SCHEMA)
    return conn


@contextmanager
def session():
    conn = connect()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def set_meta(conn, key: str, value) -> None:
    conn.execute(
        "INSERT INTO meta(key, value) VALUES(?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, json.dumps(value)),
    )


def get_meta(conn, key: str, default=None):
    row = conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return json.loads(row["value"]) if row else default
