# Business recommendation: investing $50,000 in SPY and QQQ

*All figures are from the pipeline run on 2 November 2026 (prices 10 March 1999 to 2 November 2026;
risk-free rate 4.16%, the 3-month Treasury yield). The dashboards update every weekday, so
figures there will drift from the ones quoted here.*

## The question

> What allocation between SPY (S&P 500) and QQQ (Nasdaq-100) maximises the 5-year Sharpe
> ratio of a $50,000 portfolio, while keeping the 1-year 95% Value-at-Risk within a retail
> investor's tolerance?

Tolerance is defined as the largest 1-year loss the investor accepts in a 1-in-20 bad year:
**Conservative 10%, Moderate 20%, Aggressive 30%** of capital.

## The answer

1. **Within the stock portion, tilt toward QQQ: between 55% and 85% QQQ.** On the full 1999–2026
   history, 85% QQQ / 15% SPY has the highest median 5-year Sharpe ratio (0.354, against 0.302 for
   100% SPY). 55% QQQ is the most robust choice: across six calibrations, it is never more than
   0.021 Sharpe below the best mix for that calibration (minimax regret). The plan below uses the
   85% base case; an investor who doubts QQQ's historical edge should move toward 55%.
2. **Size the stock portion to your risk tolerance, and hold the rest in T-bills.** No all-stock mix
   meets the Moderate limit: even 100% SPY has a 21.0% one-year VaR. Holding the best stock mix
   plus T-bills keeps the same Sharpe ratio and brings the bad-year loss within the limit.

| Profile (max 1-yr loss) | QQQ | SPY | T-bills | Median value in 5 yrs | Bad case (5th pct.) | Bad-year loss (VaR) |
|---|---|---|---|---|---|---|
| Conservative (10%) | $18,300 | $3,200 | $28,500 | $72,440 | $48,540 | $4,910 |
| **Moderate (20%)** | **$32,300** | **$5,700** | **$12,000** | **$78,850** | **$38,840** | **$9,980** |
| Aggressive (30%) | $42,500 | $7,500 | — | $82,090 | $32,290 | $13,480 |

3. **The stocks-vs-T-bills decision matters far more than the SPY:QQQ ratio.** At the same
   Moderate risk level, a 50/50 stock mix ends with a median of $78,250, against $78,850 for the
   85/15 mix: a difference of about $600 on $50,000 over five years. The QQQ tilt is optimal on
   history but its benefit is small. An investor uneasy about concentrating in tech can hold 50/50
   and give up very little.

## Evidence

**History favours QQQ on return, not clearly on risk-adjusted return.**
Since 1999, QQQ returned 10.5% a year against 8.5% for SPY, and beat SPY in 17 of 27 calendar
years (1999–2025). It also fell 83% in the dot-com crash, against SPY's worst fall of 55%. Over the
last 3 years QQQ returned more (24.2% vs 22.0% a year) but had a *lower* Sharpe ratio (0.94 vs 1.10).

**The Sharpe ratio barely moves above 50% QQQ, but tail risk does.**

| QQQ share | Median 5-yr Sharpe | 1-yr 95% VaR | Worst drawdown (95th pct.) | Median 5-yr value |
|---|---|---|---|---|
| 0% | 0.302 | 21.0% | 50% | $75,060 |
| 50% | 0.349 | 23.6% | 55% | $80,140 |
| 85% (max Sharpe) | 0.354 | 27.0% | 60% | $82,090 |
| 100% | 0.351 | 28.7% | 63% | $82,390 |

The answer to *"What is the 95th-percentile worst drawdown for a tech-heavy portfolio?"*
is **63% for 100% QQQ**, against 50% for 100% SPY.

**The "optimal" ratio depends on which history you believe.** Re-calibrating the simulation
moves the max-Sharpe QQQ share between 5% and 95%:

| Calibration | Max-Sharpe QQQ share |
|---|---|
| Full history 1999–2026 (base case) | 85% |
| Last 15 years | 95% |
| Last 10 years | 95% |
| Last 5 years | 5% |
| Equal-Sharpe prior (no assumed QQQ edge) | 50% |
| Current volatility regime (ML forecast) | 45% |

This is why the recommendation is a range (55–85%) and why the T-bill sizing, which does not
depend on the drift assumption, is the more important lever.

**A/B test: 60/40 vs 50/50 SPY/QQQ shows no reliable difference.**
A 1,000-iteration block bootstrap gives a Sharpe difference of −0.001 (95% CI −0.021 to +0.020,
p = 0.89). The naive paired t-test over rolling 3-year windows reports p < 0.0001, but those windows
overlap by 35 of 36 months. Corrected for the overlap (Newey-West), the same test gives p = 0.14.
The two strategies drift apart by only 1.45% a year.

**Near-term risk is close to normal for QQQ and below normal for SPY.** The machine-learning
volatility model (a HAR baseline plus gradient boosting) forecasts next-month volatility of 26% for
QQQ and 16% for SPY, against long-run levels of 27% and 19%. Out of sample, it beats the
"next month = last month" baseline by 12% (QQQ) and 13% (SPY) on RMSE. Because QQQ's forecast risk
is near its long-run level while SPY's is lower, the current-regime calibration favours a smaller
QQQ share (45%). Volatility can rise quickly, so this is a reason for caution, not for extra risk.

## Risks and limits

- **Model risk:** the Monte Carlo uses geometric Brownian motion, which assumes normally
  distributed returns. Real daily returns have much fatter tails: 43–46 days beyond 4σ since 1999,
  where a normal distribution predicts fewer than one. We mitigate this by calibrating on a full
  cycle that includes three crashes, reporting drawdown percentiles alongside VaR, and
  bootstrapping real returns for the A/B test. Treat the VaR figures as lower bounds.
- **Concentration:** QQQ holds about 100 stocks, heavily weighted to large technology companies.
  SPY already holds most of them, which is why the two correlate at 0.85–0.95.
- **Not personalised advice:** this is an educational analysis. It ignores taxes, trading
  costs beyond expense ratios (SPY 0.09%, QQQ 0.18%), and the investor's other assets.

## Next steps

1. Use the **Allocator** (web app, or Tableau Dashboard 3) to read off the plan for any tolerance
   between 5% and 40%.
2. Rebalance back to target weights once a year, or when either ETF drifts more than 5 points
   from target.
3. Re-run the pipeline before any change of allocation. The dashboards show whether the
   calibration, the forecast or the A/B result has moved.
