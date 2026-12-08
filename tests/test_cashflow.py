import numpy as np
import pandas as pd
import pytest

from etf_pipeline.analytics import cashflow as cf
from etf_pipeline.analytics import monte_carlo as mc

INITIAL = 50_000.0


def flat(months: int, n_paths: int = 3, r: float = 0.0) -> np.ndarray:
    return np.full((months * cf.DAYS_PER_MONTH, n_paths), r, dtype=np.float32)


def test_untouched_flat_market_keeps_balance():
    p = cf.simulate_cashflows(flat(6), INITIAL, 0.0)
    assert np.allclose(p.balance, INITIAL)
    assert np.allclose(p.withdrawn, 0.0)


def test_withdrawals_reduce_balance_but_are_not_a_loss():
    p = cf.simulate_cashflows(flat(12), INITIAL, 500.0)
    assert p.balance[12] == pytest.approx(np.full(3, INITIAL - 6_000))
    assert p.withdrawn[12] == pytest.approx(np.full(3, 6_000))
    row = {r["horizon_months"]: r for r in cf.horizon_metrics(p, INITIAL, 500.0, 25_000.0)}[12]
    assert row["prob_loss"] == 0.0            # balance + cash taken out == what you put in
    assert row["prob_below_initial"] == 1.0   # ...but the account itself is below $50k


def test_depletion_caps_withdrawals_and_stays_at_zero():
    p = cf.simulate_cashflows(flat(12), INITIAL, 20_000.0)
    assert np.allclose(p.balance[3:], 0.0)
    assert np.allclose(p.withdrawn[-1], INITIAL)   # can't take out more than was there
    row = {r["horizon_months"]: r for r in cf.horizon_metrics(p, INITIAL, 20_000.0, 25_000.0)}[6]
    assert row["prob_depleted"] == 1.0 and row["prob_below_floor"] == 1.0


def test_contributions_count_as_cash_in():
    p = cf.simulate_cashflows(flat(6), INITIAL, -500.0)
    assert p.balance[6] == pytest.approx(np.full(3, INITIAL + 3_000))
    assert cf.net_cash_in(INITIAL, -500.0, 6) == INITIAL + 3_000
    row = {r["horizon_months"]: r for r in cf.horizon_metrics(p, INITIAL, -500.0, 25_000.0)}[6]
    assert row["prob_loss"] == 0.0 and row["median_return_pct"] == pytest.approx(0.0, abs=1e-9)


def test_tbill_benchmark_compounds_daily():
    got = cf.tbill_wealth(INITIAL, 0.0, 12, rf_annual=0.04)
    assert got == pytest.approx(INITIAL * (1 + 0.04 / 252) ** 252, rel=1e-6)


def test_sequence_of_returns_risk():
    """Same returns, opposite order: a crash first hurts far more once you withdraw."""
    months = 24
    crash = np.r_[np.full(126, -0.004), np.full(months * 21 - 126, 0.0015)]
    crash_first = crash[:, None].astype(np.float32)
    crash_last = crash[::-1][:, None].copy().astype(np.float32)
    untouched = [cf.simulate_cashflows(r, INITIAL, 0.0).balance[-1, 0] for r in (crash_first, crash_last)]
    assert untouched[0] == pytest.approx(untouched[1], rel=1e-5)     # order doesn't matter untouched
    withdraw = [cf.simulate_cashflows(r, INITIAL, 1_000.0).balance[-1, 0] for r in (crash_first, crash_last)]
    assert withdraw[0] < withdraw[1] - 1_000                          # ...but it does with withdrawals


def test_fan_covers_horizon_and_bends_down_with_withdrawals():
    cal_r = mc.simulate_asset_returns(_cal(), n_paths=2_000, n_steps=12 * 21, seed=0)
    port = cf.portfolio_returns(cal_r, 0.5)
    fan0 = cf.simulate_cashflows(port, INITIAL, 0.0, fan_stride=5).fan
    fan1 = cf.simulate_cashflows(port, INITIAL, 1_000.0, fan_stride=5).fan
    assert fan0["step"].iloc[0] == 0 and fan0["step"].iloc[-1] == 12 * 21
    assert fan0["step"].is_monotonic_increasing and fan0["step"].is_unique
    assert fan1["p50"].iloc[-1] < fan0["p50"].iloc[-1] - 10_000


def test_grid_shapes_and_2nf_split():
    asset_r = mc.simulate_asset_returns(_cal(), n_paths=500, n_steps=60 * 21, seed=1)
    g = cf.run_cashflow_grid(asset_r, INITIAL, 0.04, [0.0, 1.0], (0.0, 500.0), 25_000.0)
    assert len(g.summary) == 2 * 2 * 5         # weights x modes x horizons
    assert len(g.cash) == 2 * 5                # independent of the allocation
    assert set(g.summary["horizon_months"]) == {3, 6, 12, 36, 60}
    assert not g.summary.duplicated(["qqq_weight", "monthly_withdrawal", "horizon_months"]).any()
    assert not g.fan.duplicated(["qqq_weight", "monthly_withdrawal", "step"]).any()
    assert len(g.monthly) == 2 * 2 * 61        # months 0..60
    assert len(g.bins) == 5 * 2 * cf.HIST_BINS  # edges depend on (horizon, mode), not the allocation
    assert len(g.hist) == 5 * cf.HIST_BINS * 2 * 2


def test_monthly_curves_and_histogram_are_consistent():
    asset_r = mc.simulate_asset_returns(_cal(), n_paths=800, n_steps=60 * 21, seed=3)
    g = cf.run_cashflow_grid(asset_r, INITIAL, 0.04, [0.5], (0.0, 1_000.0), 25_000.0)
    m = g.monthly
    assert (m[m["month"] == 0][["prob_loss", "prob_below_floor", "prob_depleted"]] == 0).all().all()
    for _, c in m.groupby("monthly_withdrawal"):
        assert c["prob_below_floor"].is_monotonic_increasing    # "ever below" can only grow
        assert c["prob_depleted"].is_monotonic_increasing       # $0 is absorbing
    # The month-12 curve point equals the 1Y horizon metric
    one_y = g.summary[(g.summary["horizon_months"] == 12) & (g.summary["monthly_withdrawal"] == 1_000.0)]
    curve = m[(m["month"] == 12) & (m["monthly_withdrawal"] == 1_000.0)]
    assert curve["prob_loss"].iloc[0] == pytest.approx(one_y["prob_loss"].iloc[0])
    # Every path lands in exactly one bin, and withdrawals shift the 5Y histogram left
    counts = g.hist.groupby(["horizon_months", "qqq_weight", "monthly_withdrawal"])["n_paths"].sum()
    assert (counts == 800).all()
    h5 = g.hist[g.hist["horizon_months"] == 60].merge(g.bins, on=["horizon_months", "monthly_withdrawal", "bin"])
    h5["mid"] = (h5["bin_lo"] + h5["bin_hi"]) / 2
    mean_bin = h5.groupby("monthly_withdrawal").apply(lambda d: np.average(d["mid"], weights=d["n_paths"]))
    assert mean_bin[1_000.0] < mean_bin[0.0] - 20_000


def test_plan_sustainability_flags_withdrawals_tbills_cannot_fund():
    asset_r = mc.simulate_asset_returns(_cal(), n_paths=200, n_steps=60 * 21, seed=4)
    cash = cf.run_cashflow_grid(asset_r, INITIAL, 0.04, [0.0], (0.0, 500.0, 1_000.0), 25_000.0).cash
    ok = cash.set_index(["monthly_withdrawal", "horizon_months"])["plan_sustainable"]
    assert ok[(0.0, 60)] and ok[(500.0, 60)]   # $30k out of $50k + interest stays above $25k
    assert ok[(1_000.0, 12)] and not ok[(1_000.0, 60)]   # $60k out of $50k cannot


def test_allocator_holds_more_stock_for_longer_goals():
    asset_r = mc.simulate_asset_returns(_cal(), n_paths=4_000, n_steps=60 * 21, seed=2)
    profiles = [(1, "Conservative", 10.0, 0.10), (2, "Moderate", 20.0, 0.20), (3, "Aggressive", 30.0, 0.30)]
    recs = cf.recommend_by_horizon(asset_r, INITIAL, 0.04, (0.0, 1_000.0), 25_000.0, profiles, 0.5)
    assert len(recs) == 2 * 5 * 3
    for _, g in recs[recs["monthly_withdrawal"] == 0].groupby("profile_id"):
        ef = g.sort_values("horizon_months")["equity_fraction"].to_numpy()
        assert ef[0] < ef[-1]                                  # 3M goal holds less stock than 5Y
    # $1,000/mo out of $50k outpaces T-bill interest: a spend-down that the mix can't fix
    spend_down = recs[(recs["monthly_withdrawal"] == 1_000.0) & (recs["horizon_months"] == 60)]
    assert spend_down["rationale"].str.contains("Warning").all()
    three_m = recs[(recs["horizon_months"] == 3) & (recs["monthly_withdrawal"] == 0)]
    assert (three_m["equity_fraction"] < 1).all()              # nobody goes all-in for 3 months
    assert (recs["prob_loss"] <= recs["profile_id"].map({1: 0.10, 2: 0.20, 3: 0.30}) + 1e-12).all()


def test_allocator_five_year_untouched_matches_headline_rule():
    """5Y untouched uses the same 1-year VaR limit as monte_carlo.recommend's T-bill sleeve."""
    cal = _cal()
    asset_r = mc.simulate_asset_returns(cal, n_paths=4_000, n_steps=60 * 21, seed=5)
    recs = cf.recommend_by_horizon(asset_r, INITIAL, 0.04, (0.0,), 25_000.0, [(2, "Moderate", 20.0, 0.20)], 0.85)
    got = recs[recs["horizon_months"] == 60]["equity_fraction"].iloc[0]

    def sim(w, f):
        return mc.simulate_allocation(asset_r, cal, w, INITIAL, 0.04, detail=False, equity_fraction=f).summary

    want, _ = mc.cash_sleeve(sim, 0.85, 20.0)
    assert got == pytest.approx(want, abs=1e-9)        # same 1% grid, same 1-year VaR


def test_withdrawals_never_get_more_stock_than_leaving_the_money_alone():
    asset_r = mc.simulate_asset_returns(_cal(), n_paths=4_000, n_steps=60 * 21, seed=6)
    profiles = [(1, "Conservative", 10.0, 0.10), (2, "Moderate", 20.0, 0.20), (3, "Aggressive", 30.0, 0.30)]
    recs = cf.recommend_by_horizon(asset_r, INITIAL, 0.04, (0.0, 500.0), 25_000.0, profiles, 0.85)
    ef = recs.set_index(["profile_id", "horizon_months", "monthly_withdrawal"])["equity_fraction"]
    for pid, h, _ in ef.index:
        assert ef[(pid, h, 500.0)] <= ef[(pid, h, 0.0)] + 1e-9
    five_y = recs[(recs["horizon_months"] == 60) & (recs["monthly_withdrawal"] == 500.0)]
    assert (five_y["prob_below_floor"] <= five_y["profile_id"].map({1: 0.10, 2: 0.20, 3: 0.30}) + 1e-12).all()
    assert five_y["rationale"].str.contains("dips under").all()


def _cal():
    sd = np.array([0.18, 0.26]) / np.sqrt(252)
    cov = np.array([[1, 0.88], [0.88, 1]]) * np.outer(sd, sd)
    mean_log = np.array([0.10, 0.14]) / 252 - 0.5 * np.diag(cov)
    return mc.GBMCalibration(("SPY", "QQQ"), mean_log, cov,
                             pd.Timestamp("2000-01-01").date(), pd.Timestamp("2020-01-01").date())
