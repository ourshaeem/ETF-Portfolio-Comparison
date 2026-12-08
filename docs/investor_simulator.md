# Investor simulator: cash-flow & horizon upgrade

The professor's feedback: the pipeline must answer personalised **cash-flow and timing** questions
that a stock chart cannot, specifically **short-term holding risk** and the impact of
**withdrawals (Sequence of Returns Risk)**. This page lists what the database provides, and where
each answer appears in Tableau, the web app and the AI analyst.

## The four investor questions → where the answer lives

| Question | Views | Tableau | Web app |
|---|---|---|---|
| **Short-term parking:** "I need $50k in 3 or 6 months. What's the chance I lose money in QQQ vs SPY, and is it worth it over T-bills?" | `tv_mc_horizon` (simulated), `tv_hist_qqq_vs_spy`, `tv_hist_window_outcome` (history) | D2 Scenario KPI, D2 Risk by Month; D1 Win Loss, D1 QQQ vs SPY | Investor simulator; Performance → holding windows |
| **Withdrawals:** "If I take out $500 / $1,000 a month, how much faster does QQQ drain my $50k than SPY?" | `tv_mc_cashflow_fan`, `tv_mc_cashflow_month`, `tv_mc_horizon_hist` | D2 Fan (bends down), D2 Risk by Month, D2 Outcome Histogram | Investor simulator (fan, histogram, month-by-month) |
| **Stuck underwater:** "If I invest right before a dip, how many months until I break even?" | `tv_hist_recovery_kpi`, `tv_hist_drawdown_episodes` | D1 Recovery KPI | Performance → underwater |
| **Contributions (DCA, bonus):** "What if I add $500/month instead?" | everything above with `monthly_withdrawal = -500` | `p_withdrawal` = Add $500/mo | Investor simulator → Add $500/mo |

Answers on the 7 Dec 2026 run: a 3-month all-QQQ hold loses money 43% of the time (all-SPY 42%) to
gain a typical $671 more than T-bills, against a 1-in-20 loss of $8,973. Taking $500 a month, a
1-in-20 bad market puts all-QQQ under $25,000 by month 18, against month 26 for all-SPY. Buying QQQ
at the March 2000 peak meant 14.9 years underwater (SPY: 6.6 years). Adding $500 a month to all-QQQ
gives a median $120,969 after 5 years on $80,000 put in (T-bills: $95,559).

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
horizon × cash-flow × risk profile: **the most stock that passes every check below.** More stock
means a higher expected outcome, so the largest passing share is also the best plan.

| Check | Conservative | Moderate | Aggressive |
|---|---|---|---|
| Chance of any loss by the goal date | ≤ 10% | ≤ 20% | ≤ 30% |
| 1-in-20 loss in the first year (or by the goal date, if sooner), % of $50k | ≤ 10% | ≤ 20% | ≤ 30% |
| Chance the balance dips under $25,000 by the goal date (withdrawals) | ≤ 10% | ≤ 20% | ≤ 30% |

The bad-year check is the same 1-year limit that defines the profiles, so the 5-year untouched plan
equals the headline recommendation (Moderate: 74% stock). A 3-month stock position loses money about
40% of the time, so short goals fail the chance-of-loss check and shift into T-bills (Moderate, 6M:
16% QQQ / 2% SPY / 82% T-bills). Withdrawals add sequence-of-returns risk, which the floor check catches.
A plan that dips under the floor even in T-bills ($1,000/mo does by month 30) is a spend-down no mix
can keep above $25k: that check is dropped and `rationale` warns instead, giving when T-bills run out
and this mix's odds of lasting. The search runs on a 5% grid, then refines to 1%. `binding_check`
names the limit that stopped more stock (`NULL` = already at 100% of the max-Sharpe mix).

## Tableau wiring (built into `tableau/ETF_Portfolio.twb`)

The three dashboards keep their structure but are renamed for the questions they now answer.
Parameters are string lists, so each dropdown shows the same labels the views use:

| Parameter | Values (default in bold) | Drives |
|---|---|---|
| `p_period` | 3M, **6M**, 1Y, 3Y, 5Y, 10Y | D1 Win Loss, D1 QQQ vs SPY, D1 Scorecard |
| `p_horizon` | 3M, **6M**, 1Y, 3Y, 5Y | D2 Fan, D2 Outcome Histogram, D2 Scenario KPI, D3 Recommendation, D3 Risk Profiles |
| `p_withdrawal` | **Untouched**, Withdraw $500/mo, Withdraw $1,000/mo, Add $500/mo | every D2 and D3 plan sheet |
| `p_qqq_weight` (existing) | 0–100% QQQ in 5% steps (**60%**); clicking the D2 Frontier also sets it | D2 Fan, D2 Outcome Histogram, D2 Scenario KPI, D2 Risk by Month |

| Dashboard | Sheet | View | Filtered to |
|---|---|---|---|
| **D1 Historical Reality Check** | D1 QQQ vs SPY (headline sentence) | `tv_hist_qqq_vs_spy` | `window_label = p_period` |
| | D1 Scorecard (now follows `p_period`, was fixed to 3Y) | `tv_asset_scorecard` | `period = p_period` |
| | D1 Recovery KPI (months to break even) | `tv_hist_recovery_kpi` | QQQ, SPY |
| | D1 Win Loss (share of windows that made / lost money) | `tv_hist_window_outcome` | `window_label = p_period` |
| | D1 Growth, D1 Drawdown, D1 Rolling Vol (unchanged) | `tv_price_history` | date range |
| **D2 Cash-Flow and Horizon Simulator** | D2 Scenario KPI (one-line answer) | `tv_mc_horizon` | weight, cash flow, horizon |
| | D2 Fan (upgraded: 5th–95th band and median) | `tv_mc_cashflow_fan` | weight, cash flow, `months_ahead ≤ horizon` |
| | D2 Outcome Histogram (red = under the $25k floor) | `tv_mc_horizon_hist` | weight, cash flow, horizon |
| | D2 Risk by Month (all-SPY vs all-QQQ vs your mix) | `tv_mc_cashflow_month` | cash flow; weights 0, 1 and `p_qqq_weight` |
| | D2 Frontier, D2 VaR Curve (unchanged) | `tv_mc_frontier` | — |
| **D3 Strategy and Personalized Allocator** | D3 Recommendation (text: $ per holding, odds, binding limit) | `tv_horizon_recommendation` | horizon, cash flow |
| | D3 Risk Profiles (upgraded: $ split per profile) | `tv_horizon_recommendation` | horizon, cash flow |
| | D3 Mix by Horizon (share in QQQ / SPY / T-bills by goal date) | `tv_horizon_recommendation_long` | cash flow |
| | D3 Rolling Sharpe, D3 Sharpe Gap, D3 Bootstrap Result (unchanged) | `tv_ab_rolling`, `tv_ab_tests` | — |

At `p_horizon` = 5Y and `p_withdrawal` = Untouched, D2 Fan and D3 Risk Profiles show the original
5-year views. "Risk by Month" plots the chance of a loss when untouched or adding, and the chance of
having dipped under $25,000 when withdrawing. Tableau asks for the `tableau_reader` password on first
connect.

## Tables added (all 2NF, all cascade-deleted with their run)

`cf_horizon`, `cf_mode` (reference) · `mc_cashflow_config` (run settings) ·
`mc_cashflow_horizon` (per run × mode × horizon: net cash in, T-bill benchmark) ·
`mc_horizon_summary` (per run × allocation × mode × horizon) · `mc_cashflow_fan` ·
`mc_cashflow_month` (per run × allocation × mode × month: chance of a loss, of dipping under the
floor, of running out) · `mc_horizon_bin` (bin edges per run × horizon × mode, so each cash-flow mode
gets its own histogram axis) · `mc_horizon_hist` (path counts per bin × allocation) ·
`mc_horizon_recommendation`. `risk_profile` gains `max_prob_loss`.

Views for Tableau: `tv_mc_horizon`, `tv_mc_cashflow_fan`, `tv_mc_cashflow_month`,
`tv_mc_horizon_hist`, `tv_horizon_recommendation`, `tv_horizon_recommendation_long` (one row per
holding, for stacked bars), `tv_hist_window_returns`, `tv_hist_window_stats`,
`tv_hist_window_outcome` (made vs lost money, for stacked bars), `tv_hist_qqq_vs_spy`,
`tv_hist_drawdown_episodes`, `tv_hist_recovery_kpi`.
