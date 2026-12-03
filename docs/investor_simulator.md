# Investor simulator: data layer for the cash-flow & horizon upgrade

The professor's feedback: the pipeline must answer personalised **cash-flow and timing** questions
that a stock chart cannot, specifically **short-term holding risk** and the impact of
**withdrawals (Sequence of Returns Risk)**. This page lists what the database now provides and which
Tableau sheet each view feeds.

## The four investor questions → where the answer lives

| Question | Answer from | Key columns |
|---|---|---|
| **Short-term parking:** "I need $50k in 3 or 6 months. What's the chance I lose money in QQQ vs SPY, and is it worth it over T-bills?" | `tv_mc_horizon` (simulated), `tv_hist_qqq_vs_spy` (history) | `prob_loss`, `value_p05`, `tbill_wealth`, `median_gain_vs_tbills`; `headline` |
| **Withdrawals:** "If I take out $500 / $1,000 a month, how much faster does QQQ drain my $50k than SPY?" | `tv_mc_horizon`, `tv_mc_cashflow_fan` | `prob_below_floor`, `prob_depleted`, `value_p05..p95`; fan bends down |
| **Stuck underwater:** "If I invest right before a dip, how many months until I break even?" | `tv_hist_drawdown_episodes`, `tv_hist_recovery_kpi` | `months_underwater`, `worst_months_underwater`, `median_months_underwater_10pct` |
| **Contributions (DCA, bonus):** "What if I add $500/month instead?" | `tv_mc_horizon` with `monthly_withdrawal = -500` | `net_cash_in`, `wealth_p50`, `prob_loss` |

## Definitions (say these the same way in the presentation)

- **Cash flows** happen every 21 trading days (once a month). `monthly_withdrawal` > 0 takes money
  out, < 0 adds money, 0 = untouched. A withdrawal can't take the balance below $0; a path that
  reaches $0 is **depleted**.
- **Total wealth** = balance left + cash actually withdrawn. **Net cash in** = $50k + contributions.
- **`prob_loss`** = share of the 10,000 paths where total wealth < net cash in. Taking your own money
  out is not a loss; bad returns are.
- **`prob_below_initial`** = share of paths where the *account balance* is under $50k.
- **`prob_below_floor`** = share of paths whose balance *ever* dropped below the $25k safety floor
  by that horizon. **`prob_depleted`** = share at $0.
- **`var95_pct`** = the 1-in-20 bad-case loss of total wealth vs. net cash in, as % of $50k
  (negative = still a gain).
- **`tbill_wealth`** = the same cash-flow plan held 100% in T-bills (the risk-free benchmark).
- **Historical windows** overlap: one 3M window ends on every trading day.

## Horizon-aware allocator (`tv_horizon_recommendation`)

Keeps the base run's max-Sharpe SPY/QQQ mix and sizes a T-bill sleeve for each
horizon × cash-flow × risk profile: **the most stock whose chance of any loss and 1-in-20 bad case
both stay within the profile's limits.**

| Profile | Max chance of any loss | Max 1-in-20 loss (% of $50k) |
|---|---|---|
| Conservative | 10% | 10% |
| Moderate | 20% | 20% |
| Aggressive | 30% | 30% |

A 3-month stock position loses money roughly 40% of the time, so short goals fail the probability
limit and shift into T-bills; 5-year goals can hold much more stock. That is the behaviour the
upgrade plan asks for. `rationale` explains each pick in one sentence and warns when withdrawals run
the money out.

## Tableau wiring

| Dashboard | Sheet | View | Parameter / filter |
|---|---|---|---|
| D1 Historical | Rolling 3M/6M win/loss | `tv_hist_window_returns` (histogram of `window_return`), `tv_hist_window_stats` | `window_label = [p_period]` |
| D1 Historical | QQQ vs SPY headline text | `tv_hist_qqq_vs_spy.headline` | `window_label = [p_period]` |
| D1 Historical | Months to Recovery KPI | `tv_hist_recovery_kpi` | — |
| D1 Historical | Scorecard | `tv_asset_scorecard` (now also has `3M`, `6M`) | `period = [p_period]` |
| D2 Simulator | Fan chart | `tv_mc_cashflow_fan` | `qqq_weight = [p_qqq_weight]`, `monthly_withdrawal = [p_withdrawal]`, `step <= [p_horizon] * 21` |
| D2 Simulator | Risk tiles / bars | `tv_mc_horizon` | `horizon_months = [p_horizon]`, `monthly_withdrawal = [p_withdrawal]` |
| D3 Allocator | Recommendation text + $ split | `tv_horizon_recommendation` | `risk_profile`, `horizon_months = [p_horizon]`, `monthly_withdrawal = [p_withdrawal]` |

Suggested parameter values: `p_horizon` = 3, 6, 12, 36, 60 (display as 3M … 5Y);
`p_withdrawal` = 0, 500, 1000, -500 (display as Untouched, $500/mo, $1,000/mo, Add $500/mo);
add `3M` and `6M` to `p_period`.

## Tables added (all 2NF, all cascade-deleted with their run)

`cf_horizon`, `cf_mode` (reference) · `mc_cashflow_config` (run settings) ·
`mc_cashflow_horizon` (per run × mode × horizon: net cash in, T-bill benchmark) ·
`mc_horizon_summary` (per run × allocation × mode × horizon) · `mc_cashflow_fan` ·
`mc_horizon_recommendation`. `risk_profile` gains `max_prob_loss`.
