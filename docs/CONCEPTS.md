# The Concepts Behind the Platform

A plain-language guide to the ideas this project is built on. Read it top to bottom once. After that, use it as a reference when you need to explain a piece to someone else.

Each section ends with a **"Say it in one line"** summary: the short version you can use in a conversation.

---

## 0. The big idea

Most "AI betting" tools are a chatbot that reads the news and says *"I like the Oilers tonight."* That is an opinion and you can't test it.

This project works differently. It treats sports betting like a **financial market**:

1. A sportsbook's odds are a **price**, and every price hides a **probability**.
2. We build our own estimate of that probability, using data and models instead of vibes.
3. If our probability is meaningfully higher than the one hidden in the price, the bet has **positive expected value** (it is "+EV").
4. We **record every prediction** and check it against what actually happened, so we learn whether our estimates are any good.

Everything else (the agents, the database, the models) exists to do one of those four things well.

> **Say it in one line:** "It's a research terminal that turns odds into probabilities, makes its own probabilities, and keeps score on itself."

---

## 1. Odds are probabilities in disguise

### Odds formats

| Format | Example | Meaning |
|---|---|---|
| **Decimal** (Europe, Canada) | `2.50` | A $1 bet returns $2.50 total ($1.50 profit + your $1 back) |
| **American** (US) | `+150` / `-150` | `+150`: a $100 bet wins $150. `-150`: you must bet $150 to win $100 |
| **Fractional** (UK) | `3/2` | Win $3 for every $2 bet |

Converting American to decimal:
- Positive: `decimal = 1 + american/100` → `+150` → `2.50`
- Negative: `decimal = 1 + 100/|american|` → `-150` → `1.667`

### Implied probability

The **implied probability** is the probability that makes a bet break even at that price:

```
implied probability = 1 / decimal odds
```

- `2.00` → 50%
- `-150` → 1 / 1.667 = **60%**
- `+130` → 1 / 2.30 = **43.5%**

> **Say it in one line:** "Odds of 2.00 are the book saying 'we think this is about 50/50'."

---

## 2. The vig: why the probabilities add up to more than 100%

Look at a real-style market:

| Side | American | Implied |
|---|---|---|
| Team A | -150 | 60.0% |
| Team B | +130 | 43.5% |
| **Total** | | **103.5%** |

The two outcomes can't add up to 103.5%. The extra 3.5% is the **vig** (also called *juice*, *margin* or *overround*). It is the sportsbook's built-in fee. A standard `-110 / -110` line is 52.4% + 52.4% = **104.8%**, so you need to win **52.4%** of those bets just to break even.

### Removing the vig ("de-vigging")

To get the market's *true* opinion, strip the margin out. The simplest way is **proportional normalization**: divide each implied probability by the total.

```
fair A = 60.0 / 103.5 = 58.0%
fair B = 43.5 / 103.5 = 42.0%
```

Now they add to 100%. **This fair probability is what we compare our model against.**

There are fancier methods (the *power* method and *Shin's* method). They account for books putting more margin on longshots, which is called the **favourite–longshot bias**. Start with proportional normalization and upgrade later.

> **Lesson from building Oddity:** on its first live run, one sportsbook's feed had the two teams' prices swapped. The model saw a "+28.6% EV" bet. Real edges are small, so **bad data looks exactly like edge**. Oddity now ignores any book whose de-vigged price is far from the other books' consensus.

> **Say it in one line:** "The book's odds include a fee; we strip it out to see what the market really believes."

---

## 3. Expected value (EV): the only number that matters

**Expected value** is what you'd earn per dollar, on average, if you could make the same bet thousands of times.

```
EV = p × (O − 1) − (1 − p)
```
- `p` = **our** estimated probability of winning
- `O` = decimal odds offered

**Example:** odds are `2.00` (market says 50%), and our model says **57%**.

```
EV = 0.57 × (2.00 − 1) − 0.43 = 0.57 − 0.43 = +0.14
```

That's **+14 cents per dollar** on average, *if our 57% is accurate*. That condition is the whole game. A model that's confidently wrong produces large fake EV.

### Edge

**Edge** = our probability − the market's fair probability. In the example above, 57% − 50% = **7 points of edge**.

Rule of thumb: real, sustainable edges in major markets are small (1–4 points). If the model claims 15 points of edge on an NFL moneyline, **assume the model is broken** before you assume the market is.

> **Say it in one line:** "We don't bet who wins; we bet when the price is wrong in our favour."

---

## 4. Bet sizing: the Kelly criterion

Once you have a +EV bet, how much should you stake? The **Kelly criterion** gives the bet size that grows a bankroll fastest over the long run:

```
f* = (b × p − q) / b
```
- `b` = decimal odds − 1 (net profit per $1)
- `p` = win probability, `q = 1 − p`

Example: `p = 0.57`, odds `2.00` → `b = 1` → `f* = (0.57 − 0.43) / 1 = 0.14` → bet **14%** of your bankroll.

Full Kelly is far too aggressive in practice because **our `p` is only an estimate**. Overestimate it slightly and Kelly tells you to overbet, which can wipe out a bankroll. Most serious bettors use **fractional Kelly**: ¼ Kelly here would be 3.5%. This platform paper-trades first and should enforce hard caps on bet size.

> **Say it in one line:** "Kelly sizes bets by how big your edge is, and everyone sensible uses a fraction of it because their edge is uncertain."

---

## 5. Closing line value (CLV): the best early signal of skill

The **closing line** is the final price right before the game starts. By then the market has absorbed nearly all public information and sharp money, so it is the most accurate price available.

**CLV** measures whether you got a better price than the close:

- You bet Team A at `2.20`. It closes at `2.00`. You **beat the close**, so you got a price the market later decided was too generous.
- If you consistently beat the closing line, you very likely have real skill, **even before** enough wins and losses come in to prove it.
- If you consistently get *worse* prices than the close, your "edge" is probably an illusion, even if you're on a lucky streak.

CLV matters because results are very noisy (see §11), while CLV starts telling you something after a few hundred bets.

> **Say it in one line:** "If the market keeps moving toward your price after you bet, you're probably seeing something real."

---

## 6. Line movement and market behaviour

Odds move over time. Reasons include:

- **New information**: an injury, a starting goalie announcement, weather.
- **Sharp money**: respected professional bettors place large bets, and books adjust quickly.
- **Public money**: lots of small bets on popular teams. Books sometimes shade lines toward the popular side.
- **Steam**: a sudden, coordinated move across many books at once, usually sharp action.
- **Reverse line movement**: most bets are on Team A, but the line moves toward Team B. That's a hint the big money disagrees with the crowd.

We store **odds snapshots** over time (not just the current price) so we can see these moves, calculate CLV, and ask "did the market know something before we did?"

> **Say it in one line:** "Odds are a live price; how they move tells you who's betting and what they know."

---

## 7. The models: how we make our own probability

The research agents gather information; **models turn information into numbers.** We start simple on purpose. A fancy model trained on bad data is still a bad model.

### 7a. Elo ratings: team strength in one number

Invented for chess. Every team has a rating, and the gap between two ratings gives a win probability:

```
P(A beats B) = 1 / (1 + 10^((R_B − R_A) / 400))
```

A team rated 1600 vs. one rated 1500 → **64.0%** to win. (A home-advantage bonus is usually added to the home team's rating.)

After each game, ratings update:

```
new rating = old rating + K × (actual − expected)
```

With `K = 20`, if the 1600 team wins (actual = 1, expected = 0.64), it gains `20 × 0.36 = +7.2` points. An upset win would earn far more. `K` controls how fast ratings react: high K is jumpy, low K is stubborn.

**Margin of victory (basketball).** A 25-point win says more than a 2-point win, so Oddity's NBA Elo multiplies K by a margin factor (the FiveThirtyEight form):

```
multiplier = (margin + 3)^0.8 / (7.5 + 0.006 × winner's Elo lead)
```

The second part shrinks the reward when a heavy favourite blows out a weak team, because that result was expected. Turning this off made NBA Elo clearly worse (log loss 0.6225 → 0.6265).

**Why start here:** it's simple, you can explain it, it needs only game results, and it's a surprisingly strong baseline.

### 7b. Logistic regression: combining many factors

Takes many inputs (Elo difference, rest days, home/away, goalie quality, recent form…) and outputs a probability between 0 and 1. Each input gets a learned **weight**, so you can read exactly how much each factor matters. It's the standard first serious model, and the yardstick every fancier model has to beat.

### 7c. Poisson models: predicting scores, not just winners

Low-scoring sports (hockey, soccer) and count stats (shots, goals) follow a **Poisson distribution** well. If a team averages `λ` goals in this matchup:

```
P(exactly k goals) = λ^k × e^(−λ) / k!
```

**Example (hockey):** home expected goals λ = 3.3, away λ = 2.9. Build a grid of every possible score (0–0, 1–0, 0–1, …), multiply the probabilities, and sum:

| Outcome in regulation | Probability |
|---|---|
| Home wins | 48.2% |
| Tie (goes to OT) | 16.2% |
| Away wins | 35.7% |

From the same grid you can price **totals** too: P(more than 5.5 total goals) = **58.6%**. One model can price the moneyline, the spread (puck line) and the total.

> Caveat: plain Poisson assumes the two teams' scores are independent, which isn't quite true. Improvements like *Dixon–Coles* fix low-score correlations. Start plain.

### 7d. Player prop models: distributions, not point estimates

Saying "McDavid will have 3.8 shots" is useless for betting. The book's line is **over/under 3.5**, so you need **P(4 or more)**. Model the full distribution instead:

| Shots | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7+ |
|---|---|---|---|---|---|---|---|---|
| Prob. (λ = 3.8) | 2% | 9% | 16% | 21% | 19% | 15% | 9% | 9% |

- P(over 3.5) = **52.7%**
- P(over 4.5) = **33.2%**

Now you can compare each number directly to the book's over/under prices. Inputs that move `λ`: expected minutes, usage, opponent defence, home/away, rest, teammate injuries.

### 7e. Gradient boosting (XGBoost / LightGBM)

These are collections of decision trees, each new tree fixing the previous ones' mistakes. They pick up non-linear patterns (for example, "rest matters a lot, but only on back-to-backs in the second half of the season"). They're powerful but easy to **overfit**. Bring them in only after the simple models and a solid backtest exist.

### 7f. Bayesian updating

A way to **update beliefs as information arrives**. Start with a prior ("this team is about average"), see evidence ("they've won 8 of 10"), and get a posterior ("they're probably above average, but 10 games isn't much"). It's useful early in a season when data is thin, and for injury news that should shift, not replace, a team's rating.

### 7g. Monte Carlo simulation

Rather than calculating a probability with a formula, **simulate the game 10,000+ times** with random draws from each team's or player's distribution, then count outcomes. If the home team wins 5,820 of 10,000 simulations, that's 58.2%. It handles complicated situations (correlated player stats, overtime rules, same-game parlays) that formulas can't.

### 7h. Ensembles: combining models

Different models make different mistakes. An **ensemble** blends their predictions, usually as a weighted average, and often beats every individual model. The weights must be **learned on data the models didn't train on** (out-of-sample), not set by gut feel.

Oddity uses **stacking**: a small logistic regression whose inputs are each model's log-odds. For the NBA it learned roughly: logistic regression 0.54, Elo 0.32, points margin 0.21. For the NHL it trusts Poisson almost not at all, because scoring rates are already captured by the other two. A model can be decent on its own and still add nothing to a blend.

> **Say it in one line:** "Elo says who's stronger, the score model says what the score looks like, logistic regression weighs the factors, and the ensemble blends them, all checked against data they never saw."

### 7i. The points-margin model: basketball's version of Poisson

Basketball scores are big (110-ish), so instead of counting goals we model the **final margin** directly. Across thousands of NBA games the margin is close to a **normal (bell-curve) distribution** around the expected margin, with a standard deviation of about **12.5 points**.

```
expected margin = expected home points − expected away points
P(home wins)    = Φ(expected margin / 12.5)          Φ = the bell curve's cumulative probability
P(home covers −4.5) = Φ((expected margin − 4.5) / 12.5)
```

**Example:** expected margin +5. P(home wins) = Φ(5 / 12.5) = Φ(0.4) = **65.5%**. P(home −4.5) = Φ(0.04) = **51.6%**, barely above a coin flip, which is exactly why a fair spread is "home −5".

Totals work the same way with a wider curve (sd ≈ 18 points around the expected total).

**One margin for everything.** The app converts the *ensemble's* final win probability back into a margin (`margin = 12.5 × Φ⁻¹(p)`) and prices every spread from that, so the spread table can never disagree with the headline win probability.

> **Say it in one line:** "In basketball we predict the margin as a bell curve; the moneyline, every spread and the total all come off the same curve."

### 7j. Who's actually playing: lineup availability

The biggest single thing a team-level model misses in the NBA is **who suits up**. One star sitting out can be worth 5+ points. Oddity measures it in three steps:

1. **Player value.** Each player gets a slowly updated average of his **Game Score** (John Hollinger's one-number box-score summary: points, shooting efficiency, rebounds, assists, steals, blocks, minus turnovers and fouls). It is measured *above a replacement player* (Game Score ≈ 6, an end-of-bench guy), and shrunk toward replacement for players with few games.
2. **Usual availability.** For each player, the share of his team's games he plays in, again slowly updated.
3. **Tonight's change.** `Σ (plays tonight − usual availability) × value` over the roster. A regular star sitting out gives a big negative number. A long-injured star coming back gives a positive one, because the team's recent results were earned without him.

"Plays tonight" comes from the actual box score in the backtest (lineups are public at tip-off) and from the **injury report** live: Out 0%, Doubtful 25%, Questionable 50%, Day-to-day 60%, Probable 90%.

The number feeds all three models: logistic regression learns its weight, Elo shifts the rating gap by 3.5 Elo points per Game Score point, and the points model shifts each team's expected score by 0.12 points per Game Score point.

This was the largest accuracy gain of any change: **log loss 0.616 → 0.603** on the same 5,618 games.

> **Say it in one line:** "Ratings describe the team that has been playing; availability adjusts for the team that will actually be on the floor tonight."

### 7k. Shooting luck

Three-point shooting is streaky and mostly luck over a single game. A team that shot 50% from three probably won't again. Before a result updates the scoring ratings, Oddity swaps 75% of each team's three-point luck for league-average shooting:

```
luck = 3 × (threes made − league 3P% × threes attempted)
adjusted points = points − 0.75 × luck
```

Removing all of the luck was slightly too much: some three-point shooting skill is real. 75% tested best.

> **Say it in one line:** "We don't reward a team for a hot shooting night it can't repeat."

---

## 8. Calibration: are our probabilities honest?

A model is **calibrated** if, across all the times it says "60%", the event happens about 60% of the time. **For betting, calibration matters more than picking winners.** EV is computed from our probability, so if "60%" really means 52%, every EV number is inflated.

How we check it:

- **Calibration chart (reliability diagram):** group predictions into buckets (50–55%, 55–60%, …) and plot predicted vs. actual win rate. A perfect model sits on the diagonal.
- **Brier score:** the average of `(predicted − actual)²`. Lower is better. Example: predictions of 70% (won), 60% (lost), 55% (won) → `((0.3)² + (0.6)² + (0.45)²) / 3 = 0.218`. Always guessing 50% scores 0.25, so anything worse than that is worse than a coin flip.
- **Log loss:** like Brier, but punishes *confident* wrong predictions much harder. Same example → 0.624 (coin-flip baseline: 0.693).

If a model is good at ranking but miscalibrated, a **calibration layer** (*Platt scaling* or *isotonic regression*) can fix it after training.

> **Say it in one line:** "When our model says 60%, it had better happen 60% of the time, or every EV number is a lie."

---

## 9. Backtesting and the traps that fool everyone

A **backtest** replays history: "if this model had been running last season, how would it have done?" It's essential, and it's also very easy to fool yourself.

### Data leakage (look-ahead bias): trap #1

Using information in a backtest that **wasn't available at the time**. Examples:
- Using a player's full-season stats to predict a game in October.
- Using the closing line when you'd actually have bet at the opening line.
- Using an injury report that was published after the bet would have been placed.

**The fix is point-in-time data:** every observation in our database carries an `as_of` timestamp, and the feature builder only uses rows with `as_of` before the prediction time. That's why the design says *"preserve what was known at the time of each prediction."*

### Overfitting

Tweaking a model until it looks amazing on past data, so it has memorized noise rather than learning signal. Defences:
- **Train / validation / test split by time.** Train on 2019–2022, tune on 2023, and touch 2024 only once at the very end.
- **Walk-forward testing:** train on everything before week N, predict week N, roll forward, repeat. This copies real life.
- Be suspicious of results that are too good.

### Survivorship and selection bias

Testing only on games you happen to have good data for, or only reporting the strategy variation that worked out of twenty you tried.

### How Oddity's NBA settings were chosen

Every change was tested as a full walk-forward backtest, scored on the **same 5,618 games** (October 2022 onward), so the numbers are directly comparable. Lower log loss is better.

| Change | Ensemble log loss | Winners picked |
|---|---|---|
| Starting point (team results only) | 0.6179 | 65.9% |
| Home edge 50 Elo, 40% summer regression, 3-point luck 75%, faster form | 0.6158 | 65.8% |
| + lineup availability (logistic only) | 0.6082 | 66.9% |
| + availability in Elo and the points model, slower player averages | 0.6041 | 66.9% |
| + new players start from their first game | **0.6034** | **67.0%** |

The betting market's closing prices pick roughly 68–69% of NBA winners (a rough outside estimate; Oddity can't measure it over these seasons because free sources don't keep old odds). So Oddity is now close to the market, not better than it. That's the honest target: you only beat the market on the games where you know something it hasn't priced yet.

Because these settings were picked by looking at the test games, they are a little flattering (overfitting, above). The check: the gain held on the most recent seasons alone (2024–26: 0.608 → 0.592), and the biggest gain, availability, is a structural fact about basketball, not a tuned number.

> **Say it in one line:** "A backtest is only honest if the model could have known everything it used at the moment it made the call."

---

## 10. The research engine: agents, sources and provenance

### Why multiple specialized agents?

One giant prompt asked to "research this game" does everything shallowly. Specialized agents (News, Stats, Injury, Social, Market, Historical, Weather, **Contrarian**) each do one job well and run **in parallel**.

### The Contrarian Agent

Its only job is to find evidence **against** the current prediction. This fights **confirmation bias**, the natural tendency (in humans and AIs) to collect reasons to believe what you already believe. A good report has a bull case **and** a bear case.

### Provenance: every fact has a paper trail

Not all sources are equally reliable. An official league injury report beats a beat reporter, who beats a Reddit comment. So every piece of information is stored as an **observation** with:

| Field | Example |
|---|---|
| `claim` | "Starting goalie X is out tonight" |
| `source` | team injury report / reporter / Reddit |
| `url` | link to the original |
| `timestamp` | when it was published |
| `confidence` | how reliable this source type is |

### The key architectural rule: LLMs research, models calculate

The language model **reads, summarizes and structures** information. It does **not** invent the final probability. Research agents produce *structured observations*. Those become numeric *features* (e.g. `home_starting_goalie_save_pct = 0.912`), and the **math models** produce the probability. This keeps predictions reproducible, testable and explainable.

### Sentiment and "information velocity"

Social data (Reddit, etc.) is classified by topic (injury, form, coaching…) and sentiment. The interesting signal isn't "fans are excited." It's **new information appearing before the market reacts**: a local reporter mentions an injury, it spreads to Reddit, then national outlets pick it up. Tracking that timeline can reveal information the odds haven't caught up with yet. But spreading ≠ verified. A rumour that spreads fast is still a rumour.

> **Say it in one line:** "Agents gather evidence with receipts; math turns evidence into probabilities; a devil's-advocate agent tries to prove us wrong."

---

## 11. Variance: why you can't trust short-term results

Sports outcomes are extremely noisy. The uncertainty in a win rate after `n` bets is roughly:

```
standard error ≈ √(0.25 / n)
```

| Bets | ± uncertainty (1 SE) |
|---|---|
| 100 | ±5.0% |
| 500 | ±2.2% |
| 1,000 | ±1.6% |
| 2,000 | ±1.1% |

Break-even on `-110` bets is 52.4%. Suppose you hit **55% over 500 bets**. That's only about **1.2 standard errors** above break-even, which a no-skill bettor would beat roughly 1 time in 8 by pure luck. **You need thousands of bets to prove an edge from wins and losses alone.** That's why we track CLV and calibration, which give earlier and cleaner signals.

> **Say it in one line:** "Five hundred bets is a coin-flip-sized sample; judge the process, not the scoreboard."

---

## 12. The prediction journal: how the system learns

Every prediction is saved **before** the game, with:
- the model version that made it,
- the probability it gave,
- the market price (and fair probability) at that moment,
- the features it used.

After the game we add the result and the closing line. Over time this lets us answer:
- Which model is best? Run a **"Model Tournament"** or **"Prediction Arena"**: several models predict the same games and get compared.
- Are we calibrated? Do we beat the close?
- Where do we do well or badly (by league, market type, favourites vs. underdogs)?
- Is a model **drifting**, i.e. getting worse as the sport changes?

This journal becomes the project's most valuable asset: an honest record of what was known, what was predicted, and what happened.

**Your bets are a second journal, and the rules differ on purpose.** You can log your own paper bets, fix them and delete them, because they're practice, not evidence. Oddity's own predictions can never be edited. Two rules keep your record honest anyway:
- results and closing line value are worked out from the real game and the real closing price, so you can't edit your way to a better record;
- a bet logged after tip-off is marked and left out of your totals, because by then you know part of the answer.

Compare your closing line value with Oddity's. Whoever consistently gets better prices than the close is the one with a real edge.

> **Say it in one line:** "We write down every call before the game so we can't lie to ourselves afterwards."

---

## 13. Responsible use

This is an open-source **research and learning** project.

- Default to **paper trading** (tracking hypothetical bets) rather than real money.
- A profitable backtest does **not** guarantee future profit. Markets adapt, and edges disappear.
- If real wagering is ever added: hard exposure limits, fractional Kelly at most, and never bet money you can't afford to lose.
- Sportsbooks limit accounts that win consistently. Even a genuine edge may not be bettable at scale.
- Respect the terms of service and rate limits of every data source (Reddit, ESPN, odds APIs).

---

## Glossary

| Term | Meaning |
|---|---|
| **Moneyline** | Bet on who wins outright |
| **Spread / puck line / run line** | Bet on the margin of victory |
| **Total (over/under)** | Bet on combined score above or below a number |
| **Prop** | Bet on a specific event or player stat |
| **Implied probability** | Probability that makes a price break even (`1 / decimal odds`) |
| **Vig / juice / overround** | Sportsbook margin baked into odds |
| **Fair probability** | Implied probability with the vig removed |
| **EV (expected value)** | Average profit per $1 if the bet were repeated forever |
| **Edge** | Our probability minus the market's fair probability |
| **CLV** | Closing line value: whether you beat the final pre-game price |
| **Sharp / square** | Professional / recreational bettor |
| **Steam** | Sudden, market-wide line move from sharp action |
| **Kelly criterion** | Formula for bet size given edge and odds |
| **Elo** | Rating system that turns rating gaps into win probabilities |
| **Poisson** | Probability distribution for counts (goals, shots) |
| **Calibration** | Whether predicted probabilities match real frequencies |
| **Brier score / log loss** | Scores for probabilistic accuracy (lower = better) |
| **Backtest** | Replaying a strategy on historical data |
| **Data leakage** | Accidentally using future information in a backtest |
| **Overfitting** | Memorizing noise in past data instead of learning signal |
| **Walk-forward** | Backtest that retrains and predicts one period at a time |
| **Ensemble** | Combining several models' predictions |
| **Monte Carlo** | Estimating probabilities by simulating many times |
| **Provenance** | Where a piece of information came from and when |
| **Paper trading** | Tracking hypothetical bets without real money |
