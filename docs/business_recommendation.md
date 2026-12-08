# Business recommendation: investing $50,000 in SPY and QQQ

*All figures are from the pipeline run on 7 December 2026 (prices 10 March 1999 to 7 December 2026;
risk-free rate 4.34%, the 3-month Treasury yield). The dashboards update every weekday, so
figures there will drift from the ones quoted here.*

## The questions

A price chart already shows that QQQ has grown faster than SPY. It cannot tell an investor what
happens to *their* $50,000, given *when* they need it and *how* they use it. This analysis answers
four questions a retail investor actually faces, then the original allocation question.

1. **Short-term parking:** "I need the $50,000 for a house deposit in 3 or 6 months. If I leave it
   untouched, what is the chance I lose money in QQQ vs SPY, and is the risk worth it over T-bills?"
2. **Withdrawals:** "If I take out $500 or $1,000 a month to live on, how much faster does QQQ's
   volatility drain the account than SPY's?"
3. **Stuck underwater:** "If I invest right before a fall, how long until I am back to $50,000?"
4. **Contributions:** "What if I add $500 a month instead?"
5. **The 5-year plan:** what split of SPY, QQQ and T-bills maximises the 5-year Sharpe ratio while
   keeping a 1-in-20 bad year within the investor's tolerance (Conservative 10%, Moderate 20%,
   Aggressive 30% of capital)?

## The answers

| Question | Answer |
|---|---|
| Parking for 3–6 months | **Use T-bills.** Over 3 months either fund loses money about 4 times in 10 (QQQ 43%, SPY 42%). The typical extra gain over T-bills is $671, against a 1-in-20 loss of $8,973. |
| Taking $500 a month | **QQQ drains faster when markets go wrong.** In a 1-in-20 bad market the balance is under $25,000 by month 18 in QQQ, month 26 in SPY. A Moderate investor should hold 55% in T-bills, against 26% when untouched. |
| Taking $1,000 a month | **No allocation keeps the account above $25,000 for 5 years.** T-bills fall under $25,000 in month 30 and run out in month 56; about half of all-stock paths run out within 5 years. |
| Stuck underwater | **QQQ's worst case is far longer.** Buying QQQ at the March 2000 peak meant 14.9 years below the purchase price; SPY's worst wait was 6.6 years. Smaller (10%+) falls recovered faster in QQQ: 3 months against 7 for SPY. |
| Adding $500 a month | **Stocks reward regular saving.** All-QQQ ends with a median of $120,969 on $80,000 paid in, against $95,559 in T-bills, with a 20% chance of ending below what was paid in (SPY 18%). |
| 5-year plan | **Tilt the stock portion toward QQQ (65–90%) and size it to the risk tolerance with T-bills.** For a Moderate investor: $33,300 QQQ, $3,700 SPY, $13,000 T-bills. |

The thread through every answer: **the stocks-vs-T-bills split, set by the goal date and the cash
flow, matters far more than the choice between SPY and QQQ.**

## 1. Short-term parking: 3 and 6 months, untouched

| Hold | Chance of a loss, all-SPY | Chance of a loss, all-QQQ | T-bills pay | Typical gain over T-bills (all-QQQ) | 1-in-20 loss (all-QQQ) |
|---|---|---|---|---|---|
| 3 months | 42% | 43% | $545 | $671 | $8,973 |
| 6 months | 38% | 40% | $1,097 | $1,306 | $11,523 |

Over 3 months the investor risks a 1-in-20 loss about 13 times the size of the typical extra gain.
History points the same way, less starkly: of all 3-month windows since 1999, QQQ lost money in 31%,
SPY in 31% and both in 26%; QQQ beat SPY in 60%. Over 6 months the figures are 27%, 27%, 21% and
64%. The model is more cautious than history here. Real 3-month returns are lopsided (many small
gains, a few large losses), while the model's bell curve spreads outcomes evenly around the average.

The goal-based allocator therefore puts short goals mostly in T-bills. It holds the largest stock
share that keeps the chance of a loss by the goal date, and the 1-in-20 loss, within the profile's
limits:

| Goal date (untouched) | Conservative | Moderate | Aggressive |
|---|---|---|---|
| 3 months | 7% stock | 12% stock | 22% stock |
| 6 months | 11% | 18% | 35% |
| 1 year | 17% | 29% | 60% |
| 3 years | 37% | 69% | 100% |
| 5 years | 42% | 74% | 100% |

The stock share is always the max-Sharpe mix (90% QQQ, 10% SPY); the rest is T-bills. A Moderate
investor with a 6-month goal holds $8,100 QQQ, $900 SPY and $41,000 T-bills: a 19% chance of
ending below $50,000, against 40% all-in QQQ.

## 2. Withdrawals: $500 or $1,000 a month

Taking money out after a fall forces the sale of shares at low prices, which locks in the loss
(sequence-of-returns risk). The more volatile fund suffers more from it:

| Each month, take | 1-in-20 bad market: under $25,000 by | 1-in-20 bad market: runs out by | Chance of running out within 5 years |
|---|---|---|---|
| $500, all-SPY | month 26 | after 5 years | 0.3% |
| $500, all-QQQ | month 18 | after 5 years | 1.9% |
| $1,000, all-SPY | month 15 | month 41 | 49% |
| $1,000, all-QQQ | month 12 | month 37 | 45% |
| $1,000, T-bills | month 30 (certain) | month 56 (certain) | 100% |

QQQ fails sooner in a bad market. Its higher average growth means slightly fewer paths run out
overall (45% against 49% at $1,000), but an investor living off the account cares most about the
bad market. At $1,000 a month the withdrawals (24% of the starting balance a year) are more than any
of these investments can sustain: the account is being spent down, and the allocation only changes
how it runs down.

At $500 a month the allocator's safety-floor check takes over. A Moderate investor holds $20,250 QQQ,
$2,250 SPY and $27,500 T-bills (45% stock, against 74% untouched), which keeps the chance of dipping
under $25,000 within 5 years at 20%.

## 3. Stuck underwater: time to break even

| | QQQ | SPY |
|---|---|---|
| Longest wait to get back to the purchase price | 14.9 years (bought 27 Mar 2000, back on 20 Feb 2015) | 6.6 years (24 Mar 2000 → 26 Oct 2006) |
| Deepest fall | 83% (2000–2002) | 55% (2007–2009, 4.9 years to recover) |
| Falls of 10% or more since 1999 | 22 | 10 |
| Typical recovery from a 10%+ fall | 3 months | 6.7 months |
| Below its last high today | 15% | 7% |

QQQ falls more often and further, but its typical dip heals quickly. The danger is the rare crash
that takes more than a decade to recover. An investor who may need the money within a few years
cannot count on a recovery in time.

## 4. Adding $500 a month

| 5 years, $80,000 paid in | Median value | Chance of ending below $80,000 |
|---|---|---|
| T-bills | $95,559 | 0% |
| All-SPY | $111,537 | 18% |
| All-QQQ | $120,969 | 20% |

Adding money does not make a loss less likely: the chance is about 20% over 5 years, the same as
leaving $50,000 untouched. It does buy more shares after falls, and it lifts the median gain in
all-QQQ from $31,400 (untouched) to $41,000.

## 5. The 5-year plan, money left untouched

1. **Within the stock portion, tilt toward QQQ: between 65% and 90% QQQ.** On the full 1999–2026
   history, 90% QQQ / 10% SPY has the highest median 5-year Sharpe ratio (0.338, against 0.283 for
   100% SPY). 65% QQQ is the most robust choice: across six calibrations, it is never more than
   0.024 Sharpe below the best mix for that calibration (minimax regret). The plan below uses the
   90% base case; an investor who doubts QQQ's historical edge should move toward 65%.
2. **Size the stock portion to your risk tolerance, and hold the rest in T-bills.** No all-stock mix
   meets the Moderate limit: even 100% SPY has a 21.2% one-year VaR. Holding the best stock mix
   plus T-bills keeps the same Sharpe ratio and brings the bad-year loss within the limit.

| Profile (max 1-yr loss) | QQQ | SPY | T-bills | Median value in 5 yrs | Bad case (5th pct.) | Bad-year loss (VaR) |
|---|---|---|---|---|---|---|
| Conservative (10%) | $18,900 | $2,100 | $29,000 | $72,450 | $48,550 | $4,920 |
| **Moderate (20%)** | **$33,300** | **$3,700** | **$13,000** | **$78,310** | **$38,700** | **$10,000** |
| Aggressive (30%) | $45,000 | $5,000 | — | $81,310 | $31,390 | $13,900 |

3. **The stocks-vs-T-bills decision matters far more than the SPY:QQQ ratio.** At the same
   Moderate risk level, a 50/50 stock mix ends with a median of $77,670, against $78,310 for the
   90/10 mix: a difference of about $650 on $50,000 over five years. The QQQ tilt is optimal on
   history but its benefit is small. An investor uneasy about concentrating in tech can hold 50/50
   and give up very little.

### Evidence

**History favours QQQ on return, not clearly on risk-adjusted return.**
Since 1999, QQQ returned 10.3% a year against 8.3% for SPY, and beat SPY in 18 of 27 calendar
years (1999–2025). It also fell 83% in the dot-com crash, against SPY's worst fall of 55%. Over the
last 3 years QQQ returned more (19.0% vs 17.9% a year) but had a *lower* Sharpe ratio (0.70 vs 0.84).

**The Sharpe ratio barely moves above 50% QQQ, but tail risk does.**

| QQQ share | Median 5-yr Sharpe | 1-yr 95% VaR | Worst drawdown (95th pct.) | Median 5-yr value |
|---|---|---|---|---|
| 0% | 0.283 | 21.2% | 50% | $74,390 |
| 50% | 0.331 | 23.9% | 55% | $79,310 |
| 90% (max Sharpe) | 0.338 | 27.8% | 61% | $81,310 |
| 100% | 0.335 | 29.0% | 63% | $81,410 |

The answer to *"What is the 95th-percentile worst drawdown for a tech-heavy portfolio?"*
is **63% for 100% QQQ**, against 50% for 100% SPY.

**The "optimal" ratio depends on which history you believe.** Re-calibrating the simulation
moves the max-Sharpe QQQ share between 5% and 100%:

| Calibration | Max-Sharpe QQQ share |
|---|---|
| Full history 1999–2026 (base case) | 90% |
| Last 15 years | 100% |
| Last 10 years | 100% |
| Last 5 years | 5% |
| Equal-Sharpe prior (no assumed QQQ edge) | 50% |
| Current volatility regime (ML forecast) | 50% |

This is why the recommendation is a range (65–90%) and why the T-bill sizing, which does not
depend on the drift assumption, is the more important lever.

**A/B test: 60/40 vs 50/50 SPY/QQQ shows no reliable difference.**
A 1,000-iteration block bootstrap gives a Sharpe difference of −0.0015 (95% CI −0.020 to +0.019,
p = 0.88). The naive paired t-test over rolling 3-year windows reports p < 0.0001, but those windows
overlap by 35 of 36 months. Corrected for the overlap (Newey-West), the same test gives p = 0.14.
The two strategies drift apart by only 1.45% a year.

**Near-term risk is above normal for QQQ and close to normal for SPY.** The machine-learning
volatility model (a HAR baseline plus gradient boosting) forecasts next-month volatility of 33% for
QQQ and 20.5% for SPY, against long-run levels of 27% and 19%. Out of sample, it beats the
"next month = last month" baseline by 12% (QQQ) and 13% (SPY) on RMSE. Because QQQ's forecast risk
is well above its long-run level, the current-regime calibration favours a smaller QQQ share (50%).
That argues for the low end of the 65–90% range for now.

## Risks and limits

- **Model risk:** the Monte Carlo uses geometric Brownian motion, which assumes normally
  distributed returns. Real daily returns have much fatter tails: 43–46 days beyond 4σ since 1999,
  where a normal distribution predicts fewer than one. We mitigate this by calibrating on a full
  cycle that includes three crashes, reporting drawdown percentiles alongside VaR, and
  bootstrapping real returns for the A/B test. Treat the VaR figures as lower bounds. Over short
  holds the model runs the other way: it puts the chance of a 3-month loss at 42–43%, where history
  shows 31%.
- **Fixed withdrawals:** the cash-flow simulations take the same amount every month whatever the
  market does. An investor who cuts spending after a fall would run out later than shown.
- **Concentration:** QQQ holds about 100 stocks, heavily weighted to large technology companies.
  SPY already holds most of them, which is why the two correlate at 0.85–0.95.
- **Not personalised advice:** this is an educational analysis. It ignores taxes, trading
  costs beyond expense ratios (SPY 0.09%, QQQ 0.18%), and the investor's other assets.

## Next steps

1. Use the **Investor simulator** (web app) or **Tableau D2** to read off the odds for any goal date
   (3 months to 5 years), cash flow and QQQ share.
2. Use the **Allocator** (web app) or **Tableau D3** to read off the plan for a goal date, cash flow
   and risk profile.
3. Rebalance back to target weights once a year, or when either ETF drifts more than 5 points
   from target.
4. Re-run the pipeline before any change of allocation. The dashboards show whether the
   calibration, the forecast or the A/B result has moved.
