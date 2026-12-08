-- =============================================================================
-- ETF Portfolio Comparison — relational schema (PostgreSQL 16)
--
-- Normalisation: every table is in at least 2NF (most are 3NF).
--   * 1NF — atomic columns only (no arrays/JSON blobs), every table has a PK.
--   * 2NF — in every table with a composite key, each non-key column depends on
--     the WHOLE key. Attributes that depend on only part of a key live in their
--     own table, e.g.:
--       - fund name / expense ratio depend only on the asset   -> asset
--       - holding name depends only on the security            -> security
--       - forward realised vol depends only on (asset, date)   -> asset_feature_daily,
--         not on the ML prediction key (run, asset, model, date)
--       - simulation settings depend only on the run           -> mc_run_config,
--         not on the per-allocation key (run, qqq_weight)
--
-- The script is idempotent: the pipeline applies it on every start.
-- =============================================================================

-- ---------------------------------------------------------------- reference --
CREATE TABLE IF NOT EXISTS data_source (
    source_id   SMALLSERIAL PRIMARY KEY,
    name        TEXT NOT NULL UNIQUE,            -- 'yfinance', 'alphavantage'
    base_url    TEXT
);

CREATE TABLE IF NOT EXISTS asset (
    asset_id        SERIAL PRIMARY KEY,
    symbol          TEXT NOT NULL UNIQUE,         -- 'SPY', 'QQQ', '^VIX'
    name            TEXT,
    asset_class     TEXT NOT NULL DEFAULT 'ETF',  -- 'ETF' | 'INDEX'
    category        TEXT,                         -- 'Large Blend', 'Large Growth'
    fund_family     TEXT,
    expense_ratio   NUMERIC(8, 6),                -- decimal, 0.0945% -> 0.000945
    inception_date  DATE,
    total_assets    NUMERIC(20, 2),
    is_core         BOOLEAN NOT NULL DEFAULT FALSE, -- SPY & QQQ = the question being answered
    updated_at      TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS sector (
    sector_id   SMALLSERIAL PRIMARY KEY,
    sector_key  TEXT NOT NULL UNIQUE,             -- 'technology'
    sector_name TEXT NOT NULL                     -- 'Technology'
);

CREATE TABLE IF NOT EXISTS security (
    security_id SERIAL PRIMARY KEY,
    symbol      TEXT NOT NULL UNIQUE,             -- constituent, e.g. 'NVDA'
    name        TEXT
);

CREATE TABLE IF NOT EXISTS risk_profile (
    profile_id          SMALLSERIAL PRIMARY KEY,
    name                TEXT NOT NULL UNIQUE,     -- 'Conservative'
    max_var95_1y_pct    NUMERIC(5, 2) NOT NULL,   -- max tolerated 1-yr 95% VaR, % of capital
    description         TEXT
);

-- --------------------------------------------------------------- raw / ETL --
CREATE TABLE IF NOT EXISTS price_daily (
    asset_id    INT  NOT NULL REFERENCES asset(asset_id) ON DELETE CASCADE,
    trade_date  DATE NOT NULL,
    open        NUMERIC(14, 4),
    high        NUMERIC(14, 4),
    low         NUMERIC(14, 4),
    close       NUMERIC(14, 4) NOT NULL,
    adj_close   NUMERIC(14, 4) NOT NULL,
    volume      BIGINT,
    source_id   SMALLINT NOT NULL REFERENCES data_source(source_id),
    PRIMARY KEY (asset_id, trade_date)
);

CREATE TABLE IF NOT EXISTS dividend (
    asset_id    INT  NOT NULL REFERENCES asset(asset_id) ON DELETE CASCADE,
    ex_date     DATE NOT NULL,
    amount      NUMERIC(12, 6) NOT NULL,
    PRIMARY KEY (asset_id, ex_date)
);

CREATE TABLE IF NOT EXISTS asset_sector_weight (
    asset_id    INT      NOT NULL REFERENCES asset(asset_id) ON DELETE CASCADE,
    sector_id   SMALLINT NOT NULL REFERENCES sector(sector_id),
    as_of       DATE     NOT NULL,
    weight      NUMERIC(8, 6) NOT NULL,
    PRIMARY KEY (asset_id, sector_id, as_of)
);

CREATE TABLE IF NOT EXISTS asset_holding (
    asset_id    INT  NOT NULL REFERENCES asset(asset_id) ON DELETE CASCADE,
    security_id INT  NOT NULL REFERENCES security(security_id),
    as_of       DATE NOT NULL,
    weight      NUMERIC(8, 6) NOT NULL,
    PRIMARY KEY (asset_id, security_id, as_of)
);

CREATE TABLE IF NOT EXISTS risk_free_rate (
    rate_date   DATE PRIMARY KEY,
    annual_rate NUMERIC(8, 6) NOT NULL,           -- decimal, 4.23% -> 0.0423
    source_id   SMALLINT NOT NULL REFERENCES data_source(source_id)
);

CREATE TABLE IF NOT EXISTS ingestion_log (
    log_id      BIGSERIAL PRIMARY KEY,
    logged_at   TIMESTAMPTZ NOT NULL DEFAULT now(),
    source_id   SMALLINT REFERENCES data_source(source_id),
    dataset     TEXT NOT NULL,                    -- 'prices:SPY', 'risk_free', ...
    rows_loaded INT  NOT NULL DEFAULT 0,
    status      TEXT NOT NULL,                    -- 'ok' | 'fallback' | 'error'
    message     TEXT
);

CREATE TABLE IF NOT EXISTS live_quote (
    asset_id        INT NOT NULL REFERENCES asset(asset_id) ON DELETE CASCADE,
    quote_ts        TIMESTAMPTZ NOT NULL,
    price           NUMERIC(14, 4) NOT NULL,
    previous_close  NUMERIC(14, 4),
    PRIMARY KEY (asset_id, quote_ts)
);

-- Quality snapshots preserve failed downloads even when no price rows are loaded.
CREATE TABLE IF NOT EXISTS data_quality_run (
    quality_run_id BIGSERIAL PRIMARY KEY,
    checked_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    phase TEXT NOT NULL CHECK (phase IN ('download', 'model_input')),
    expected_date DATE NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('passed', 'warning', 'failed'))
);
CREATE TABLE IF NOT EXISTS data_quality_asset (
    quality_run_id BIGINT NOT NULL REFERENCES data_quality_run ON DELETE CASCADE,
    symbol TEXT NOT NULL,
    scope TEXT NOT NULL CHECK (scope IN ('download', 'stored')),
    row_count INT NOT NULL,
    latest_date DATE,
    coverage_start DATE,
    status TEXT NOT NULL CHECK (status IN ('passed', 'warning', 'failed')),
    PRIMARY KEY (quality_run_id, symbol, scope)
);
CREATE TABLE IF NOT EXISTS data_quality_check (
    quality_run_id BIGINT NOT NULL,
    symbol TEXT NOT NULL,
    scope TEXT NOT NULL,
    check_name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('passed', 'warning', 'failed')),
    issue_count INT NOT NULL,
    message TEXT NOT NULL,
    PRIMARY KEY (quality_run_id, symbol, scope, check_name),
    FOREIGN KEY (quality_run_id, symbol, scope)
        REFERENCES data_quality_asset ON DELETE CASCADE
);

-- --------------------------------------------------------- derived features --
CREATE TABLE IF NOT EXISTS asset_feature_daily (
    asset_id                INT  NOT NULL REFERENCES asset(asset_id) ON DELETE CASCADE,
    trade_date              DATE NOT NULL,
    simple_return           DOUBLE PRECISION,
    log_return              DOUBLE PRECISION,
    growth_of_50k           DOUBLE PRECISION,     -- $50k invested at HISTORY_START
    drawdown                DOUBLE PRECISION,     -- vs running peak, <= 0
    rolling_vol_63d         DOUBLE PRECISION,     -- annualised
    rolling_return_252d     DOUBLE PRECISION,
    rolling_sharpe_252d     DOUBLE PRECISION,
    ttm_dividend_yield      DOUBLE PRECISION,
    fwd_realized_vol_21d    DOUBLE PRECISION,     -- target for the ML model
    PRIMARY KEY (asset_id, trade_date)
);

CREATE TABLE IF NOT EXISTS portfolio (
    portfolio_id    SERIAL PRIMARY KEY,
    code            TEXT NOT NULL UNIQUE,          -- 'SPY_60_QQQ_40'
    name            TEXT NOT NULL,
    description     TEXT,
    rebalance_freq  TEXT NOT NULL DEFAULT 'monthly'
);

CREATE TABLE IF NOT EXISTS portfolio_weight (
    portfolio_id    INT NOT NULL REFERENCES portfolio(portfolio_id) ON DELETE CASCADE,
    asset_id        INT NOT NULL REFERENCES asset(asset_id),
    weight          NUMERIC(6, 4) NOT NULL CHECK (weight BETWEEN 0 AND 1),
    PRIMARY KEY (portfolio_id, asset_id)
);

CREATE TABLE IF NOT EXISTS portfolio_daily (
    portfolio_id    INT  NOT NULL REFERENCES portfolio(portfolio_id) ON DELETE CASCADE,
    trade_date      DATE NOT NULL,
    value           DOUBLE PRECISION NOT NULL,
    daily_return    DOUBLE PRECISION,
    drawdown        DOUBLE PRECISION,
    rolling_vol_63d DOUBLE PRECISION,
    PRIMARY KEY (portfolio_id, trade_date)
);

-- Trailing-window scorecards ('1Y','3Y','5Y','10Y','MAX') for assets and portfolios.
CREATE TABLE IF NOT EXISTS asset_period_stat (
    asset_id        INT  NOT NULL REFERENCES asset(asset_id) ON DELETE CASCADE,
    period          TEXT NOT NULL,
    period_start    DATE NOT NULL,
    period_end      DATE NOT NULL,
    total_return    DOUBLE PRECISION,
    cagr            DOUBLE PRECISION,
    vol_annual      DOUBLE PRECISION,
    sharpe          DOUBLE PRECISION,
    sortino         DOUBLE PRECISION,
    max_drawdown    DOUBLE PRECISION,             -- magnitude, positive
    var95_daily     DOUBLE PRECISION,             -- historical, magnitude
    cvar95_daily    DOUBLE PRECISION,
    PRIMARY KEY (asset_id, period)
);

CREATE TABLE IF NOT EXISTS portfolio_period_stat (
    portfolio_id    INT  NOT NULL REFERENCES portfolio(portfolio_id) ON DELETE CASCADE,
    period          TEXT NOT NULL,
    period_start    DATE NOT NULL,
    period_end      DATE NOT NULL,
    total_return    DOUBLE PRECISION,
    cagr            DOUBLE PRECISION,
    vol_annual      DOUBLE PRECISION,
    sharpe          DOUBLE PRECISION,
    sortino         DOUBLE PRECISION,
    max_drawdown    DOUBLE PRECISION,
    var95_daily     DOUBLE PRECISION,
    cvar95_daily    DOUBLE PRECISION,
    PRIMARY KEY (portfolio_id, period)
);

-- ------------------------------------------------------------- model runs --
CREATE TABLE IF NOT EXISTS model_run (
    run_id      SERIAL PRIMARY KEY,
    run_type    TEXT NOT NULL,                    -- 'monte_carlo' | 'ab_test' | 'ml_vol'
    status      TEXT NOT NULL DEFAULT 'running',  -- 'running' | 'success' | 'failed'
    started_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    finished_at TIMESTAMPTZ,
    as_of_date  DATE,                             -- last market date in the data used
    message     TEXT
);
CREATE INDEX IF NOT EXISTS ix_model_run_type ON model_run (run_type, status, run_id DESC);

-- Monte Carlo ---------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mc_run_config (
    run_id              INT PRIMARY KEY REFERENCES model_run(run_id) ON DELETE CASCADE,
    n_paths             INT NOT NULL,
    horizon_years       INT NOT NULL,
    steps_per_year      INT NOT NULL,
    initial_investment  NUMERIC(14, 2) NOT NULL,
    calibration_start   DATE NOT NULL,
    calibration_end     DATE NOT NULL,
    risk_free_annual    DOUBLE PRECISION NOT NULL,
    weight_step         NUMERIC(4, 3) NOT NULL,
    seed                INT NOT NULL
);

CREATE TABLE IF NOT EXISTS mc_asset_param (
    run_id          INT NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    asset_id        INT NOT NULL REFERENCES asset(asset_id),
    mu_annual       DOUBLE PRECISION NOT NULL,    -- arithmetic drift, annualised
    sigma_annual    DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (run_id, asset_id)
);

CREATE TABLE IF NOT EXISTS mc_asset_correlation (
    run_id      INT NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    asset_id_a  INT NOT NULL REFERENCES asset(asset_id),
    asset_id_b  INT NOT NULL REFERENCES asset(asset_id),
    correlation DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (run_id, asset_id_a, asset_id_b)
);

CREATE TABLE IF NOT EXISTS mc_allocation_summary (
    run_id              INT NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    qqq_weight          NUMERIC(4, 3) NOT NULL,
    exp_return_annual   DOUBLE PRECISION,         -- ex-ante arithmetic
    vol_annual          DOUBLE PRECISION,         -- ex-ante
    sharpe_ex_ante      DOUBLE PRECISION,
    sharpe_median       DOUBLE PRECISION,         -- median realised 5-yr Sharpe across paths
    sortino_median      DOUBLE PRECISION,
    cagr_median         DOUBLE PRECISION,
    terminal_mean       DOUBLE PRECISION,
    terminal_p05        DOUBLE PRECISION,
    terminal_p50        DOUBLE PRECISION,
    terminal_p95        DOUBLE PRECISION,
    var95_1y            DOUBLE PRECISION,         -- $ loss not exceeded with 95% conf. after 1 yr
    var95_1y_pct        DOUBLE PRECISION,         -- same, % of initial capital
    cvar95_1y           DOUBLE PRECISION,
    var95_horizon       DOUBLE PRECISION,         -- over the full horizon (can be negative = gain)
    mdd_median          DOUBLE PRECISION,         -- magnitudes, positive numbers
    mdd_p95             DOUBLE PRECISION,         -- 95th-percentile worst drawdown
    prob_loss_horizon   DOUBLE PRECISION,
    PRIMARY KEY (run_id, qqq_weight)
);

-- Sensitivity analysis: the same frontier under alternative calibrations.
-- Scenario-level attributes depend on (run, scenario) only, so they live here and
-- not on the per-allocation rows in mc_scenario_frontier (2NF).
CREATE TABLE IF NOT EXISTS mc_scenario (
    run_id              INT  NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    scenario_code       TEXT NOT NULL,            -- 'full', '15y', 'equal_sharpe', 'ml_vol', ...
    label               TEXT NOT NULL,
    description         TEXT,
    calibration_start   DATE NOT NULL,
    calibration_end     DATE NOT NULL,
    spy_mu              DOUBLE PRECISION NOT NULL,
    spy_sigma           DOUBLE PRECISION NOT NULL,
    qqq_mu              DOUBLE PRECISION NOT NULL,
    qqq_sigma           DOUBLE PRECISION NOT NULL,
    correlation         DOUBLE PRECISION NOT NULL,
    max_sharpe_weight   NUMERIC(4, 3) NOT NULL,   -- unconstrained optimum under this scenario
    PRIMARY KEY (run_id, scenario_code)
);

CREATE TABLE IF NOT EXISTS mc_scenario_frontier (
    run_id              INT  NOT NULL,
    scenario_code       TEXT NOT NULL,
    qqq_weight          NUMERIC(4, 3) NOT NULL,
    exp_return_annual   DOUBLE PRECISION,
    vol_annual          DOUBLE PRECISION,
    sharpe_median       DOUBLE PRECISION,
    cagr_median         DOUBLE PRECISION,
    var95_1y_pct        DOUBLE PRECISION,
    mdd_p95             DOUBLE PRECISION,
    terminal_p50        DOUBLE PRECISION,
    PRIMARY KEY (run_id, scenario_code, qqq_weight),
    FOREIGN KEY (run_id, scenario_code) REFERENCES mc_scenario(run_id, scenario_code) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS mc_fan (
    run_id      INT NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    qqq_weight  NUMERIC(4, 3) NOT NULL,
    step        INT NOT NULL,                     -- trading days from today
    p05         DOUBLE PRECISION NOT NULL,
    p25         DOUBLE PRECISION NOT NULL,
    p50         DOUBLE PRECISION NOT NULL,
    p75         DOUBLE PRECISION NOT NULL,
    p95         DOUBLE PRECISION NOT NULL,
    mean        DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (run_id, qqq_weight, step)
);

CREATE TABLE IF NOT EXISTS mc_terminal (
    run_id          INT NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    qqq_weight      NUMERIC(4, 3) NOT NULL,
    path_id         INT NOT NULL,
    terminal_value  DOUBLE PRECISION NOT NULL,
    value_1y        DOUBLE PRECISION NOT NULL,
    max_drawdown    DOUBLE PRECISION NOT NULL,     -- magnitude, positive
    PRIMARY KEY (run_id, qqq_weight, path_id)
);

CREATE TABLE IF NOT EXISTS mc_sample_path (
    run_id      INT NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    qqq_weight  NUMERIC(4, 3) NOT NULL,
    path_id     INT NOT NULL,
    step        INT NOT NULL,
    value       DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (run_id, qqq_weight, path_id, step)
);

CREATE TABLE IF NOT EXISTS recommendation (
    run_id                  INT      NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    profile_id              SMALLINT NOT NULL REFERENCES risk_profile(profile_id),
    recommended_qqq_weight  NUMERIC(4, 3) NOT NULL,  -- QQQ share of the equity sleeve
    equity_fraction         NUMERIC(4, 3) NOT NULL,  -- share of $50k in SPY/QQQ; rest in T-bills
    within_tolerance        BOOLEAN NOT NULL,
    rationale               TEXT NOT NULL,
    -- metrics of the recommended portfolio itself (incl. any T-bill sleeve), so they
    -- depend on the whole key (run, profile) rather than on the allocation grid
    exp_return_annual       DOUBLE PRECISION,
    vol_annual              DOUBLE PRECISION,
    sharpe_median           DOUBLE PRECISION,
    cagr_median             DOUBLE PRECISION,
    var95_1y                DOUBLE PRECISION,
    var95_1y_pct            DOUBLE PRECISION,
    mdd_p95                 DOUBLE PRECISION,
    terminal_p05            DOUBLE PRECISION,
    terminal_p50            DOUBLE PRECISION,
    terminal_p95            DOUBLE PRECISION,
    PRIMARY KEY (run_id, profile_id)
);

-- Investor simulator: horizons x monthly cash flows ----------------------------
-- Answers the professor's cash-flow & timing questions (short-term parking, monthly
-- withdrawals / Sequence of Returns Risk, contributions). Same 2NF discipline:
--   * horizon / cash-flow labels depend only on their own code -> cf_horizon, cf_mode
--   * run-level settings (floor, interval)                     -> mc_cashflow_config
--   * net cash in and the T-bill benchmark depend on (run, mode, horizon) but NOT on
--     the allocation                                            -> mc_cashflow_horizon
--   * per-allocation risk metrics                               -> mc_horizon_summary
CREATE TABLE IF NOT EXISTS cf_horizon (
    horizon_months  SMALLINT PRIMARY KEY,          -- 3, 6, 12, 36, 60
    label           TEXT NOT NULL UNIQUE,          -- '3M', '6M', '1Y', '3Y', '5Y'
    trading_days    INT  NOT NULL                  -- months x 21
);

CREATE TABLE IF NOT EXISTS cf_mode (
    monthly_withdrawal  NUMERIC(10, 2) PRIMARY KEY, -- $/month out; negative = contribution
    label               TEXT NOT NULL,              -- 'Untouched', 'Withdraw $500/mo', ...
    description         TEXT
);

CREATE TABLE IF NOT EXISTS mc_cashflow_config (
    run_id                  INT PRIMARY KEY REFERENCES model_run(run_id) ON DELETE CASCADE,
    withdrawal_interval_days INT NOT NULL,          -- 21 = monthly
    shortfall_floor         NUMERIC(14, 2) NOT NULL,-- "safety floor" for shortfall risk
    fan_stride_days         INT NOT NULL,
    allocator_step          NUMERIC(4, 3) NOT NULL
);

CREATE TABLE IF NOT EXISTS mc_cashflow_horizon (
    run_id              INT NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    monthly_withdrawal  NUMERIC(10, 2) NOT NULL REFERENCES cf_mode(monthly_withdrawal),
    horizon_months      SMALLINT NOT NULL REFERENCES cf_horizon(horizon_months),
    net_cash_in         DOUBLE PRECISION NOT NULL,  -- $50k + contributions so far
    planned_withdrawals DOUBLE PRECISION NOT NULL,  -- cash you meant to take out by then
    tbill_wealth        DOUBLE PRECISION NOT NULL,  -- same plan, 100% T-bills (risk-free benchmark)
    tbill_balance       DOUBLE PRECISION,           -- balance left in that risk-free plan
    plan_sustainable    BOOLEAN,                    -- risk-free plan stays above the floor
    PRIMARY KEY (run_id, monthly_withdrawal, horizon_months)
);

CREATE TABLE IF NOT EXISTS mc_horizon_summary (
    run_id              INT NOT NULL,
    qqq_weight          NUMERIC(4, 3) NOT NULL,
    monthly_withdrawal  NUMERIC(10, 2) NOT NULL,
    horizon_months      SMALLINT NOT NULL,
    value_mean          DOUBLE PRECISION,           -- balance left in the account
    value_p05           DOUBLE PRECISION,
    value_p25           DOUBLE PRECISION,
    value_p50           DOUBLE PRECISION,
    value_p75           DOUBLE PRECISION,
    value_p95           DOUBLE PRECISION,
    withdrawn_median    DOUBLE PRECISION,           -- cash actually received (less if depleted)
    wealth_mean         DOUBLE PRECISION,           -- balance + cash withdrawn
    wealth_p05          DOUBLE PRECISION,
    wealth_p50          DOUBLE PRECISION,
    wealth_p95          DOUBLE PRECISION,
    prob_loss           DOUBLE PRECISION,           -- P(total wealth < net cash in)
    prob_below_initial  DOUBLE PRECISION,           -- P(balance < $50k)
    prob_below_floor    DOUBLE PRECISION,           -- P(balance ever < floor by this horizon)
    prob_depleted       DOUBLE PRECISION,           -- P(balance = $0)
    var95_pct           DOUBLE PRECISION,           -- 1-in-20 loss, % of $50k (negative = gain)
    median_return_pct   DOUBLE PRECISION,
    PRIMARY KEY (run_id, qqq_weight, monthly_withdrawal, horizon_months),
    FOREIGN KEY (run_id, monthly_withdrawal, horizon_months)
        REFERENCES mc_cashflow_horizon(run_id, monthly_withdrawal, horizon_months) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS mc_cashflow_fan (
    run_id              INT NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    qqq_weight          NUMERIC(4, 3) NOT NULL,
    monthly_withdrawal  NUMERIC(10, 2) NOT NULL REFERENCES cf_mode(monthly_withdrawal),
    step                INT NOT NULL,               -- trading days from today
    p05                 DOUBLE PRECISION NOT NULL,
    p25                 DOUBLE PRECISION NOT NULL,
    p50                 DOUBLE PRECISION NOT NULL,
    p75                 DOUBLE PRECISION NOT NULL,
    p95                 DOUBLE PRECISION NOT NULL,
    mean                DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (run_id, qqq_weight, monthly_withdrawal, step)
);

-- Month-by-month curves: chance of being underwater (below the cash put in), of having
-- dipped under the safety floor, and of having run out. Answers "how long could I be
-- stuck below $50k?" and "how much faster does QQQ drain the account than SPY?".
CREATE TABLE IF NOT EXISTS mc_cashflow_month (
    run_id              INT NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    qqq_weight          NUMERIC(4, 3) NOT NULL,
    monthly_withdrawal  NUMERIC(10, 2) NOT NULL REFERENCES cf_mode(monthly_withdrawal),
    month               SMALLINT NOT NULL,          -- 0 .. 60
    prob_loss           DOUBLE PRECISION NOT NULL,  -- P(total wealth < net cash in) at this month-end
    prob_below_floor    DOUBLE PRECISION NOT NULL,  -- P(balance has ever been < floor)
    prob_depleted       DOUBLE PRECISION NOT NULL,  -- P(balance = $0)
    PRIMARY KEY (run_id, qqq_weight, monthly_withdrawal, month)
);

-- Histogram of the account balance at each horizon. Bin edges are shared by every
-- allocation within a (horizon, cash-flow mode), so they depend on (run, horizon, mode,
-- bin) but not on the allocation, and live in their own table (2NF).
CREATE TABLE IF NOT EXISTS mc_horizon_bin (
    run_id              INT NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    horizon_months      SMALLINT NOT NULL REFERENCES cf_horizon(horizon_months),
    monthly_withdrawal  NUMERIC(10, 2) NOT NULL REFERENCES cf_mode(monthly_withdrawal),
    bin                 SMALLINT NOT NULL,
    bin_lo              DOUBLE PRECISION NOT NULL,  -- first bin also holds anything lower
    bin_hi              DOUBLE PRECISION NOT NULL,  -- last bin also holds anything higher
    PRIMARY KEY (run_id, horizon_months, monthly_withdrawal, bin)
);

CREATE TABLE IF NOT EXISTS mc_horizon_hist (
    run_id              INT NOT NULL,
    horizon_months      SMALLINT NOT NULL,
    monthly_withdrawal  NUMERIC(10, 2) NOT NULL,
    bin                 SMALLINT NOT NULL,
    qqq_weight          NUMERIC(4, 3) NOT NULL,
    n_paths             INT NOT NULL,
    PRIMARY KEY (run_id, horizon_months, monthly_withdrawal, bin, qqq_weight),
    FOREIGN KEY (run_id, horizon_months, monthly_withdrawal, bin)
        REFERENCES mc_horizon_bin(run_id, horizon_months, monthly_withdrawal, bin) ON DELETE CASCADE
);

CREATE TABLE IF NOT EXISTS mc_horizon_recommendation (
    run_id                  INT      NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    profile_id              SMALLINT NOT NULL REFERENCES risk_profile(profile_id),
    monthly_withdrawal      NUMERIC(10, 2) NOT NULL REFERENCES cf_mode(monthly_withdrawal),
    horizon_months          SMALLINT NOT NULL REFERENCES cf_horizon(horizon_months),
    recommended_qqq_weight  NUMERIC(4, 3) NOT NULL, -- QQQ share of the equity sleeve
    equity_fraction         NUMERIC(4, 3) NOT NULL, -- rest in T-bills
    binding_check           TEXT,                   -- limit that stops more stock (NULL = 100% stock)
    bad_year_loss_pct       DOUBLE PRECISION,       -- 1-in-20 loss over min(horizon, 1 year), % of $50k
    rationale               TEXT NOT NULL,
    value_p05               DOUBLE PRECISION,
    value_p50               DOUBLE PRECISION,
    value_p95               DOUBLE PRECISION,
    wealth_mean             DOUBLE PRECISION,
    wealth_p05              DOUBLE PRECISION,
    wealth_p50              DOUBLE PRECISION,
    var95_pct               DOUBLE PRECISION,
    prob_loss               DOUBLE PRECISION,
    prob_below_floor        DOUBLE PRECISION,
    prob_depleted           DOUBLE PRECISION,
    PRIMARY KEY (run_id, profile_id, monthly_withdrawal, horizon_months)
);

-- A/B test ------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ab_experiment (
    run_id                  INT PRIMARY KEY REFERENCES model_run(run_id) ON DELETE CASCADE,
    portfolio_a_id          INT NOT NULL REFERENCES portfolio(portfolio_id),
    portfolio_b_id          INT NOT NULL REFERENCES portfolio(portfolio_id),
    window_days             INT NOT NULL,
    step_days               INT NOT NULL,
    bootstrap_iterations    INT NOT NULL,
    block_length            INT NOT NULL,
    sample_start            DATE NOT NULL,
    sample_end              DATE NOT NULL
);

CREATE TABLE IF NOT EXISTS ab_rolling_window (
    run_id          INT  NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    window_end      DATE NOT NULL,
    window_start    DATE NOT NULL,
    return_a        DOUBLE PRECISION,             -- annualised
    return_b        DOUBLE PRECISION,
    vol_a           DOUBLE PRECISION,
    vol_b           DOUBLE PRECISION,
    sharpe_a        DOUBLE PRECISION,
    sharpe_b        DOUBLE PRECISION,
    mdd_a           DOUBLE PRECISION,
    mdd_b           DOUBLE PRECISION,
    tracking_error  DOUBLE PRECISION,
    PRIMARY KEY (run_id, window_end)
);

CREATE TABLE IF NOT EXISTS ab_test_result (
    run_id      INT  NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    test_name   TEXT NOT NULL,                    -- 'paired_t_rolling_sharpe', ...
    metric      TEXT NOT NULL,
    estimate    DOUBLE PRECISION,                 -- A minus B
    statistic   DOUBLE PRECISION,
    p_value     DOUBLE PRECISION,
    ci_low      DOUBLE PRECISION,
    ci_high     DOUBLE PRECISION,
    n_obs       INT,
    significant BOOLEAN,
    notes       TEXT,
    PRIMARY KEY (run_id, test_name)
);

CREATE TABLE IF NOT EXISTS ab_bootstrap_sample (
    run_id      INT NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    iteration   INT NOT NULL,
    sharpe_diff DOUBLE PRECISION NOT NULL,
    return_diff DOUBLE PRECISION NOT NULL,
    PRIMARY KEY (run_id, iteration)
);

-- ML volatility model ---------------------------------------------------------
CREATE TABLE IF NOT EXISTS ml_model_metric (
    run_id      INT  NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    asset_id    INT  NOT NULL REFERENCES asset(asset_id),
    model_name  TEXT NOT NULL,                    -- 'naive_rv21', 'har_ols', 'gbm_regressor'
    fold        INT  NOT NULL,                    -- walk-forward fold, 0 = pooled out-of-sample
    rmse        DOUBLE PRECISION,
    mae         DOUBLE PRECISION,
    r2          DOUBLE PRECISION,
    qlike       DOUBLE PRECISION,
    n_obs       INT,
    PRIMARY KEY (run_id, asset_id, model_name, fold)
);

CREATE TABLE IF NOT EXISTS ml_vol_prediction (
    run_id          INT  NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    asset_id        INT  NOT NULL REFERENCES asset(asset_id),
    model_name      TEXT NOT NULL,
    trade_date      DATE NOT NULL,
    predicted_vol   DOUBLE PRECISION NOT NULL,     -- out-of-sample, annualised
    PRIMARY KEY (run_id, asset_id, model_name, trade_date)
);

CREATE TABLE IF NOT EXISTS ml_vol_forecast (
    run_id          INT  NOT NULL REFERENCES model_run(run_id) ON DELETE CASCADE,
    asset_id        INT  NOT NULL REFERENCES asset(asset_id),
    model_name      TEXT NOT NULL,
    forecast_vol    DOUBLE PRECISION NOT NULL,     -- next 21 trading days, annualised
    PRIMARY KEY (run_id, asset_id, model_name)
);

-- AI analyst log ----------------------------------------------------------------
CREATE TABLE IF NOT EXISTS ai_interaction (
    interaction_id  BIGSERIAL PRIMARY KEY,
    asked_at        TIMESTAMPTZ NOT NULL DEFAULT now(),
    question        TEXT NOT NULL,
    answer          TEXT NOT NULL,
    model           TEXT NOT NULL,
    input_tokens    INT,
    output_tokens   INT
);

-- ------------------------------------------------------------------- seeds --
INSERT INTO data_source (name, base_url) VALUES
    ('yfinance',     'https://query1.finance.yahoo.com'),
    ('alphavantage', 'https://www.alphavantage.co/query')
ON CONFLICT (name) DO NOTHING;

INSERT INTO risk_profile (name, max_var95_1y_pct, description) VALUES
    ('Conservative', 10, 'Can tolerate at most a 10% one-year loss in a bad (1-in-20) year'),
    ('Moderate',     20, 'Can tolerate at most a 20% one-year loss in a bad (1-in-20) year'),
    ('Aggressive',   30, 'Can tolerate at most a 30% one-year loss in a bad (1-in-20) year')
ON CONFLICT (name) DO NOTHING;

-- Investor simulator: a second tolerance per profile, the chance of ANY loss at the
-- goal date. Short horizons fail it first, which is what pushes a 3-month goal into T-bills.
ALTER TABLE risk_profile ADD COLUMN IF NOT EXISTS max_prob_loss NUMERIC(4, 3);
UPDATE risk_profile SET max_prob_loss = CASE name
        WHEN 'Conservative' THEN 0.10 WHEN 'Moderate' THEN 0.20 WHEN 'Aggressive' THEN 0.30 END
WHERE max_prob_loss IS NULL;

ALTER TABLE mc_cashflow_horizon ADD COLUMN IF NOT EXISTS tbill_balance DOUBLE PRECISION;
ALTER TABLE mc_cashflow_horizon ADD COLUMN IF NOT EXISTS plan_sustainable BOOLEAN;
ALTER TABLE mc_horizon_recommendation ADD COLUMN IF NOT EXISTS binding_check TEXT;
ALTER TABLE mc_horizon_recommendation ADD COLUMN IF NOT EXISTS bad_year_loss_pct DOUBLE PRECISION;

INSERT INTO cf_horizon (horizon_months, label, trading_days) VALUES
    (3, '3M', 63), (6, '6M', 126), (12, '1Y', 252), (36, '3Y', 756), (60, '5Y', 1260)
ON CONFLICT (horizon_months) DO NOTHING;

INSERT INTO cf_mode (monthly_withdrawal, label, description) VALUES
    (0,    'Untouched',          'Invest $50k once and never touch it'),
    (500,  'Withdraw $500/mo',   'Take $500 out every 21 trading days for living expenses'),
    (1000, 'Withdraw $1,000/mo', 'Take $1,000 out every 21 trading days for living expenses'),
    (-500, 'Add $500/mo',        'Dollar-cost averaging: add $500 every 21 trading days')
ON CONFLICT (monthly_withdrawal) DO NOTHING;
