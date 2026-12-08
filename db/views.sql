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
-- p_period parameter can filter window_label to '3M' / '6M' / '1Y'.
-- Windows overlap (one per trading day), which is standard for rolling-window stats.
CREATE OR REPLACE VIEW tv_hist_window_returns AS
WITH r AS (
    SELECT a.symbol, a.is_core, p.trade_date, p.adj_close,
           LAG(p.adj_close, 63)  OVER w AS adj_3m,
           LAG(p.adj_close, 126) OVER w AS adj_6m,
           LAG(p.adj_close, 252) OVER w AS adj_1y
    FROM price_daily p
    JOIN asset a ON a.asset_id = p.asset_id
    WHERE a.asset_class = 'ETF'
    WINDOW w AS (PARTITION BY p.asset_id ORDER BY p.trade_date)
)
SELECT r.symbol, r.is_core, r.trade_date AS window_end,
       v.window_label, v.window_days, (r.adj_close / v.start_price - 1)::float AS window_return
FROM r
CROSS JOIN LATERAL (VALUES ('3M', 63, r.adj_3m), ('6M', 126, r.adj_6m), ('1Y', 252, r.adj_1y))
    AS v(window_label, window_days, start_price)
WHERE v.start_price IS NOT NULL;

-- Win/loss rate of every historical 3M / 6M / 1Y holding window, per ETF.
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

-- Head-to-head on the same windows: "QQQ beat SPY X% of the time but lost money Y%".
CREATE OR REPLACE VIEW tv_hist_qqq_vs_spy AS
WITH pair AS (
    SELECT q.window_label, q.window_days, q.window_end,
           q.window_return AS qqq_return, s.window_return AS spy_return
    FROM tv_hist_window_returns q
    JOIN tv_hist_window_returns s
      ON s.window_end = q.window_end AND s.window_label = q.window_label AND s.symbol = 'SPY'
    WHERE q.symbol = 'QQQ'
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

-- Months-to-recovery KPI tiles for D1.
CREATE OR REPLACE VIEW tv_hist_recovery_kpi AS
WITH e AS (SELECT * FROM tv_hist_drawdown_episodes),
worst AS (
    SELECT DISTINCT ON (symbol) symbol, depth, peak_date, trough_date, recovery_date, months_underwater
    FROM e ORDER BY symbol, depth DESC
),
cur AS (
    SELECT DISTINCT ON (a.symbol) a.symbol, (-f.drawdown)::float AS current_drawdown
    FROM asset_feature_daily f JOIN asset a ON a.asset_id = f.asset_id
    ORDER BY a.symbol, f.trade_date DESC
)
SELECT w.symbol,
       w.depth             AS worst_drawdown,
       w.peak_date         AS worst_peak_date,
       w.trough_date       AS worst_trough_date,
       w.recovery_date     AS worst_recovery_date,
       w.months_underwater AS worst_months_underwater,
       (SELECT max(months_underwater) FROM e WHERE e.symbol = w.symbol) AS max_months_underwater,
       (SELECT count(*) FROM e WHERE e.symbol = w.symbol AND e.depth >= 0.10) AS n_drawdowns_10pct,
       (SELECT round(percentile_cont(0.5) WITHIN GROUP (ORDER BY months_underwater)::numeric, 1)::float
          FROM e WHERE e.symbol = w.symbol AND e.depth >= 0.10 AND e.recovered) AS median_months_underwater_10pct,
       c.current_drawdown
FROM worst w
LEFT JOIN cur c ON c.symbol = w.symbol;

-- -------------------------------- D2: Cash-flow & horizon simulator (new) --
CREATE OR REPLACE VIEW tv_mc_horizon AS
SELECT s.run_id, r.as_of_date,
       s.horizon_months, h.label AS horizon_label, h.trading_days,
       s.monthly_withdrawal::float AS monthly_withdrawal, m.label AS cashflow_label,
       s.qqq_weight::float AS qqq_weight, (1 - s.qqq_weight)::float AS spy_weight,
       to_char(s.qqq_weight * 100, 'FM990') || '% QQQ / ' ||
       to_char((1 - s.qqq_weight) * 100, 'FM990') || '% SPY' AS allocation_label,
       ch.net_cash_in, ch.planned_withdrawals, ch.tbill_wealth,
       s.value_mean, s.value_p05, s.value_p25, s.value_p50, s.value_p75, s.value_p95,
       s.withdrawn_median, s.wealth_mean, s.wealth_p05, s.wealth_p50, s.wealth_p95,
       s.wealth_p50 - ch.tbill_wealth AS median_gain_vs_tbills,
       s.prob_loss, s.prob_below_initial, s.prob_below_floor, s.prob_depleted,
       s.var95_pct, s.median_return_pct,
       c.initial_investment::float AS initial_investment, cc.shortfall_floor::float AS shortfall_floor
FROM mc_horizon_summary s
JOIN mc_cashflow_horizon ch USING (run_id, monthly_withdrawal, horizon_months)
JOIN cf_horizon h           USING (horizon_months)
JOIN cf_mode m              USING (monthly_withdrawal)
JOIN model_run r            USING (run_id)
JOIN mc_run_config c        USING (run_id)
JOIN mc_cashflow_config cc  USING (run_id)
WHERE s.run_id = latest_run_id('monte_carlo');

-- Fan chart that bends down under withdrawals. Filter in Tableau with
-- [Step] <= [p_horizon trading days] and [Monthly Withdrawal] = [p_withdrawal].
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

-- ---------------------------- D3: Personalised allocator by horizon (new) --
CREATE OR REPLACE VIEW tv_horizon_recommendation AS
SELECT rp.name AS risk_profile, rp.max_var95_1y_pct::float AS max_loss_pct,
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
       rec.rationale,
       rec.value_p05, rec.value_p50, rec.value_p95, rec.wealth_mean, rec.wealth_p05, rec.wealth_p50,
       rec.var95_pct, rec.prob_loss, rec.prob_below_floor, rec.prob_depleted
FROM mc_horizon_recommendation rec
JOIN risk_profile rp ON rp.profile_id = rec.profile_id
JOIN cf_horizon h    ON h.horizon_months = rec.horizon_months
JOIN cf_mode m       ON m.monthly_withdrawal = rec.monthly_withdrawal
JOIN mc_run_config c ON c.run_id = rec.run_id
WHERE rec.run_id = latest_run_id('monte_carlo');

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
