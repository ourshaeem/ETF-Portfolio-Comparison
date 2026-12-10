# Historical validation of the Investor simulator

This research workflow asks whether the existing base GBM produces useful loss
probabilities and central 90% wealth intervals. It does not modify production
calibration or saved recommendations. The website presents a saved subset of the
research results.

## Website presentation

Open **Model validation** (`/#validation`) or follow **How reliable are these
estimates?** in the Investor simulator. The page presents untouched all-equity
scenarios for the tested mixes and horizons, with explanations, charts and table
views. It identifies the study as a saved snapshot and distinguishes historical
coverage uncertainty from a future-return range. Long-horizon intervals remain
withheld when independent historical evidence is too limited.

`frontend/public/data/simulator-validation.json` is the compact published study.
It contains summary statistics and calibration bins, not individual price paths.
Controls filter it locally, so changing settings does not rerun research or issue
new requests. To explicitly update that bundled snapshot with a new full study:

```bash
python -m etf_pipeline.validation --publish-web
```

Review changed findings before rebuilding/deploying the website. Ordinary research
runs do not overwrite the published snapshot. Empty, unavailable or invalid study
files display a message rather than invented results.

## Run

Install `requirements-dev.txt`, start PostgreSQL, and load historical prices first.
No additional API key is needed: evaluation reads the existing SPY/QQQ database.
From this worktree's root:

```bash
python -m etf_pipeline.validation --output-dir outputs/validation
```

The default study uses 2,000 simulation paths per historical origin, expanding
training after a 1,260-session warmup, and monthly closing origins. It evaluates
3/6/12/36/60-month horizons, 0/40/50/100% QQQ (including the project’s
60% SPY / 40% QQQ portfolio), and the four existing cash-flow modes.
Months mean 21 trading sessions, matching production. This is fewer paths than
the production 10,000-path run to make repeated historical fitting practical.

Files are local research artifacts under the ignored `outputs/validation/`:

- `report.md`: generated findings and limitations.
- `coverage.png`, `calibration.png`, `historical_ranges.png`: standalone figures.
- `forecasts.json`: origin-level predictions, actual outcomes, audit dates and scores.
- `summary.json`, `reliability.json`: scenario scores, uncertainty and descriptive bins.
- `prices.json`, `metadata.json`: replayable input snapshot, SHA-256, seeds, parameters
  and numerical-library versions. No credentials or database connection strings.

The executed [evaluation notebook](../notebooks/02_simulator_validation.ipynb)
reads those outputs, checks temporal boundaries, and displays tables and figures.
Its saved outputs document one local run; rerun the command to regenerate them.

Replay the same price snapshot and configuration:

```bash
python -m etf_pipeline.validation \
  --snapshot outputs/validation/prices.json \
  --output-dir outputs/validation-replay
```

Pass the original flags recorded in metadata when replaying a non-default run.
Dates and input values are hashed independently of the database. Missing sessions,
duplicate dates and nonpositive/nonfinite prices fail evaluation rather than being
filled or silently removed. No production database writes occur.

## Evaluation design

At each eligible historical month-end, calibration receives only returns through
that close. Future prices are accessed afterward only to score matured horizons.
Immature horizons are excluded, not extrapolated. The same production functions
generate correlated GBM asset returns, daily-rebalanced portfolio returns and cash
flows. The same shocks are shared across mixes and cash-flow modes at each origin.
Seeds depend on forecast date, making results reproducible and stable to later data.

Total wealth is remaining balance plus cash actually withdrawn. Loss compares
wealth with initial money plus contributions. Safety-floor and depletion labels
use the existing daily minimum and month-end conventions. This avoids incorrectly
counting a withdrawal as an investment loss.

The probability reference is a smoothed historical loss-frequency baseline. At an
origin it can use only outcomes from earlier evaluation origins whose holding
periods have already ended. Laplace smoothing starts the reference at 50% when
no such outcomes exist. It is a modest baseline, not an optimized strategy.

Scores, separately for each horizon/allocation/cash-flow setting:

- Central 90% wealth-interval coverage and separate lower/upper tail misses.
- Mean predicted loss versus actual loss frequency, with reliability bins.
- Brier score for loss probabilities; lower is better. Brier skill compares with
  the past-only reference. It measures probability accuracy, not calibration alone.
- The 90% interval score in dollars, penalizing wide ranges as well as misses.
- Safety-floor and depletion Brier scores; rare events provide limited evidence.

## Overlap and uncertainty

Monthly 12-month or 60-month outcomes share many of the same market returns. They
cannot be treated as independent trials; nor can the many allocations and cash-flow
modes be counted as independent markets.

For each scenario, approximate 95% intervals jointly resample contiguous circular
blocks of monthly origins. The block length is the maximum number of overlapping
outcomes for that horizon. Results include raw forecast counts and a greedy count
of non-overlapping periods; the latter is descriptive, not an exact effective N.

Confidence intervals are withheld with fewer than five non-overlapping periods
or five blocks. This pragmatic safeguard does not establish exact coverage for
other intervals. In this dataset, 5-year horizons have only four non-overlapping
periods, despite more than 200 monthly forecasts. Calibration-bin plots deliberately
show counts without naive binomial error bars.

## Findings from the local run

Snapshot: 6,981 common SPY/QQQ sessions, 1999-03-10 through 2026-12-08. There were
270 distinct mature monthly origins and 19,968 scenario observations; these counts
must not be interpreted as 19,968 independent historical experiments.

For the untouched 50/50 portfolio at a 12-month horizon:

- Mean predicted probability of loss: **43.0%**.
- Observed share of periods that lost money: **12.6%**.
- Empirical coverage of the nominal 90% wealth interval: **96.2%**.
- Loss Brier score: **0.209**, versus **0.142** for the past-only baseline.

For the 60% SPY / 40% QQQ portfolio at 12 months, predicted loss probability
averaged **42.7%**, observed losses were **13.4%**, and the
90% interval covered **95.8%** of outcomes.

The model overpredicted losses in this historical sample. Higher-than-nominal
interval coverage alone does not show whether width, location bias, or changing
regimes caused the mismatch. These results do not establish that future losses
are less likely than the model says, and no production tuning follows automatically.

A 10,000-path sensitivity run on a matched annual-origin subset of 3/6/12-month
untouched scenarios compared 272 forecasts. Mean absolute loss-probability change
was **0.78 percentage points**, with a maximum of **2.79 points**. The median absolute
5th-percentile wealth change was **$240**, maximum **$1,166**. This checks Monte Carlo
noise on the matched subset, not all scenarios or a better model. Do not compare
aggregate baseline scores across the monthly and annual-origin studies, since their
eligible historical baseline samples differ.

```bash
python -m etf_pipeline.validation \
  --snapshot outputs/validation/prices.json --paths 10000 \
  --origin-every-months 12 --horizons 3,6,12 --withdrawals 0 \
  --output-dir outputs/validation-sensitivity
```

## Limits and next experiments

This is pseudo out-of-sample parameter fitting using today's revised adjusted
prices, not point-in-time price vintages. The model family, asset selection and
defaults were chosen with knowledge of this history. Parameter uncertainty and
model-selection hindsight are not eliminated. The five-year warmup excludes the
beginning of the dot-com crash as a forecast-origin test.

This study evaluates fixed all-equity allocations and cash flows, not the optimizer,
T-bill sleeve, AI analyst or ML-volatility sensitivity scenario. Block-bootstrap
uncertainty assumes enough dependence is captured by the chosen blocks; changing
regimes remain a limitation. Future work can compare historical block-return
simulation with GBM using a predeclared design and an untouched holdout.

Methods: [scikit-learn probability calibration](https://scikit-learn.org/stable/modules/calibration.html)
and [Gneiting & Raftery (2007), proper scoring rules](https://sites.stat.washington.edu/raftery/Research/PDF/Gneiting2007jasa.pdf).
