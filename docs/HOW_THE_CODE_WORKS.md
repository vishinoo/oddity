# How the Code Works

A guided tour of Oddity's codebase. For the *ideas* (odds, vig, EV, Elo, calibration, leakage), read [CONCEPTS.md](CONCEPTS.md) first. This document tells you **where each idea lives in the code and how the pieces connect.**

Links point to the exact file and line. Section numbers like "CONCEPTS §7a" refer to the concepts guide.

Oddity covers two leagues. **The NBA is the main one** and the default everywhere. The NHL uses the same engine with hockey settings.

---

## 1. The 30-second version

```
 ESPN (NBA) / NHL API, both free ──► ingest ──► SQLite database (append-only, timestamped)
        + NBA player box scores                        │
        + live injury report                           ▼
                         FeatureBuilder: one pass through history in time order,
                         each game sees ONLY what was known before tip-off
                         (team ratings, rest, and who is actually playing)
                                      │
               ┌──────────────────────┼───────────────────────┐
               ▼                      ▼                       ▼
           Elo model         Score model (NBA: margin   Logistic regression
                             bell curve, NHL: Poisson)
               └──────────────────────┼───────────────────────┘
                                      ▼
                          Ensemble (learned blend) ──► our probability
                                      │
            odds snapshots ──► drop bad books ──► de-vig ──► fair market probability
                                      │
                                      ▼
                      edge, EV, Kelly ──► paper pick ──► prediction journal
                                      │
           Research agents (Claude + web search) ──► observations with sources ──► cited memo
```

Three layers with one hard rule between them: **the AI researches, the math decides.** No probability ever comes out of a language model.

---

## 2. Running it

| What | Command |
|---|---|
| Everything, first run included | `node start.js` → http://localhost:8000 |
| First-time setup only (about 20 min: history plus NBA box scores) | `.venv/bin/python -m oddity setup` |
| Tonight's NBA games in the terminal | `.venv/bin/python -m oddity slate` |
| The same for hockey | `.venv/bin/python -m oddity slate --sport nhl` |
| Research a matchup | `.venv/bin/python -m oddity research "Lakers vs Celtics"` |
| Retrain + backtest | `.venv/bin/python -m oddity train` (add `--sport nhl` for hockey) |
| Tests | `.venv/bin/python -m pytest` |

Every command takes `--sport nba` or `--sport nhl`. Without it, commands default to the NBA, except `setup` and `refresh`, which do both leagues.

[start.js](../start.js) is only a launcher. It creates `.venv`, installs packages, runs `setup` if `data/oddity.db` doesn't exist, then runs `serve`. The engine is Python. The CLI commands live in [oddity/\_\_main\_\_.py](../oddity/__main__.py).

---

## 3. The map

| File | Job | Concepts |
|---|---|---|
| [sports.py](../oddity/sports.py) | **Every sport-specific setting**: Elo K, home edge, score model, spread/total lines, tuned values | §7, §9 |
| [config.py](../oddity/config.py) | Betting rules (EV and edge thresholds, Kelly fraction, bankroll), paths, research model | §3, §4 |
| [sources/espn_nba.py](../oddity/sources/espn_nba.py) | ESPN's NBA API: schedule, scores, shooting stats, odds, player box scores, injury report | — |
| [sources/nhl.py](../oddity/sources/nhl.py) | The NHL API: schedules, scores, multi-book odds | — |
| [ingest.py](../oddity/ingest.py) | Writes source data into the database | §6 |
| [db.py](../oddity/db.py) | The schema (13 tables, including `my_bets`), migration, connection helpers | §9, §12 |
| [features.py](../oddity/features.py) | **Point-in-time feature builder: the leakage guard**, plus player availability | §7a, §7j, §7k, §9 |
| [models.py](../oddity/models.py) | Elo, Poisson, points margin, logistic regression, ensemble | §7 |
| [market.py](../oddity/market.py) | Odds math: vig, EV, Kelly, CLV, bad-book filter | §1–5 |
| [lab.py](../oddity/lab.py) | Walk-forward backtest, experiments, training | §8, §9 |
| [predict.py](../oddity/predict.py) | The live pipeline for upcoming games | §3, §4 |
| [journal.py](../oddity/journal.py) | Settles predictions, measures performance | §5, §11, §12 |
| [bets.py](../oddity/bets.py) | Your own paper bets: log, edit, delete, settle, CLV | §5, §12 |
| [explore.py](../oddity/explore.py) | Search, team profiles, the matchup dossier, team logos and colours | — |
| [research/](../oddity/research/) | Agents, providers, orchestrator | §10 |
| [api.py](../oddity/api.py) | Web API + background refresh loop | — |
| [web/](../web/) | The dashboard (plain HTML/CSS/JS) | — |
| [tests/](../tests/) | Formula checks, leakage proofs, source parsing, fake-provider research test | — |

---

## 4. One engine, two sports: `sports.py`

A [`Sport`](../oddity/sports.py#L13) is a plain list of settings. Everything else in the code reads its numbers from here, so nothing says "if basketball" except where the sports genuinely differ (the score model and the data source).

| Setting | [NBA](../oddity/sports.py#L50) | [NHL](../oddity/sports.py#L63) | Why |
|---|---|---|---|
| `score_model` | `normal` | `poisson` | Big scores → bell curve of the margin; small counts → Poisson (CONCEPTS §7c, §7i) |
| `elo_k` / `elo_home_adv` | 20 / 50 | 14 / 20 | NBA results say more about team strength; home court is worth more |
| `elo_mov` | on | off | Margin of victory carries information in basketball (§7a) |
| `elo_regress` | 40% | 33% | How far ratings drift back to average each summer |
| `halflife_games` | 10 | 12 | How fast scoring ratings forget old games |
| `luck_adjust` | 0.75 | 0 | Share of 3-point shooting luck removed (§7k) |
| `avail_pts`, `avail_elo` | 0.12, 3.5 | 0, 0 | How much tonight's lineup moves the score model and Elo (§7j) |
| `margin_sd`, `total_sd` | 12.5, 18 | — | Width of the margin and total bell curves |

The NBA numbers were chosen by experiment. The table of what was tried, and what each change was worth, is in CONCEPTS §9.

---

## 5. Data in: `sources/` and `ingest.py`

**NBA ([espn_nba.py](../oddity/sources/espn_nba.py)).** ESPN's public site API needs no key:

- **`/scoreboard?dates=YYYYMMDD`** returns one day's games with scores, team shooting stats (used for the luck adjustment) and, for upcoming games, DraftKings' moneyline, spread and total. Date ranges come back empty, so [`fetch_season`](../oddity/sources/espn_nba.py#L117) reads the league calendar first and then fetches each game day, six at a time.
- **`/summary?event=ID`** returns the full box score. [`fetch_players`](../oddity/sources/espn_nba.py#L187) turns it into one row per player: did he play, minutes, and his [`game_score`](../oddity/sources/espn_nba.py#L159). After many requests ESPN sometimes refuses Python's HTTP client while still answering `curl`, so [`_get_summary`](../oddity/sources/espn_nba.py#L166) falls back to `curl` before giving up.
- **`/injuries`** is the live injury report. [`fetch_injuries`](../oddity/sources/espn_nba.py#L219) maps each status to a chance of playing ([`INJURY_PLAY_PROB`](../oddity/sources/espn_nba.py#L216): Out 0, Doubtful 0.25, Questionable 0.5, Day-to-day 0.6, Probable 0.9).

ESPN only shows odds for games that haven't started, so **there is no historical odds backtest for the NBA**: the backtest measures probability quality, and betting results come from the live journal.

**NHL ([nhl.py](../oddity/sources/nhl.py)).** `api-web.nhle.com`'s `/schedule/{date}` returns a week of games, and `/score/{date}` returns a day of games **plus moneyline odds from several sportsbooks**.

**Writing it down ([ingest.py](../oddity/ingest.py)).** [`ingest_season`](../oddity/ingest.py#L61) stores games; [`drop_exhibitions`](../oddity/ingest.py#L52) removes all-star and international exhibition teams (anyone with under 10 games). [`ingest_players`](../oddity/ingest.py#L125) downloads box scores for every finished NBA game that doesn't have them yet, in batches of 200, so it can be stopped and resumed. The first run fetches about 8,000 games.

[`snapshot_odds`](../oddity/ingest.py#L79) **appends** a new row per book every time it runs, and never updates in place. That history is what makes line movement and closing line value possible. [`latest_odds(before=...)`](../oddity/ingest.py#L112) answers "what was each book's price at time T?", which is how we find the **closing line**: the last snapshot before tip-off.

---

## 6. The database: `db.py`

SQLite: one file, `data/oddity.db`, nothing to install. The [schema](../oddity/db.py#L17) is commented table by table.

| Table | Holds | Append-only? |
|---|---|---|
| `teams`, `games` | Schedule, final scores, team shooting stats (`stats_json`), keyed by sport | no (scores fill in) |
| `player_games` | One row per player per NBA game: played, minutes, Game Score | no (filled once per game) |
| `odds_snapshots` | Every price ever seen (moneyline, spread, total), with `captured_at` | **yes** |
| `research_runs`, `research_sources` | Research jobs and every observation with source/URL/time | **yes** |
| `model_versions` | Trained parameters per sport, versioned | **yes** |
| `predictions` | Every prediction, with the model version, prices and features used | **yes** |
| `settlements` | Result, closing fair price, P/L and CLV per prediction | **yes** |
| `backtests` | Backtest summaries per sport | **yes** |
| `meta` | Small key/values (last refresh time) | — |

**Why append-only matters:** to judge a prediction honestly, you need to know *exactly* what the system knew when it made it. Overwriting a price or an injury status destroys that.

A database from the first, hockey-only version is upgraded in place by [`_migrate_v1`](../oddity/db.py#L174). Moving to PostgreSQL later means changing [`connect()`](../oddity/db.py#L202). The SQL is standard.

---

## 7. The leakage guard: `features.py` ⭐

This is the most important file to understand. Read it alongside CONCEPTS §9.

[`FeatureBuilder.run`](../oddity/features.py#L293) walks **every game in start-time order, once**. For each game it does three things, in this order:

1. **Release known results.** [`_release_until(start)`](../oddity/features.py#L230) applies results of earlier games that would really be known by now. A result only counts once `start + RESULT_DELAY_HOURS` (4 h) has passed, so a game that started an hour earlier the same night is *not* known yet. Results wait in a heap ordered by "known at" time.
2. **Snapshot features.** [`features_for`](../oddity/features.py#L244) reads each team's current state into this game's row, **before** this game's own result exists.
3. **Queue this game's result** for release 4 hours after its start.

What gets tracked per team ([`TeamState`](../oddity/features.py#L34)):

| Feature | How it's computed |
|---|---|
| `elo_home`, `elo_away` | Elo, updated in [`_apply_result`](../oddity/features.py#L136). NBA: K = 20 with a margin-of-victory multiplier. NHL: K = 14, **shootouts count half** because they're close to coin flips. Ratings regress toward 1500 between seasons. |
| `gf_*`, `ga_*` | Points (or goals) for/against per game, recency-weighted, **shrunk toward the league average** early in the season. NBA scores first pass through [`adjusted_scores`](../oddity/features.py#L114), which removes 75% of 3-point shooting luck. |
| `rest_*`, `b2b_*`, `dense_*` | Days since last game, back-to-back flag, third game in four nights. The schedule is public in advance, so these may use scheduled games. |
| `road_trip_away` | How many road games in a row the visitors have played |
| `form_*` | Win rate over the last 10 games |
| `avail_*` | **Tonight's lineup vs. usual**, in Game Score points (NBA only, below) |
| `league_*` | League-average home points, away points, home-win rate (slow moving average) |

**Player availability (CONCEPTS §7j).** [`_apply_players`](../oddity/features.py#L181) runs when a game's result is released. For each player it updates a slow average of his Game Score and of how often he plays, and keeps each team's roster (a traded player moves with his availability). Then [`availability`](../oddity/features.py#L206) adds up `(plays tonight − usual availability) × value above replacement` over the roster:

- in the **backtest**, "plays tonight" comes from that game's box score. Who suited up is public at tip-off, so this is not leakage;
- **live**, it comes from the injury report, and players not on the report are assumed to play as often as usual.

Any player whose absence or return is worth at least 1.5 points is kept as a **lineup note** (name, usual availability, tonight's chance, impact). These are what the dashboard shows under each game.

**The proof:** [tests/test_models_and_features.py](../tests/test_models_and_features.py) builds features for a fake season, deletes every game after a cutoff, scrambles the cutoff game's own score **and its players' performances**, rebuilds, and asserts every earlier row is **identical**. Other tests check that a game one hour earlier doesn't leak into a later game's features, and that a regular star sitting out shows up as a large negative `avail` number.

The same pass is used for the backtest (all history) and for live predictions (upcoming games sit at the end of the list with no result yet). There's no separate "live" code path that could quietly cheat.

---

## 8. The models: `models.py`

Every model answers one question: **P(home team wins, including overtime)**. That's how moneylines settle in both leagues.

| Model | Code | How it works |
|---|---|---|
| Elo | [`EloModel`](../oddity/models.py#L33) | `1 / (1 + 10^((R_away − R_home − home edge)/400))`. The ratings come from the feature pass; tonight's lineup shifts the home rating by `avail_elo` per Game Score point. |
| Expected score | [`expected_scores`](../oddity/models.py#L50) | League average × attack strength × opponent defence weakness, plus `avail_pts` per Game Score point of lineup change. Shared by both score models. |
| Points margin (NBA) | [`MarginModel.markets`](../oddity/models.py#L125) | Final margin ~ Normal(expected margin, 12.5). Prices the moneyline, every spread and the total off the same bell curve (CONCEPTS §7i). |
| Poisson (NHL) | [`PoissonModel.markets`](../oddity/models.py#L86) | A grid of every regulation score; ties are split by each side's scoring rate (OT is sudden death). Also prices the puck line and totals. |
| Logistic regression | [`fit_logistic`](../oddity/models.py#L177) | Eleven inputs ([`LOGISTIC_FEATURES`](../oddity/models.py#L157)): Elo gap, scoring gap, rest gap, back-to-backs, three-in-four-nights, road trip length, form gap, neutral site, lineup availability gap. Fitted with Newton's method and L2 regularization in ~15 lines of numpy. You can read every weight. |
| Ensemble | [`Ensemble`](../oddity/models.py#L224) | "Stacking": a second, tiny logistic regression whose inputs are the three models' **log-odds**. It learns how much to trust each model, trained only on their *out-of-sample* predictions. It also corrects calibration. |

What the trained NBA weights say (see the **Models** tab):
- **Lineups matter most after team strength.** The availability gap is the third-largest input (+0.25), after the Elo gap and form.
- **Back-to-backs:** −0.20 log-odds when the home team is on one, +0.14 when the visitors are.
- **Form has a *negative* weight** (−0.32) once Elo is known. Hot streaks partly regress: after accounting for true strength, a recent run of wins slightly *overstates* the team.
- **The ensemble trusts logistic regression most** (0.54), then Elo (0.32), then the points-margin model (0.21).

---

## 9. The model lab: `lab.py`

[`walk_forward`](../oddity/lab.py#L77) replays history the way it would have happened:

```
for every 30-day window:
    train logistic on games finished before the window      (NBA needs ≥ 800)
    train ensemble on OUT-OF-SAMPLE predictions before it
    predict every game in the window
```

Elo and the score models need no separate training. They're point-in-time by construction.

[`score`](../oddity/lab.py#L65) computes log loss, Brier score, accuracy and a [calibration table](../oddity/lab.py#L54). [`train`](../oddity/lab.py#L175) runs the backtest, fits the final models on everything, and saves a **versioned** model to `model_versions` along with the backtest summary.

**Experiments.** [`evaluate`](../oddity/lab.py#L136) runs one walk-forward backtest with any settings changed (`overrides={"elo_home_adv": 50}`, a different feature list, a different L2) and scores it on a fixed set of games, so variants are directly comparable. Each run takes a couple of seconds. This is how the NBA settings in `sports.py` were chosen; CONCEPTS §9 has the full table.

Current results, out of sample:

| Model | NBA log loss | NBA correct | NHL log loss | NHL correct |
|---|---|---|---|---|
| Baseline (home-win rate) | 0.6878 | 55.4% | 0.6915 | 53.4% |
| Elo | 0.6049 | 67.5% | 0.6720 | 58.1% |
| Score model | 0.6146 | 66.3% | 0.6800 | 57.2% |
| Logistic | 0.6028 | 67.3% | 0.6700 | 58.8% |
| Ensemble | **0.6029** | **67.2%** | **0.6698** | **58.5%** |

NBA: 6,298 games from January 2022. NHL: 6,130 games from May 2022. Hockey is much closer to a coin flip than basketball, which is why the same engine scores so differently.

---

## 10. The market: `market.py`

Pure functions, each one a formula from CONCEPTS §1–5, each checked against that guide's worked examples in [tests/test_market.py](../tests/test_market.py):

`american_to_decimal` · `implied_prob` · `overround` · `devig` · `consensus_fair_prob` · `expected_value` · `kelly` · `clv`

Plus one function the concepts guide didn't anticipate, **[`drop_outlier_books`](../oddity/market.py#L57)**. On the first live hockey run, one book listed Tampa Bay at 2.08 while four others had them near 1.75. Its two sides were swapped. Uncaught, that showed up as a **+28.6% EV** "opportunity". Now any book whose de-vigged price sits more than 8 points from the other books' median is ignored for pricing. The raw row stays in the database, and the dashboard lists which books were ignored. **Bad data looks exactly like edge.**

---

## 11. The live pipeline: `predict.py`

[`predict_upcoming`](../oddity/predict.py#L137) is the whole diagram in one function:

1. [`Engine.load`](../oddity/predict.py#L35) loads the sport's latest model version (and trains one if none exists).
2. [`_builder`](../oddity/predict.py#L108) creates a `FeatureBuilder` with every player box score and, for live use, tonight's injury report ([`_live_injuries`](../oddity/predict.py#L97)). It runs over all games and keeps upcoming ones in the next N days, along with their lineup notes.
3. [`Engine.run`](../oddity/predict.py#L43) gets the three model probabilities, then the ensemble's. For the NBA it then turns the ensemble probability back into a margin and prices every spread and total from it, so the spread table always agrees with the headline number (CONCEPTS §7i).
4. [`price_game`](../oddity/predict.py#L55) works out the market side:
   - latest price per book, with outlier books removed;
   - consensus fair probability (average of each book's de-vigged price);
   - the best available price on each side, plus the posted spread and total;
   - edge, EV and Kelly for both sides.

   **Paper pick rule:** EV ≥ 3% **and** edge ≥ 2.5 points. Stake = ¼ Kelly, capped at 2% of a $1,000 paper bankroll. Edges above 7 points get a **warning**, not a bigger bet (CONCEPTS §3: assume the model is missing something).
5. [`_journal`](../oddity/predict.py#L164) appends to `predictions`, but only if the probability, best prices or pick changed since the last entry.

[`parse_matchup`](../oddity/predict.py#L221) and [`resolve_team`](../oddity/predict.py#L205) turn "Lakers vs Celtics" or "Leafs at Oilers" into team codes; nicknames, cities and slang like "Sixers", "Cavs", "Habs" or "Bolts" all work, and an `nhl:` prefix picks the league. [`find_game`](../oddity/predict.py#L245) finds the next scheduled meeting. If there isn't one, [`predict_hypothetical`](../oddity/predict.py#L265) prices it as if played tonight.

---

## 12. Keeping score: `journal.py`

- [`settle`](../oddity/journal.py#L15): for every prediction whose game is final, record who won, find the **closing line** (last snapshot before tip-off, outliers removed, de-vigged), then compute paper P/L and **CLV** for any pick.
- [`performance`](../oddity/journal.py#L57) uses the **official** prediction per game, which is the last one made before tip-off, and can be filtered by sport. It reports:
  - paper bets, P/L, ROI;
  - average CLV and the percentage of bets that beat the close;
  - **model log loss vs. market log loss** on the same games. This is the most honest scoreboard in the project: once enough games settle, it shows whether Oddity's probabilities beat the sportsbooks' own.

**Your own bets** live in [bets.py](../oddity/bets.py) and the `my_bets` table, deliberately apart from `predictions`. Oddity's predictions are never edited, because a record you can rewrite proves nothing. Your bets can be added, edited and deleted from the dashboard:

- [`parse_price`](../oddity/bets.py) accepts decimal odds (`1.91`) or American odds (`-110`, `+150`) and stores decimal.
- [`_settle`](../oddity/bets.py) works out the result, P/L and CLV **when the bet is read**, not once at settlement time. That way, fixing a typo in the price immediately fixes the P/L too. CLV uses the same closing line as the journal (last snapshot before tip-off, outliers dropped, de-vigged).
- A bet saved after its game started is marked `late` and left out of [`ledger`](../oddity/bets.py)'s totals. You already knew part of the answer.

---

## 13. The research engine: `research/`

| File | Job |
|---|---|
| [observation.py](../oddity/research/observation.py) | The `Observation` type (claim, category, entity, stance, source type, URL, date) and the JSON parser for agent replies. **Confidence is set by rule from source type** (official 95% … social 35%), not by the AI. |
| [agents.py](../oddity/research/agents.py) | The agent briefs (News, Injury, Stats, Social, Market, Contrarian), with [sport-specific wording](../oddity/research/agents.py#L59): NBA injury agents look for stars, rest days and minutes limits; NHL ones look for starting goalies. Also the output format and the memo writer's instructions. |
| [providers.py](../oddity/research/providers.py) | `ClaudeWebProvider`: Claude (`claude-opus-5-5`) with Anthropic's server-side **web search** tool. Handles paused searches, refusals (with a server-side fallback model) and missing credentials. |
| [orchestrator.py](../oddity/research/orchestrator.py) | Runs the job |

The orchestrator's [`run`](../oddity/research/orchestrator.py#L165), step by step:

1. **Resolve** the matchup and get the math models' numbers. These are passed *to* the AI, never taken *from* it.
2. **Local agents, no AI:**
   - [`historical_agent`](../oddity/research/orchestrator.py#L85): head-to-head over the last 10 meetings, from our database;
   - [`schedule_agent`](../oddity/research/orchestrator.py#L108): back-to-backs, Elo, scoring rates, and **the lineup notes** (who's out and what it's worth).
3. **Five web agents run in parallel** (`asyncio.gather`). Each returns a ```json list of observations with URLs.
4. **The contrarian agent** goes second, on purpose. It's told the current lean and everything the others found, and its only job is evidence *against* it.
5. **The writer** (no web access) turns numbers plus numbered observations into a memo with fixed sections. These include *Lineups and injuries*, *Contradictions* and *What the model can't see*, with citations like `[#7]` that [`link_citations`](../oddity/research/orchestrator.py#L145) turns into links.
6. **Everything is saved**: the run, and every observation with its source, URL and timestamp.

**Graceful failure:** if there are no Claude credentials, steps 3–5 are skipped and [`basic_report`](../oddity/research/orchestrator.py#L154) writes a data-only memo saying why. If one agent fails, the others still count.

**Plugging in your own search agent:** write any class with `async def ask(prompt, system=None, web=True) -> (text, citations)` and pass it as `provider=` to `orchestrator.run`. [tests/test_research.py](../tests/test_research.py) does exactly that with a fake provider, so the whole pipeline is tested without the network.

---

## 14. The web layer: `api.py`, `explore.py` and `web/`

[api.py](../oddity/api.py) is a FastAPI app. When it starts, [`refresh_loop`](../oddity/api.py#L29) runs every 15 minutes for both leagues: snapshot odds, journal predictions, settle finished games, then clear the search cache so nothing stale is shown. **Leave the server running and the journal fills itself.**

| Endpoint | Returns |
|---|---|
| `GET /api/search?q=&sport=` | Free text to teams, a matchup ("lakers vs celtics"), upcoming games and recent results |
| `GET /api/matchup?game_id=` or `?sport=&a=&b=` | **The dossier**: prediction, market, both team profiles, head-to-head, odds history, research runs; for finished games the box score and what Oddity journaled before tip-off |
| `GET /api/team?sport=&abbr=` | Record, home/road split, streak, last 10, scoring, Elo and rank, next games |
| `GET /api/tonight?sport=` | The next four days of games for the home page tiles |
| `GET /api/teams?sport=` | Every team with logo and colours |
| `GET /api/slate?sport=nba` | Upcoming games with all model and market numbers and lineup notes (the Board) |
| `GET /api/game/{id}` | One game: prediction, score markets, odds history, journal entries |
| `POST /api/research`, `GET /api/research/{id}` | Start a research job; poll its status, memo and observations |
| `GET /api/backtest`, `/api/ratings` (`?sport=`), `/api/status` | Model lab data |
| `POST /api/train?sport=`, `/api/refresh` | Retrain / refresh now |
| `GET /api/journal?sport=` | Performance + the official prediction per game |
| `GET /api/bets?sport=` | Your paper bets with result, P/L, CLV and totals |
| `POST /api/bets`, `PATCH /api/bets/{id}`, `DELETE /api/bets/{id}` | Log, edit and delete one of your bets (odds in decimal or American) |

[explore.py](../oddity/explore.py) builds the search and the dossier. It never invents a number: it gathers what the models, the market and the database already hold, so the dossier always agrees with the board.

- [`brand`](../oddity/explore.py#L81) fetches ESPN's public team list once a week and caches logos and colours in the `meta` table. Our NHL codes differ from ESPN's (TBL vs TB, UTA vs UTAH), so [`match_brand`](../oddity/explore.py#L60) matches by full name (accents stripped: "Montréal"), then nickname, then abbreviation. Exhibition sides (all-star teams, countries) are skipped by only branding teams with at least 10 games.
- [`search`](../oddity/explore.py#L200) tries a matchup first (`parse_matchup` from predict.py), then team names, in the chosen league and then the other.
- [`summarize_team`](../oddity/explore.py#L110) turns finished games into a record, splits, streak and last 10. [`team_profile`](../oddity/explore.py#L159) adds the Elo rating and rank.
- [`matchup`](../oddity/explore.py#L239) prices a scheduled game **for its own date**, however far out, so back-to-backs and rest are right. When no game is scheduled it prices a hypothetical meeting as if played tonight ("A vs B": B hosts). Results are cached for two minutes because one model pass takes one to three seconds.

The dashboard ([index.html](../web/index.html), [app.js](../web/app.js), [style.css](../web/style.css)) is plain JavaScript with no build step. The URL hash is the route ([`route()`](../web/app.js#L283)): `#`, `#board`, `#game/<id>`, `#matchup/nba/BOS/LAL`, `#team/nba/BOS`, `#models`, `#journal`, `#research`, so every page can be bookmarked and the back button works.

- **Search (home):** one search box with live suggestions ([`suggest()`](../web/app.js#L388)): team logos, the matchup, upcoming games and recent results, keyboard navigable, `/` focuses it from anywhere. Below it, the next games as tiles (both teams' logos, Oddity's probabilities, a bar in team colours, the fair line, and a tag: pick, pass, large gap or no odds yet), then **Behind every search**: one card per part of the platform (model ensemble, market scan, research agents, paper journal, box scores) with live counts.
- **Matchup dossier** ([`dossier()`](../web/app.js#L593)): a face-off header with both logos, records, Elo ranks and recent form; the **win meter**, a bar split in the two teams' colours with a white tick for the market's de-vigged price; key figures (fair spread, expected score, projected total, EV). Then the verdict with its reasons and paper ticket, how each model sees it, the margin curve (NBA) or Poisson grid (NHL), Oddity vs the market with a **line-movement chart** from the odds snapshots, lineup changes, the **tale of the tape**, both teams' last 10 games, the last 10 head-to-head meetings, and research runs. For a finished game it shows what Oddity said before tip-off (called it or missed, P/L, closing line value) and the box score instead.
- **Team page:** record, home and road, scoring, Elo, next games and last 10.
- **Board:** four key figures, the **spotlight** (the best pick that is not flagged, with reasons from [`reasons()`](../web/app.js#L556) and its paper ticket), then every game with its **price strip**: a bar from away to home with an orange tick for Oddity, a white tick for the market and the gap shaded as the edge. Each row opens the dossier.
- **Journal:** two logs. **Your bets** come first, with figures (bets, record, paper profit, CLV), every bet with its note and an edit button, and **Log a bet**, which picks from the next few days of games. Below that sit **Oddity's predictions**, marked "Locked before tip-off".
- **Logging a bet** ([`openBet()`](../web/app.js#L1358)): from a matchup's **Log a paper bet** button or from the Journal. A dialog pre-fills the side Oddity likes, the best book's price and Oddity's stake. As you type, it shows the payout and your expected value using Oddity's probability. Editing reuses the same dialog, with Delete. Bets on a game also appear on its matchup page.
- **Flagged picks** no longer get a warning box. A small "Large gap" tag sits next to the pick, and one quiet line with an amber icon explains why to research it first.
- **Models, Research:** calibration, out-of-sample scores, learned weights, power ratings; research suggestions, progress and past runs.

The visual system is "an arena at night": graphite surfaces, Geist for text and figures (with tabular numbers), Geist Mono for tables, and one ember accent (`#ff7a33`) used only for Oddity's own numbers and picks. Team colours appear only where two teams meet (tiles, face-off, win meter, tale of the tape); [`visible()`](../web/app.js#L256) swaps navy or black team colours for the alternate so they read on a dark background, and [`pairColors()`](../web/app.js#L260) avoids two near-identical colours side by side. The home page draws a faint court (or a rink in NHL mode) behind the search. The signature is the **scoreboard counter**: figures tick up from zero when they scroll into view ([`animate()`](../web/app.js#L220)); with reduced motion on, they simply appear. Logos that fail to load become monograms in the team's colour. It works down to phone width, with visible focus, a skip link and an accessible combobox for search.


### The GitHub Pages demo: `site.py`

GitHub Pages only serves files, so it can't run the Python server. `python -m oddity export-site` ([site.py](../oddity/site.py)) takes a **snapshot** instead. It calls the real API in-process with FastAPI's `TestClient`, without starting the refresh loop, and saves every answer the dashboard needs as a JSON file under `site/data/`. That covers status, teams, the board, tonight's games, models, the journal, every team page, and the dossier for every game a visitor can reach from those pages. File names come from [`key()`](../oddity/site.py#L32): `/api/matchup?game_id=42` becomes `matchup_game_id_42.json`. It also writes `index_<sport>.json`, a compact list of every game with its score. Then it copies `web/` into `site/static/`, makes the paths relative so the site works under `/oddity/`, and sets `window.ODDITY_STATIC` with the snapshot time.

When that flag is set, [`api()`](../web/app.js#L52) hands each call to [`staticApi()`](../web/app.js#L74) instead of the network. GETs read the saved files using the same key. Search runs in the browser ([`staticSearch()`](../web/app.js#L98)) over the team list and the game index. Your paper bets live in `localStorage` and settle from the index scores ([`localBets()`](../web/app.js#L127)), without CLV because there are no closing odds. Refresh, retrain and research need the server, so they say so. [`staticChrome()`](../web/app.js#L167) adds a banner with the snapshot date and hides the Refresh and Retrain buttons.

[scripts/publish-site.sh](../scripts/publish-site.sh) runs the export and commits `site/` to the `gh-pages` branch, which Pages serves. `main` keeps only the code.

[scripts/install-daily.sh](../scripts/install-daily.sh) installs a macOS launchd job that runs [daily-update.sh](../scripts/daily-update.sh) every morning: `refresh`, then publish. The job has to run on the machine that holds `data/oddity.db`, which is why it isn't a GitHub Action. A push to `gh-pages` rebuilds the site on its own. The log is `data/daily-update.log`.

---

## 15. A real request, traced

**Nets at Bulls, December 7, 2026**, as the board showed it:

1. `predict_upcoming` → FeatureBuilder: CHI Elo 1429, BKN 1351. The injury report has CHI without Josh Giddey (usually plays 78% of games, worth −6.0) and Norman Powell (−4.3).
2. Models, with those absences included: **Elo 64.0%, points margin 62.4%, logistic 61.2% → ensemble 63.0%** for Chicago. That converts to an expected margin of CHI by about 4: fair line CHI −4.
3. Market: DraftKings, CHI 1.83 / BKN 2.02. Fair probability after removing the 4.3% margin: **52.5%**. The posted spread is only CHI −1.5.
4. Edge: 63.0 − 52.5 = **+10.5 points**. EV at 1.83 = 0.63 × 0.83 − 0.37 = **+15.1%**.
5. Rule check: EV ≥ 3% ✓, edge ≥ 2.5 ✓ → paper pick CHI at 1.83, stake min(¼ Kelly, 2%) × $1,000 = **$20**. But the edge is over the 7-point line, so the board flags **"Large gap, research first."**
6. That flag is the system working as designed. A gap this large on a game the market has priced all day usually means the market knows something the model doesn't (a late scratch, minutes limits, a player's role change). The next step is the **Research this game** button, not a bigger bet.
7. The journal saved the prediction with model version `nba-20261208T0050`. After the game, `settle` adds the result and closing line, and the Journal tab shows whether we beat the close.
8. How it ended: Brooklyn won **118–91**. The dossier for this game (`#game/401937105`) now shows Oddity's pre-game call, CHI 63.0%, marked **missed**, the $20 paper loss and a closing line value of −4.1%: the market moved further toward Brooklyn before tip-off. One game proves nothing, but negative CLV on a flagged pick is exactly the pattern the warning exists for.

---

## 16. Extending Oddity

| You want to… | Do this |
|---|---|
| Add a model | Write a class with `predict(features) -> P(home)` in `models.py`, add it to `Engine.run` and to `Ensemble.members`, add its column to `walk_forward`. The backtest then tells you if it earns its weight. |
| Add a feature | Track it in `TeamState` / `_apply_result`, expose it in `features_for`, add it to `LOGISTIC_FEATURES`. The leakage test covers it automatically. Then test it with `lab.evaluate`. |
| Tune a setting | `lab.evaluate("nba", overrides={"elo_home_adv": 60}, players=lab.load_players(conn, "nba"))`, compare against the default on the same games, and only keep changes that help on recent seasons too. |
| Use a different search agent | Implement `ask()` (see §13) and pass it as `provider=` |
| Add another sport | A data client in `sources/` (same shape as `espn_nba.py`), a `Sport` entry in `sports.py`, team aliases in `predict.py`, and agent briefs in `agents.py`. Sports with draws (soccer) also need 3-way de-vigging in `market.py`. |
| Use real historical odds | Import them into `odds_snapshots` with honest `captured_at` times. The backtest can then compute ROI and CLV historically. |
| Move to PostgreSQL | Change `db.connect()`. The SQL is standard. |

---

## 17. What's honest to say about it

- The NBA model now knows **who is playing**, which is its biggest single improvement. It still doesn't know minutes limits, a player's new role, coaching changes or matchups. That's why big model-vs-market gaps get a warning, and why research exists.
- Free sources only provide odds **going forward** (from when you start running Oddity), so the historical backtest measures probability quality, not betting ROI. Betting performance comes from the live journal over time.
- The NBA settings were chosen by looking at the same games they're scored on, so the backtest is slightly flattering. The gains held on the most recent seasons alone.
- ~6,000 backtest games is a decent sample for comparing models. A few weeks of live picks is not (CONCEPTS §11). Watch CLV first.
- Paper trading only. Oddity never places a bet.
