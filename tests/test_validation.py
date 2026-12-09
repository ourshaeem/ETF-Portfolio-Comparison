import numpy as np
import pandas as pd
import pytest
import pandas_market_calendars as mcal

from etf_pipeline.analytics import cashflow as cf, monte_carlo as mc
from etf_pipeline.validation import (
    ValidationConfig, interval_score, overlap_block_length, require_complete_sessions,
    snapshot, snapshot_hash, summarize, validate_panel, walk_forward,
)


def panel(n=320):
    rng = np.random.default_rng(17)
    returns = rng.multivariate_normal([0.0002, 0.0003], [[0.0001, 0.00008], [0.00008, 0.0002]], n - 1)
    values = 100 * np.exp(np.vstack([np.zeros(2), returns.cumsum(axis=0)]))
    dates = mcal.get_calendar("NYSE").valid_days("2010-01-04", "2012-12-31").tz_localize(None)[:n]
    return pd.DataFrame(values, index=dates, columns=["SPY", "QQQ"])


def config(**kwargs):
    return ValidationConfig(**{"horizons": (1, 2), "weights": (0.5,), "withdrawals": (0.0,),
        "min_train_sessions": 63, "n_paths": 100, "bootstrap_samples": 100, **kwargs})


def test_future_prices_cannot_change_an_earlier_forecast():
    prices = panel()
    cfg = config()
    original = walk_forward(prices, cfg)
    first_origin = original.origin_session.min()
    changed = prices.copy()
    changed.iloc[first_origin + 1:] *= np.exp(np.arange(1, len(prices) - first_origin)[:, None] * np.array([0.01, -0.01]))
    perturbed = walk_forward(changed, cfg)
    a = original.loc[original.origin_session == first_origin]
    b = perturbed.loc[perturbed.origin_session == first_origin]
    columns = ["predicted_loss", "wealth_p05", "wealth_p50", "wealth_p95", "baseline_loss"]
    np.testing.assert_array_equal(a[columns].to_numpy(), b[columns].to_numpy())
    assert not np.allclose(a.actual_wealth, b.actual_wealth)
    assert (original.training_end <= original.origin_date).all()
    assert (original.origin_date < original.target_date).all()


def test_predictions_reuse_the_production_model_and_cashflow_definitions():
    prices = panel()
    cfg = config(withdrawals=(500.0,))
    results = walk_forward(prices, cfg)
    first = results.iloc[0]
    origin = int(first.origin_session)
    cal = mc.calibrate(np.log(prices.iloc[:origin + 1]).diff().dropna())
    returns = mc.simulate_asset_returns(cal, cfg.n_paths, max(cfg.horizons) * 21, int(first.simulation_seed))
    paths = cf.simulate_cashflows(cf.portfolio_returns(returns, 0.5), cfg.initial, 500.0)
    expected = cf.horizon_metrics(paths, cfg.initial, 500.0, cfg.floor, cfg.horizons)[0]
    assert first.predicted_loss == expected["prob_loss"]
    assert first.wealth_p05 == expected["wealth_p05"]
    assert first.wealth_p95 == expected["wealth_p95"]


def test_cash_withdrawn_is_not_misclassified_as_an_investment_loss():
    prices = panel()
    cfg = config(horizons=(3,), withdrawals=(0.0, 500.0, -500.0, 20000.0))
    first_origin = walk_forward(prices, cfg).origin_session.min()
    prices.iloc[first_origin + 1:] = prices.iloc[first_origin].to_numpy()
    results = walk_forward(prices, cfg)
    at = results.loc[results.origin_session == first_origin].set_index("monthly_withdrawal")
    assert at.loc[500.0, "actual_balance"] == pytest.approx(48500)
    assert at.loc[500.0, "actual_wealth"] == pytest.approx(50000)
    assert at.loc[-500.0, "actual_wealth"] == pytest.approx(51500)
    assert (at.actual_loss == 0).all()
    assert at.loc[20000.0, "actual_depleted"] == 1
    assert at.loc[20000.0, "actual_wealth"] == pytest.approx(50000)


def test_baseline_uses_only_already_matured_outcomes():
    result = walk_forward(panel(), config())
    for _, group in result.groupby(["horizon_months", "qqq_weight", "monthly_withdrawal"]):
        for row in group.itertuples():
            eligible = group.loc[group.target_session <= row.origin_session]
            assert row.baseline_observations == len(eligible)
            assert row.baseline_loss == pytest.approx((eligible.actual_loss.sum() + 1) / (len(eligible) + 2))
            if len(eligible):
                assert row.baseline_last_target <= row.origin_date


def test_only_mature_outcomes_are_scored_and_longer_horizons_have_fewer_cases():
    result = walk_forward(panel(), config(horizons=(1, 6)))
    assert (result.target_session < 320).all()
    counts = result.groupby("horizon_months").size()
    assert counts.loc[1] > counts.loc[6]
    with pytest.raises(ValueError, match="No mature forecasts"):
        walk_forward(panel(80), config(horizons=(12,)))


def score_fixture(n=100, months=3):
    actual = np.tile([0, 1], int(np.ceil(n / 2)))[:n]
    return pd.DataFrame({"horizon_months": months, "qqq_weight": 0.5, "monthly_withdrawal": 0.0,
        "origin_session": np.arange(n) * 21, "target_session": np.arange(n) * 21 + months * 21,
        "origin_date": pd.date_range("2000-01-01", periods=n, freq="MS").strftime("%Y-%m-%d"),
        "covered_90": np.r_[np.zeros(n // 10), np.ones(n - n // 10)], "below_p05": np.r_[np.ones(n // 10), np.zeros(n - n // 10)],
        "above_p95": 0, "actual_loss": actual, "predicted_loss": 0.5, "brier_loss": 0.25,
        "baseline_brier": 0.25, "interval_score_90": 10000, "predicted_floor": 0, "actual_floor": 0,
        "predicted_depleted": 0, "actual_depleted": 0})


def test_overlap_blocks_and_long_horizon_uncertainty_are_not_iid():
    group = score_fixture(100, 60)
    assert overlap_block_length(group) == 60
    summary, _ = summarize(group, config())
    assert summary.iloc[0].n_nonoverlapping == 2
    assert pd.isna(summary.iloc[0].coverage_90_ci_low)
    assert "withheld" in summary.iloc[0].uncertainty_note
    summary, bins = summarize(score_fixture(), config())
    assert summary.iloc[0].block_length_origins == 3
    assert summary.iloc[0].coverage_90 == pytest.approx(0.9)
    assert summary.iloc[0].brier_loss == 0.25
    assert summary.iloc[0].brier_skill == 0
    assert 0 <= summary.iloc[0].coverage_90_ci_low <= summary.iloc[0].coverage_90_ci_high <= 1
    assert bins.n_forecasts.sum() == 100


def test_interval_score_penalizes_width_and_misses():
    assert interval_score(100, 90, 110) == 20
    assert interval_score(80, 90, 110) == 220
    assert interval_score(120, 90, 110) == 220


def test_missing_sessions_and_invalid_prices_are_not_filled_or_compressed():
    prices = panel()
    with pytest.raises(ValueError, match="missing"):
        require_complete_sessions(prices.drop(prices.index[10]), prices.index)
    with pytest.raises(ValueError, match="missing"):
        walk_forward(prices.drop(prices.index[10]), config())
    prices.iloc[10, 0] = np.nan
    with pytest.raises(ValueError, match="finite positive"):
        validate_panel(prices)
    with pytest.raises(ValueError, match="unique"):
        validate_panel(pd.concat([panel(), panel().iloc[-1:]]))


def test_input_snapshot_is_replayable_with_stable_identity():
    prices = panel()
    data = snapshot(prices)
    replay = pd.DataFrame(data["values"], index=pd.to_datetime(data["dates"]), columns=data["columns"])
    assert snapshot_hash(data) == snapshot_hash(snapshot(replay))
    pd.testing.assert_frame_equal(prices, replay, check_freq=False)


def test_repeated_runs_have_identical_forecasts():
    a = walk_forward(panel(150), config())
    b = walk_forward(panel(150), config())
    pd.testing.assert_frame_equal(a, b)


def test_sixty_spy_forty_qqq_is_evaluated_with_its_own_weights():
    assert 0.4 in ValidationConfig().weights
    prices = panel(150)
    cfg = config(weights=(0.4, 0.5))
    results = walk_forward(prices, cfg)
    row = results.loc[results.qqq_weight == 0.4].iloc[0]
    train = prices.iloc[:int(row.origin_session) + 1]
    cal = mc.calibrate(np.log(train).diff().dropna())
    returns = mc.simulate_asset_returns(cal, cfg.n_paths, max(cfg.horizons) * 21, int(row.simulation_seed))
    paths = cf.simulate_cashflows(cf.portfolio_returns(returns, 0.4), cfg.initial, 0.0)
    expected = cf.horizon_metrics(paths, cfg.initial, 0.0, cfg.floor, cfg.horizons)[0]
    assert row.wealth_p05 == expected["wealth_p05"]
    assert row.predicted_loss == expected["prob_loss"]
    half = results.loc[(results.qqq_weight == 0.5) & (results.origin_session == row.origin_session)
                       & (results.horizon_months == row.horizon_months)].iloc[0]
    assert row.wealth_p05 != half.wealth_p05
