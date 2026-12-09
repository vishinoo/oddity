# Oddity

**A free, open-source sports betting quant platform.** Type in any NBA game and get basically everything in one place: what the models think, what the sportsbooks think, how both teams have been playing, and every time they've met lately. Then log your own paper bets and see if you can beat the market (spoiler: it's hard).

No real money anywhere. It's paper trading only, a place to learn how betting markets actually work. The NHL works too, same engine.

**[Try the demo](https://vishinoo.github.io/oddity/).** It's a frozen snapshot, so odds don't update, but you can search, open games and log paper bets (they save in your browser).

![Search any game: a search box over a faint court, then tonight's games as tiles with team logos and win chances](docs/images/home.png)

## What's in it

### Search any game

Start typing a team, a city or two teams (`lakers vs celtics`) and it finds the matchup, upcoming games and recent results.

![Search suggestions with team logos: the matchup, upcoming games and recent results](docs/images/search.png)

### The matchup page

One page per game, with everything Oddity knows about it:

- **The face-off:** logos, records, power ranking and recent form, plus a win-chance bar in team colours with the market's price marked on it.
- **The call:** Oddity's pick (or pass), with the reasons in plain English, the paper ticket, and a heads-up when the gap looks too good to be true.
- **The models:** how each model sees the game, the likely final margins, spreads and totals, and line movement over the day.
- **The context:** a side-by-side team comparison, both teams' last 10 games, the last 10 meetings between them, and who's in or out tonight.

![A matchup: both teams face off with a win bar in team colours, then the pick, the models and the tale of the tape](docs/images/dossier.png)

### Log your own paper bets

Like a side? Hit **Log a paper bet**. Odds come in pre-filled from the best book. Type decimal (`2.71`) or American (`+171`, `-110`), and it tells you what it pays and your expected value at that price.

![The log-a-bet dialog: pick a side, odds and stake, and it shows the payout and expected value](docs/images/log-bet.png)

### The journal

Two logs, side by side:

- **Your bets:** add, edit and delete whenever you like. They settle on their own when the game ends and get scored on closing line value, which tells you whether you got a better price than the market's final one. (Bets logged after tip-off are marked and left out of your totals. No peeking.)
- **Oddity's predictions:** written down before every tip-off and locked. Nobody can edit them, not even you, which is the whole point. A record you can rewrite proves nothing.

![The journal: your editable bets on top, Oddity's locked predictions below](docs/images/journal.png)

### Also

- **The board:** every game in the next two days, Oddity vs the market, with the best value up top.
- **Team pages:** record, home and road, scoring, power rating, next games and recent results.
- **Model lab:** honest out-of-sample scores, a calibration chart, what the models learned, and power ratings.
- **Research agents (optional):** Claude reads injury reports, news and betting coverage, then a second agent argues against the pick.
- It works fine on your phone.

<p>
  <img src="docs/images/board.png" alt="The board: best value pick, then every game with a price strip" width="49%">
  <img src="docs/images/team.png" alt="A team page: record, scoring, Elo, next games and last 10" width="49%">
</p>

<img src="docs/images/mobile.png" alt="The matchup page on a phone" width="280">

## Run it

You need Python 3.10+ and Node 18+.

```bash
node start.js
```

The first run sets everything up: it grabs a few seasons of games and about 8,000 NBA box scores, then trains the models. That takes around 20 minutes, mostly the box scores. After that, open **http://localhost:8000** and search for something.

Leave it running and it checks the odds every 15 minutes, journals predictions and settles finished games on its own.

All the data is free: ESPN's public NBA API (scores, box scores, injury report, DraftKings lines) and the NHL's public API. No API keys needed.

**Want the research agents?** Sign in once:

```bash
ant auth login            # or: export ANTHROPIC_API_KEY=...
```

Without that, research still writes a report from Oddity's own data.

### Command line, if you're into that

Every command takes `--sport nba` (the default) or `--sport nhl`.

```bash
.venv/bin/python -m oddity slate          # upcoming games: model vs market, EV, picks, lineup news
.venv/bin/python -m oddity research "Lakers vs Celtics"
.venv/bin/python -m oddity train          # walk-forward backtest + new model version
.venv/bin/python -m oddity refresh        # new results, odds snapshot, journal, settle
.venv/bin/python -m oddity journal        # how the paper trading is going
.venv/bin/python -m oddity export-site    # static snapshot for GitHub Pages (scripts/publish-site.sh pushes it)
scripts/install-daily.sh                  # refresh + republish the demo every morning at 8 (macOS launchd)
.venv/bin/python -m pytest                # tests
```

## How good is it?

Tested walk-forward: every game is predicted using only the games that finished before it, the same way it works live. Over 6,298 NBA games since January 2022:

| Model | Log loss | Brier | Picks the winner |
|---|---|---|---|
| Baseline (always the home-win rate) | 0.6878 | 0.2473 | 55.4% |
| Elo | 0.6049 | 0.2088 | 67.5% |
| Points margin | 0.6146 | 0.2132 | 66.3% |
| Logistic regression | 0.6028 | 0.2080 | 67.3% |
| Ensemble | 0.6029 | 0.2080 | 67.2% |

Lower log loss is better, and a coin flip scores 0.693. The biggest single gain came from knowing who's actually playing tonight, from box scores and the injury report. The whole experiment log is in [CONCEPTS §9](docs/CONCEPTS.md#9-backtesting-and-the-traps-that-fool-everyone).

Honest caveat: picking 67% of winners does **not** mean you make money. The sportsbooks are about that good too, and they take a cut. The real test is whether Oddity beats the market's own prices, and the Journal tracks exactly that as games come in. The NHL is tougher: 58.5% winners, because hockey is much closer to a coin flip.

## Want to understand it?

- **[docs/CONCEPTS.md](docs/CONCEPTS.md):** odds, the vig, expected value, Kelly sizing, closing line value, how the models work, and the backtesting traps that fool everyone. No code.
- **[docs/HOW_THE_CODE_WORKS.md](docs/HOW_THE_CODE_WORKS.md):** a guided tour of the code, file by file, with one real game traced all the way through.

## What's where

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
  journal.py          settles Oddity's predictions, measures performance
  bets.py             your own paper bets: log, edit, delete, settle
  explore.py          search, team pages, the matchup page, team logos
  research/           agents, providers, orchestrator
  api.py              web API
web/                  the dashboard (plain HTML/CSS/JS, no build step)
tests/                formula checks, leakage tests, source parsing, bets, research with a fake provider
docs/                 the two guides + screenshots
```

## Fine print

Paper trading only. Nothing here is financial advice, and Oddity never places a real bet. If betting stops being fun, [CONCEPTS §13](docs/CONCEPTS.md#13-responsible-use) has some honest words on that.

MIT licensed. Use it, change it, share it.
