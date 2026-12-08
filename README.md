# Oddity: an open-source sports betting quant platform

**Search any NBA game and get the model's price, the sportsbooks' line, both teams' form and every recent meeting on one page.** Oddity builds its own win probabilities, compares them with the market, and keeps an honest paper-trading journal. The NHL is supported with the same engine.

![Oddity's search page: a search box over a faint court, then the next games as tiles with team logos and win probabilities](docs/images/home.png)

![A matchup dossier: both teams face off with a win meter in team colours, then the pick, the models, the margin curve and the tale of the tape](docs/images/dossier.png)

Oddity is not a tipster. It's a small quantitative research lab:

- **Math models** (Elo, a points-margin model, logistic regression, and an ensemble) estimate each team's win probability, spreads and totals from six seasons of results, adjusted for **who is actually playing tonight**.
- **The market module** strips the bookmaker's margin out of live odds and compares the two, giving you edge and expected value.
- **Research agents** (Claude with web search) gather news, injuries, stats, Reddit chatter and betting coverage. Every claim keeps its source, and a contrarian agent argues against the model.
- **A prediction journal** writes every call down before tip-off, then settles it with the result and closing line value.

Everything runs on free data: ESPN's public NBA API (scores, box scores, injury report, DraftKings lines) and the NHL's public API (scores and odds from several books). No keys needed. Research agents are optional and need Claude credentials.

> Paper trading only. This is a learning and research project, not financial advice. See [CONCEPTS §13](docs/CONCEPTS.md#13-responsible-use).

## Run it

You need Python 3.10+ and Node 18+.

```bash
node start.js
```

The first run creates a virtual environment, downloads both leagues' history plus about 8,000 NBA box scores, and trains the models (around 20 minutes, mostly the box scores). Then open **http://localhost:8000** and search for a game, like `lakers vs celtics`.

While the server runs, it snapshots odds every 15 minutes, journals predictions and settles finished games. That's how closing-line-value history builds up.

### Turn on the research agents

```bash
ant auth login            # or: export ANTHROPIC_API_KEY=...
```

Without credentials, research still produces a report from Oddity's own data, and the dashboard says why web research is off.

### Command line

Every command takes `--sport nba` (the default) or `--sport nhl`.

```bash
.venv/bin/python -m oddity slate          # upcoming games: model vs market, EV, picks, lineup news
.venv/bin/python -m oddity research "Lakers vs Celtics"
.venv/bin/python -m oddity train          # walk-forward backtest + new model version
.venv/bin/python -m oddity tune-elo       # tune Elo on early seasons only
.venv/bin/python -m oddity refresh        # new results and box scores, odds snapshot, journal, settle
.venv/bin/python -m oddity journal        # paper-trading performance
.venv/bin/python -m pytest                # tests (formulas + leakage guarantees)
```

## Backtest (out of sample)

NBA, 6,298 games from January 2022:

| Model | Log loss | Brier | Correct |
|---|---|---|---|
| Baseline (always the league home-win rate) | 0.6878 | 0.2473 | 55.4% |
| Elo | 0.6049 | 0.2088 | 67.5% |
| Points margin | 0.6146 | 0.2132 | 66.3% |
| Logistic regression | 0.6028 | 0.2080 | 67.3% |
| Ensemble | 0.6029 | 0.2080 | 67.2% |

Adding lineup availability (who plays tonight, from box scores and the injury report) was the biggest single gain, taking log loss from 0.616 to 0.603 on the same games. The full experiment log is in [CONCEPTS §9](docs/CONCEPTS.md#9-backtesting-and-the-traps-that-fool-everyone).

NHL ensemble: 0.6698 log loss, 58.5% correct over 6,130 games. Hockey is much closer to a coin flip.

The honest test is whether Oddity beats the market's own probabilities. The Journal tab tracks that as live odds accumulate.

## Learn how it works

- **[docs/CONCEPTS.md](docs/CONCEPTS.md)**: odds, vig, EV, Kelly, CLV, the models, lineup availability, calibration, backtesting traps. No code.
- **[docs/HOW_THE_CODE_WORKS.md](docs/HOW_THE_CODE_WORKS.md)**: a guided tour of the codebase, file by file, with a full request traced end to end.

## Project layout

```
start.js              one-command launcher
oddity/               the engine (Python)
  sports.py           per-sport settings (NBA, NHL), including the tuned values
  config.py           betting rules, paths, research model
  sources/            free data clients: espn_nba.py, nhl.py
  ingest.py           writes games, box scores and odds into the database
  features.py         point-in-time feature builder (the leakage guard) + lineup availability
  models.py           Elo, points margin, Poisson, logistic regression, ensemble
  market.py           odds math: vig, EV, Kelly, CLV
  lab.py              walk-forward backtest, experiments, training
  predict.py          the live pipeline
  journal.py          settlement + performance
  research/           agents, providers, orchestrator
  api.py              web API
  explore.py          search, team profiles, the matchup dossier, team logos
web/                  dashboard (plain HTML/CSS/JS, no build step)
tests/                formula checks, leakage tests, source parsing, research with a fake provider
docs/                 the two guides
```

## License

MIT. Free to use, change and share.
