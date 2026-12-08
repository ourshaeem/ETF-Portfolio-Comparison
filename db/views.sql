-- =============================================================================
-- Tableau-facing views (prefix tv_). Tableau Desktop connects LIVE to Postgres
-- and reads only these views, so every pipeline run is reflected on refresh with
-- no file exports. Model views always point at the latest successful run.
-- =============================================================================

-- Views hold no data, so drop and recreate them: lets view columns evolve freely.
DO $$
DECLARE v RECORD;
BEGIN
    FOR v IN SELECT viewname FROM pg_views WHERE schemaname = 'public' AND viewname LIKE 'tv\_%' LOOP
        EXECUTE format('DROP VIEW IF EXISTS %I CASCADE', v.viewname);
    END LOOP;
END
$$;

CREATE OR REPLACE FUNCTION latest_run_id(p_type TEXT) RETURNS INT
LANGUAGE sql STABLE AS $$
    SELECT max(run_id) FROM model_run WHERE run_type = p_type AND status = 'success'
$$;

-- ------------------------------------------------- Dashboard 1: performance --
CREATE OR REPLACE VIEW tv_price_history AS
SELECT a.symbol,
       a.name               AS fund_name,
       a.category,
       a.is_core,
       a.expense_ratio,
       p.trade_date,
       p.close::float       AS close,
       p.adj_close::float   AS adj_close,
       p.volume,
       f.simple_return,
       f.log_return,
       f.growth_of_50k,
       f.drawdown,
       f.rolling_vol_63d,
       f.rolling_return_252d,
       f.rolling_sharpe_252d,
       f.ttm_dividend_yield,
       d.amount::float      AS dividend_amount
FROM price_daily p
JOIN asset a                    ON a.asset_id = p.asset_id
LEFT JOIN asset_feature_daily f ON f.asset_id = p.asset_id AND f.trade_date = p.trade_date
LEFT JOIN dividend d            ON d.asset_id = p.asset_id AND d.ex_date = p.trade_date
WHERE a.asset_class = 'ETF';

CREATE OR REPLACE VIEW tv_asset_scorecard AS
SELECT a.symbol, a.name AS fund_name, a.is_core, a.expense_ratio,
       s.period, s.period_start, s.period_end, s.total_return, s.cagr, s.vol_annual,
       s.sharpe, s.sortino, s.max_drawdown, s.var95_daily, s.cvar95_daily
FROM asset_period_stat s
JOIN asset a ON a.asset_id = s.asset_id;

CREATE OR REPLACE VIEW tv_portfolio_history AS
SELECT p.code AS portfolio_code, p.name AS portfolio_name, p.rebalance_freq,
       d.trade_date, d.value, d.daily_return, d.drawdown, d.rolling_vol_63d
FROM portfolio_daily d
JOIN portfolio p ON p.portfolio_id = d.portfolio_id;

CREATE OR REPLACE VIEW tv_portfolio_scorecard AS
SELECT p.code AS portfolio_code, p.name AS portfolio_name,
       s.period, s.period_start, s.period_end, s.total_return, s.cagr, s.vol_annual,
       s.sharpe, s.sortino, s.max_drawdown, s.var95_daily, s.cvar95_daily
FROM portfolio_period_stat s
JOIN portfolio p ON p.portfolio_id = s.portfolio_id;

CREATE OR REPLACE VIEW tv_sector_exposure AS
SELECT a.symbol, s.sector_name, w.weight::float AS weight, w.as_of
FROM asset_sector_weight w
JOIN asset a  ON a.asset_id = w.asset_id
JOIN sector s ON s.sector_id = w.sector_id
WHERE w.as_of = (SELECT max(as_of) FROM asset_sector_weight x WHERE x.asset_id = w.asset_id);

CREATE OR REPLACE VIEW tv_top_holdings AS
SELECT a.symbol AS etf, s.symbol AS holding, s.name AS holding_name, h.weight::float AS weight, h.as_of
FROM asset_holding h
JOIN asset a    ON a.asset_id = h.asset_id
JOIN security s ON s.security_id = h.security_id
WHERE h.as_of = (SELECT max(as_of) FROM asset_holding x WHERE x.asset_id = h.asset_id);

CREATE OR REPLACE VIEW tv_risk_free AS
SELECT r.rate_date, r.annual_rate::float AS annual_rate, ds.name AS source
FROM risk_free_rate r
JOIN data_source ds ON ds.source_id = r.source_id;

-- --------------------------------------------- Dashboard 2: risk & Monte Carlo --
CREATE OR REPLACE VIEW tv_mc_frontier AS
SELECT s.run_id,
       r.as_of_date,
       s.qqq_weight::float                    AS qqq_weight,
       (1 - s.qqq_weight)::float              AS spy_weight,
       to_char(s.qqq_weight * 100, 'FM990') || '% QQQ / ' ||
       to_char((1 - s.qqq_weight) * 100, 'FM990') || '% SPY' AS allocation_label,
       s.exp_return_annual, s.vol_annual, s.sharpe_ex_ante, s.sharpe_median, s.sortino_median,
       s.cagr_median, s.terminal_mean, s.terminal_p05, s.terminal_p50, s.terminal_p95,
       s.var95_1y, s.var95_1y_pct, s.cvar95_1y, s.var95_horizon,
       s.mdd_median, s.mdd_p95, s.prob_loss_horizon,
       s.sharpe_median = max(s.sharpe_median) OVER () AS is_max_sharpe,
       c.n_paths, c.horizon_years, c.initial_investment::float AS initial_investment,
       c.risk_free_annual, c.calibration_start, c.calibration_end
FROM mc_allocation_summary s
JOIN model_run r     ON r.run_id = s.run_id
JOIN mc_run_config c ON c.run_id = s.run_id
WHERE s.run_id = latest_run_id('monte_carlo');

CREATE OR REPLACE VIEW tv_mc_fan AS
SELECT f.qqq_weight::float AS qqq_weight,
       f.step,
       round(f.step / 252.0, 3)::float AS years_ahead,
       (r.as_of_date + (f.step * 365.25 / 252)::int) AS projected_date,
       f.p05, f.p25, f.p50, f.p75, f.p95, f.mean
FROM mc_fan f
JOIN model_run r ON r.run_id = f.run_id
WHERE f.run_id = latest_run_id('monte_carlo');

CREATE OR REPLACE VIEW tv_mc_terminal AS
SELECT t.qqq_weight::float AS qqq_weight, t.path_id, t.terminal_value, t.value_1y, t.max_drawdown,
       t.terminal_value < c.initial_investment AS is_loss
FROM mc_terminal t
JOIN mc_run_config c ON c.run_id = t.run_id
WHERE t.run_id = latest_run_id('monte_carlo');

CREATE OR REPLACE VIEW tv_mc_sample_paths AS
SELECT sp.qqq_weight::float AS qqq_weight, sp.path_id, sp.step,
       (r.as_of_date + (sp.step * 365.25 / 252)::int) AS projected_date,
       sp.value
FROM mc_sample_path sp
JOIN model_run r ON r.run_id = sp.run_id
WHERE sp.run_id = latest_run_id('monte_carlo');

CREATE OR REPLACE VIEW tv_mc_parameters AS
SELECT a.symbol, p.mu_annual, p.sigma_annual,
       (SELECT correlation FROM mc_asset_correlation c
         WHERE c.run_id = p.run_id LIMIT 1) AS spy_qqq_correlation
FROM mc_asset_param p
JOIN asset a ON a.asset_id = p.asset_id
WHERE p.run_id = latest_run_id('monte_carlo');

CREATE OR REPLACE VIEW tv_mc_scenarios AS
SELECT sc.scenario_code, sc.label AS scenario, sc.description,
       sc.calibration_start, sc.calibration_end,
       sc.spy_mu, sc.spy_sigma, sc.qqq_mu, sc.qqq_sigma, sc.correlation,
       sc.max_sharpe_weight::float AS max_sharpe_weight,
       f.qqq_weight::float AS qqq_weight, f.exp_return_annual, f.vol_annual,
       f.sharpe_median, f.cagr_median, f.var95_1y_pct, f.mdd_p95, f.terminal_p50,
       f.qqq_weight = sc.max_sharpe_weight AS is_max_sharpe
FROM mc_scenario sc
JOIN mc_scenario_frontier f ON f.run_id = sc.run_id AND f.scenario_code = sc.scenario_code
WHERE sc.run_id = latest_run_id('monte_carlo');

-- --------------------------------------- Dashboard 3: A/B test & allocator --
CREATE OR REPLACE VIEW tv_recommendation AS
SELECT rp.name AS risk_profile, rp.max_var95_1y_pct::float AS max_var95_1y_pct, rp.description,
       rec.recommended_qqq_weight::float                         AS qqq_share_of_equity,
       rec.equity_fraction::float                                AS equity_fraction,
       (rec.equity_fraction * rec.recommended_qqq_weight)::float AS qqq_weight,
       (rec.equity_fraction * (1 - rec.recommended_qqq_weight))::float AS spy_weight,
       (1 - rec.equity_fraction)::float                          AS tbill_weight,
       round(c.initial_investment * rec.equity_fraction * rec.recommended_qqq_weight, 2)::float       AS qqq_dollars,
       round(c.initial_investment * rec.equity_fraction * (1 - rec.recommended_qqq_weight), 2)::float AS spy_dollars,
       round(c.initial_investment * (1 - rec.equity_fraction), 2)::float                              AS tbill_dollars,
       rec.within_tolerance, rec.rationale,
       rec.exp_return_annual, rec.vol_annual, rec.sharpe_median, rec.cagr_median,
       rec.var95_1y, rec.var95_1y_pct, rec.mdd_p95, rec.terminal_p05, rec.terminal_p50, rec.terminal_p95
FROM recommendation rec
JOIN risk_profile rp  ON rp.profile_id = rec.profile_id
JOIN mc_run_config c  ON c.run_id = rec.run_id
WHERE rec.run_id = latest_run_id('monte_carlo');

-- Robustness: Sharpe "regret" of each allocation vs the best allocation in each
-- calibration scenario. The minimax-regret weight is the ratio that is never far from
-- optimal whichever history you believe. (ML-vol is a stress test, not a calibration.)
CREATE OR REPLACE VIEW tv_mc_regret AS
WITH r AS (
    SELECT qqq_weight, scenario_code,
           max(sharpe_median) OVER (PARTITION BY scenario_code) - sharpe_median AS regret
    FROM tv_mc_scenarios
    WHERE scenario_code <> 'ml_vol'
)
SELECT qqq_weight, max(regret) AS max_regret, avg(regret) AS avg_regret,
       max(regret) = min(max(regret)) OVER () AS is_minimax_regret
FROM r
GROUP BY qqq_weight;

CREATE OR REPLACE VIEW tv_ab_rolling AS
SELECT w.window_start, w.window_end,
       pa.code AS portfolio_a, pb.code AS portfolio_b,
       w.return_a, w.return_b, w.vol_a, w.vol_b,
       w.sharpe_a, w.sharpe_b, w.sharpe_a - w.sharpe_b AS sharpe_diff,
       w.mdd_a, w.mdd_b, w.tracking_error
FROM ab_rolling_window w
JOIN ab_experiment e ON e.run_id = w.run_id
JOIN portfolio pa    ON pa.portfolio_id = e.portfolio_a_id
JOIN portfolio pb    ON pb.portfolio_id = e.portfolio_b_id
WHERE w.run_id = latest_run_id('ab_test');

CREATE OR REPLACE VIEW tv_ab_tests AS
SELECT t.test_name, t.metric, t.estimate, t.statistic, t.p_value, t.ci_low, t.ci_high,
       t.n_obs, t.significant, t.notes, e.sample_start, e.sample_end,
       e.bootstrap_iterations, e.window_days
FROM ab_test_result t
JOIN ab_experiment e ON e.run_id = t.run_id
WHERE t.run_id = latest_run_id('ab_test');

CREATE OR REPLACE VIEW tv_ab_bootstrap AS
SELECT iteration, sharpe_diff, return_diff
FROM ab_bootstrap_sample
WHERE run_id = latest_run_id('ab_test');

-- ------------------------------------------------------------ ML & live data --
CREATE OR REPLACE VIEW tv_ml_predictions AS
SELECT a.symbol, p.model_name, p.trade_date, p.predicted_vol,
       f.fwd_realized_vol_21d AS realized_vol
FROM ml_vol_prediction p
JOIN asset a ON a.asset_id = p.asset_id
LEFT JOIN asset_feature_daily f ON f.asset_id = p.asset_id AND f.trade_date = p.trade_date
WHERE p.run_id = latest_run_id('ml_vol');

CREATE OR REPLACE VIEW tv_ml_metrics AS
SELECT a.symbol, m.model_name, m.fold, m.rmse, m.mae, m.r2, m.qlike, m.n_obs
FROM ml_model_metric m
JOIN asset a ON a.asset_id = m.asset_id
WHERE m.run_id = latest_run_id('ml_vol');

CREATE OR REPLACE VIEW tv_ml_forecast AS
SELECT a.symbol, f.model_name, f.forecast_vol, r.as_of_date
FROM ml_vol_forecast f
JOIN asset a     ON a.asset_id = f.asset_id
JOIN model_run r ON r.run_id = f.run_id
WHERE f.run_id = latest_run_id('ml_vol');

CREATE OR REPLACE VIEW tv_live_quotes AS
SELECT a.symbol, q.quote_ts, q.price::float AS price, q.previous_close::float AS previous_close,
       (q.price / NULLIF(q.previous_close, 0) - 1)::float AS change_pct
FROM live_quote q
JOIN asset a ON a.asset_id = q.asset_id
WHERE q.quote_ts > now() - interval '7 days';

-- =============================================================================
-- Investor simulator upgrade: cash-flow & horizon questions
-- =============================================================================

-- ---------------------------------------- D1: Historical reality check (new) --
-- Long format: one row per (ETF, window end date, window length), so Tableau's
-- p_period parameter can filter window_label to '3M' ... '10Y'.
-- Windows overlap (one per trading day), which is standard for rolling-window stats.
CREATE OR REPLACE VIEW tv_hist_window_returns AS
WITH r AS (
    SELECT a.symbol, a.is_core, p.trade_date, p.adj_close,
           LAG(p.adj_close, 63)   OVER w AS adj_3m,
           LAG(p.adj_close, 126)  OVER w AS adj_6m,
           LAG(p.adj_close, 252)  OVER w AS adj_1y,
           LAG(p.adj_close, 756)  OVER w AS adj_3y,
           LAG(p.adj_close, 1260) OVER w AS adj_5y,
           LAG(p.adj_close, 2520) OVER w AS adj_10y
    FROM price_daily p
    JOIN asset a ON a.asset_id = p.asset_id
    WHERE a.asset_class = 'ETF'
    WINDOW w AS (PARTITION BY p.asset_id ORDER BY p.trade_date)
)
SELECT r.symbol, r.is_core, r.trade_date AS window_end,
       v.window_label, v.window_days, (r.adj_close / v.start_price - 1)::float AS window_return
FROM r
CROSS JOIN LATERAL (VALUES ('3M', 63, r.adj_3m), ('6M', 126, r.adj_6m), ('1Y', 252, r.adj_1y),
                           ('3Y', 756, r.adj_3y), ('5Y', 1260, r.adj_5y), ('10Y', 2520, r.adj_10y))
    AS v(window_label, window_days, start_price)
WHERE v.start_price IS NOT NULL;

-- Win/loss rate of every historical holding window, per ETF.
CREATE OR REPLACE VIEW tv_hist_window_stats AS
SELECT symbol, is_core, window_label, window_days,
       count(*)                                                        AS n_windows,
       min(window_end)                                                 AS first_window_end,
       max(window_end)                                                 AS last_window_end,
       avg((window_return > 0)::int)::float                            AS pct_positive,
       avg((window_return < 0)::int)::float                            AS pct_negative,
       percentile_cont(0.5)  WITHIN GROUP (ORDER BY window_return)     AS median_return,
       percentile_cont(0.05) WITHIN GROUP (ORDER BY window_return)     AS p05_return,
       min(window_return)                                              AS worst_return,
       max(window_return)                                              AS best_return
FROM tv_hist_window_returns
GROUP BY symbol, is_core, window_label, window_days;

-- The same split, one row per outcome: a stacked win/loss bar in Tableau
-- (Rows = symbol, Columns = share, Colour = outcome, filter window_label = p_period).
CREATE OR REPLACE VIEW tv_hist_window_outcome AS
SELECT s.symbol, s.is_core, s.window_label, s.window_days, s.n_windows, o.outcome, o.sort_order, o.share
FROM tv_hist_window_stats s
CROSS JOIN LATERAL (VALUES ('Made money', 1, s.pct_positive), ('Lost money', 2, s.pct_negative))
    AS o(outcome, sort_order, share);

-- Head-to-head on the same windows: "QQQ beat SPY X% of the time but lost money Y%".
-- QQQ and SPY are paired by grouping on the window, not by joining the view to
-- itself: with Tableau's window_label filter the planner ran the self-join as a
-- nested loop that recomputed the window functions per row (minutes per query).
CREATE OR REPLACE VIEW tv_hist_qqq_vs_spy AS
WITH pair AS (
    SELECT window_label, window_days, window_end,
           max(window_return) FILTER (WHERE symbol = 'QQQ') AS qqq_return,
           max(window_return) FILTER (WHERE symbol = 'SPY') AS spy_return
    FROM tv_hist_window_returns
    WHERE symbol IN ('QQQ', 'SPY')
    GROUP BY window_label, window_days, window_end
    HAVING count(*) FILTER (WHERE symbol = 'QQQ') > 0
       AND count(*) FILTER (WHERE symbol = 'SPY') > 0
), agg AS (
    SELECT window_label, window_days, count(*) AS n_windows,
           min(window_end) AS first_window_end, max(window_end) AS last_window_end,
           avg((qqq_return > spy_return)::int)::float AS pct_qqq_beats_spy,
           avg((qqq_return < 0)::int)::float          AS pct_qqq_loses,
           avg((spy_return < 0)::int)::float          AS pct_spy_loses,
           avg((qqq_return < 0 AND spy_return < 0)::int)::float AS pct_both_lose,
           avg(qqq_return - spy_return)::float        AS avg_spread
    FROM pair
    GROUP BY window_label, window_days
)
SELECT agg.*,
       format('Historically, if you held untouched for any random %s window, QQQ beat SPY %s%% '
              'of the time, but lost money %s%% of the time (SPY lost money %s%% of the time).',
              window_label, round((pct_qqq_beats_spy * 100)::numeric),
              round((pct_qqq_loses * 100)::numeric), round((pct_spy_loses * 100)::numeric)) AS headline
FROM agg;

-- Every drawdown episode: peak -> trough -> back to the old peak ("stuck underwater").
-- Investing right at the peak means waiting months_underwater to break even.
CREATE OR REPLACE VIEW tv_hist_drawdown_episodes AS
WITH d AS (
    SELECT f.asset_id, f.trade_date, f.drawdown, f.drawdown < 0 AS under,
           LAG(f.drawdown < 0, 1, false) OVER (PARTITION BY f.asset_id ORDER BY f.trade_date) AS prev_under
    FROM asset_feature_daily f
    WHERE f.drawdown IS NOT NULL
), g AS (
    SELECT *, sum((under AND NOT prev_under)::int)
                  OVER (PARTITION BY asset_id ORDER BY trade_date) AS episode
    FROM d
), ep AS (
    SELECT asset_id, episode,
           min(trade_date) AS first_under, max(trade_date) AS last_under, min(drawdown) AS depth,
           (array_agg(trade_date ORDER BY drawdown, trade_date))[1] AS trough_date
    FROM g
    WHERE under
    GROUP BY asset_id, episode
), dated AS (
    SELECT ep.*,
           (SELECT max(x.trade_date) FROM asset_feature_daily x
             WHERE x.asset_id = ep.asset_id AND x.trade_date < ep.first_under) AS peak_date,
           (SELECT min(x.trade_date) FROM asset_feature_daily x
             WHERE x.asset_id = ep.asset_id AND x.trade_date > ep.last_under) AS recovery_date,
           (SELECT max(x.trade_date) FROM asset_feature_daily x
             WHERE x.asset_id = ep.asset_id) AS data_end
    FROM ep
)
SELECT a.symbol, a.is_core, dt.episode,
       COALESCE(dt.peak_date, dt.first_under) AS peak_date, dt.trough_date, dt.recovery_date,
       dt.recovery_date IS NOT NULL AS recovered,
       (-dt.depth)::float AS depth,
       round(((dt.trough_date - COALESCE(dt.peak_date, dt.first_under)) / 30.4375)::numeric, 1)::float
           AS months_to_trough,
       round(((COALESCE(dt.recovery_date, dt.data_end) - dt.trough_date) / 30.4375)::numeric, 1)::float
           AS months_trough_to_recovery,
       round(((COALESCE(dt.recovery_date, dt.data_end) - COALESCE(dt.peak_date, dt.first_under)) / 30.4375)::numeric, 1)::float
           AS months_underwater
FROM dated dt
JOIN asset a ON a.asset_id = dt.asset_id
WHERE a.asset_class = 'ETF';

-- Months-to-recovery KPI tiles for D1. kpi_text is a ready-made sentence for a text sheet.
CREATE OR REPLACE VIEW tv_hist_recovery_kpi AS
WITH e AS (SELECT * FROM tv_hist_drawdown_episodes),
worst AS (
    SELECT DISTINCT ON (symbol) symbol, is_core, depth, peak_date, trough_date, recovery_date, months_underwater
    FROM e ORDER BY symbol, depth DESC
),
stats AS (
    SELECT symbol,
           max(months_underwater)                     AS max_months_underwater,
           count(*) FILTER (WHERE depth >= 0.10)      AS n_drawdowns_10pct,
           round((percentile_cont(0.5) WITHIN GROUP (ORDER BY months_underwater)
                  FILTER (WHERE depth >= 0.10 AND recovered))::numeric, 1)::float AS median_months_underwater_10pct
    FROM e
    GROUP BY symbol
),
cur AS (
    SELECT DISTINCT ON (a.symbol) a.symbol, (-f.drawdown)::float AS current_drawdown
    FROM asset_feature_daily f JOIN asset a ON a.asset_id = f.asset_id
    ORDER BY a.symbol, f.trade_date DESC
)
SELECT w.symbol, w.is_core,
       w.depth             AS worst_drawdown,
       w.peak_date         AS worst_peak_date,
       w.trough_date       AS worst_trough_date,
       w.recovery_date     AS worst_recovery_date,
       w.months_underwater AS worst_months_underwater,
       s.max_months_underwater, s.n_drawdowns_10pct, s.median_months_underwater_10pct,
       c.current_drawdown,
       w.symbol || ': investing at the ' || to_char(w.peak_date, 'Mon YYYY') || ' peak meant a '
           || round((w.depth * 100)::numeric) || '% fall and '
           || CASE WHEN w.months_underwater >= 24 THEN round((w.months_underwater / 12)::numeric, 1) || ' years'
                   ELSE round(w.months_underwater::numeric) || ' months' END
           || CASE WHEN w.recovery_date IS NULL THEN ' underwater so far'
                   ELSE ' underwater (break-even ' || to_char(w.recovery_date, 'Mon YYYY') || ')' END
           || '. A typical 10%+ dip took ' || COALESCE(s.median_months_underwater_10pct::text, '?')
           || ' months to recover.' AS kpi_text
FROM worst w
JOIN stats s ON s.symbol = w.symbol
LEFT JOIN cur c ON c.symbol = w.symbol;

-- -------------------------------- D2: Cash-flow & horizon simulator (new) --
-- One row per (allocation, cash-flow mode, horizon). Filter in Tableau with
-- qqq_weight = [p_qqq_weight], monthly_withdrawal = [p_withdrawal], horizon_months = [p_horizon].
CREATE OR REPLACE VIEW tv_mc_horizon AS
SELECT s.run_id, r.as_of_date,
       s.horizon_months, h.label AS horizon_label, h.trading_days,
       s.monthly_withdrawal::float AS monthly_withdrawal, m.label AS cashflow_label,
       s.qqq_weight::float AS qqq_weight, (1 - s.qqq_weight)::float AS spy_weight,
       to_char(s.qqq_weight * 100, 'FM990') || '% QQQ / ' ||
       to_char((1 - s.qqq_weight) * 100, 'FM990') || '% SPY' AS allocation_label,
       ch.net_cash_in, ch.planned_withdrawals, ch.tbill_wealth, ch.tbill_balance, ch.plan_sustainable,
       s.value_mean, s.value_p05, s.value_p25, s.value_p50, s.value_p75, s.value_p95,
       s.withdrawn_median, s.wealth_mean, s.wealth_p05, s.wealth_p50, s.wealth_p95,
       s.wealth_p50 - ch.tbill_wealth AS median_gain_vs_tbills,
       ch.net_cash_in - s.wealth_p05  AS bad_case_loss,      -- $ lost in the 1-in-20 bad case
       s.prob_loss, s.prob_below_initial, s.prob_below_floor, s.prob_depleted,
       s.var95_pct, s.median_return_pct,
       c.initial_investment::float AS initial_investment, cc.shortfall_floor::float AS shortfall_floor,
       'Chance of a loss ' || round((s.prob_loss * 100)::numeric) || '% (T-bills 0%) · 1-in-20 bad case '
           || CASE WHEN ch.net_cash_in - s.wealth_p05 > 0
                   THEN '-' || to_char(ch.net_cash_in - s.wealth_p05, 'FM$999,999,990')
                   ELSE '+' || to_char(s.wealth_p05 - ch.net_cash_in, 'FM$999,999,990') END
           || ' · median ' || to_char(s.wealth_p50, 'FM$999,999,990')
           || ' vs ' || to_char(ch.tbill_wealth, 'FM$999,999,990') || ' in T-bills'
           || ' · dips under ' || to_char(cc.shortfall_floor, 'FM$999,999,990') || ' '
           || round((s.prob_below_floor * 100)::numeric) || '% · runs out '
           || round((s.prob_depleted * 100)::numeric) || '%' AS kpi_text
FROM mc_horizon_summary s
JOIN mc_cashflow_horizon ch USING (run_id, monthly_withdrawal, horizon_months)
JOIN cf_horizon h           USING (horizon_months)
JOIN cf_mode m              USING (monthly_withdrawal)
JOIN model_run r            USING (run_id)
JOIN mc_run_config c        USING (run_id)
JOIN mc_cashflow_config cc  USING (run_id)
WHERE s.run_id = latest_run_id('monte_carlo');

-- Fan chart that bends down under withdrawals. Filter in Tableau with
-- [Months Ahead] <= [p_horizon] and [Monthly Withdrawal] = [p_withdrawal].
CREATE OR REPLACE VIEW tv_mc_cashflow_fan AS
SELECT f.qqq_weight::float AS qqq_weight,
       f.monthly_withdrawal::float AS monthly_withdrawal, m.label AS cashflow_label,
       f.step,
       round(f.step / 21.0, 2)::float  AS months_ahead,
       round(f.step / 252.0, 3)::float AS years_ahead,
       (r.as_of_date + (f.step * 365.25 / 252)::int) AS projected_date,
       f.p05, f.p25, f.p50, f.p75, f.p95, f.mean
FROM mc_cashflow_fan f
JOIN cf_mode m   ON m.monthly_withdrawal = f.monthly_withdrawal
JOIN model_run r ON r.run_id = f.run_id
WHERE f.run_id = latest_run_id('monte_carlo');

-- Month-by-month: chance of being underwater, of having dipped under the floor, and of
-- having run out. Compare 0% / 100% QQQ / [p_qqq_weight] under [p_withdrawal].
CREATE OR REPLACE VIEW tv_mc_cashflow_month AS
SELECT f.qqq_weight::float AS qqq_weight,
       to_char(f.qqq_weight * 100, 'FM990') || '% QQQ / ' ||
       to_char((1 - f.qqq_weight) * 100, 'FM990') || '% SPY' AS allocation_label,
       f.monthly_withdrawal::float AS monthly_withdrawal, m.label AS cashflow_label,
       f.month, f.prob_loss, f.prob_below_floor, f.prob_depleted,
       cc.shortfall_floor::float AS shortfall_floor
FROM mc_cashflow_month f
JOIN cf_mode m             ON m.monthly_withdrawal = f.monthly_withdrawal
JOIN mc_cashflow_config cc ON cc.run_id = f.run_id
WHERE f.run_id = latest_run_id('monte_carlo');

-- Where the balance ends up at each horizon (shared bins per horizon).
CREATE OR REPLACE VIEW tv_mc_horizon_hist AS
SELECT hh.horizon_months, h.label AS horizon_label,
       hh.qqq_weight::float AS qqq_weight,
       hh.monthly_withdrawal::float AS monthly_withdrawal, m.label AS cashflow_label,
       hh.bin, b.bin_lo, b.bin_hi, (b.bin_lo + b.bin_hi) / 2 AS bin_mid,
       hh.n_paths,
       hh.n_paths::float / sum(hh.n_paths) OVER (PARTITION BY hh.horizon_months, hh.qqq_weight, hh.monthly_withdrawal)
           AS share_of_paths,
       CASE WHEN (b.bin_lo + b.bin_hi) / 2 < cc.shortfall_floor
                THEN 'Under the ' || to_char(cc.shortfall_floor, 'FM$999,999,990') || ' floor'
            WHEN (b.bin_lo + b.bin_hi) / 2 < c.initial_investment
                THEN 'Under ' || to_char(c.initial_investment, 'FM$999,999,990')
            ELSE to_char(c.initial_investment, 'FM$999,999,990') || ' or more' END AS zone
FROM mc_horizon_hist hh
JOIN mc_horizon_bin b      USING (run_id, horizon_months, monthly_withdrawal, bin)
JOIN cf_horizon h          USING (horizon_months)
JOIN cf_mode m             USING (monthly_withdrawal)
JOIN mc_run_config c       USING (run_id)
JOIN mc_cashflow_config cc USING (run_id)
WHERE hh.run_id = latest_run_id('monte_carlo');

-- ---------------------------- D3: Personalised allocator by horizon (new) --
-- all_qqq_* / all_spy_*: the same goal put entirely in one ETF, for the "don't go
-- all-in on QQQ for a 3-month goal" comparison.
CREATE OR REPLACE VIEW tv_horizon_recommendation AS
SELECT rp.name AS risk_profile, rp.profile_id, rp.max_var95_1y_pct::float AS max_loss_pct,
       rp.max_prob_loss::float AS max_prob_loss,
       rec.horizon_months, h.label AS horizon_label,
       rec.monthly_withdrawal::float AS monthly_withdrawal, m.label AS cashflow_label,
       rec.recommended_qqq_weight::float                          AS qqq_share_of_equity,
       rec.equity_fraction::float                                 AS equity_fraction,
       (rec.equity_fraction * rec.recommended_qqq_weight)::float  AS qqq_weight,
       (rec.equity_fraction * (1 - rec.recommended_qqq_weight))::float AS spy_weight,
       (1 - rec.equity_fraction)::float                           AS tbill_weight,
       round(c.initial_investment * rec.equity_fraction * rec.recommended_qqq_weight, 2)::float       AS qqq_dollars,
       round(c.initial_investment * rec.equity_fraction * (1 - rec.recommended_qqq_weight), 2)::float AS spy_dollars,
       round(c.initial_investment * (1 - rec.equity_fraction), 2)::float                              AS tbill_dollars,
       rec.binding_check, rec.bad_year_loss_pct, rec.rationale,
       rec.value_p05, rec.value_p50, rec.value_p95, rec.wealth_mean, rec.wealth_p05, rec.wealth_p50,
       rec.var95_pct, rec.prob_loss, rec.prob_below_floor, rec.prob_depleted,
       ch.net_cash_in, ch.tbill_wealth, ch.plan_sustainable,
       q.prob_loss                AS all_qqq_prob_loss,
       ch.net_cash_in - q.wealth_p05  AS all_qqq_bad_case_loss,
       sp.prob_loss               AS all_spy_prob_loss,
       ch.net_cash_in - sp.wealth_p05 AS all_spy_bad_case_loss
FROM mc_horizon_recommendation rec
JOIN risk_profile rp        ON rp.profile_id = rec.profile_id
JOIN cf_horizon h           ON h.horizon_months = rec.horizon_months
JOIN cf_mode m              ON m.monthly_withdrawal = rec.monthly_withdrawal
JOIN mc_run_config c        ON c.run_id = rec.run_id
JOIN mc_cashflow_horizon ch ON ch.run_id = rec.run_id AND ch.monthly_withdrawal = rec.monthly_withdrawal
                           AND ch.horizon_months = rec.horizon_months
LEFT JOIN mc_horizon_summary q  ON q.run_id = rec.run_id AND q.monthly_withdrawal = rec.monthly_withdrawal
                               AND q.horizon_months = rec.horizon_months AND q.qqq_weight = 1
LEFT JOIN mc_horizon_summary sp ON sp.run_id = rec.run_id AND sp.monthly_withdrawal = rec.monthly_withdrawal
                               AND sp.horizon_months = rec.horizon_months AND sp.qqq_weight = 0
WHERE rec.run_id = latest_run_id('monte_carlo');

-- The same plans, one row per sleeve: a stacked $ bar per risk profile in Tableau.
CREATE OR REPLACE VIEW tv_horizon_recommendation_long AS
SELECT r.risk_profile, r.profile_id, r.horizon_months, r.horizon_label,
       r.monthly_withdrawal, r.cashflow_label, s.sleeve, s.sort_order, s.weight, s.dollars
FROM tv_horizon_recommendation r
CROSS JOIN LATERAL (VALUES ('QQQ', 1, r.qqq_weight, r.qqq_dollars),
                           ('SPY', 2, r.spy_weight, r.spy_dollars),
                           ('T-bills', 3, r.tbill_weight, r.tbill_dollars)) AS s(sleeve, sort_order, weight, dollars);

-- -------------------------------------------------- read-only Tableau login --
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tableau_reader') THEN
        EXECUTE 'GRANT USAGE ON SCHEMA public TO tableau_reader';
        EXECUTE 'GRANT SELECT ON ALL TABLES IN SCHEMA public TO tableau_reader';
        EXECUTE 'GRANT EXECUTE ON FUNCTION latest_run_id(TEXT) TO tableau_reader';
    END IF;
END
$$;
