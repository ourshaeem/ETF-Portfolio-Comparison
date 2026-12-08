"""Investor simulator: horizons x monthly cash flows on top of the Monte Carlo engine.

The base engine (monte_carlo.py) answers "what does $50k become in 5 years if I never
touch it?". This module answers the cash-flow and timing questions a stock chart cannot:

* Short-term parking  - probability of loss at 3M / 6M / 1Y / 3Y / 5Y, vs. T-bills.
* Withdrawals         - $500 or $1,000 taken out every month (every 21 trading days).
                        Selling after a drop locks the loss in: Sequence of Returns Risk.
* Contributions (DCA) - a negative withdrawal, e.g. -500 = add $500 every month.
* Shortfall risk      - share of paths that ever fall below a safety floor, or run out.

It reuses the engine's simulated *asset* returns (common random numbers), so every
allocation, horizon and cash-flow mode is compared on exactly the same market paths.

Conventions
-----------
* Cash flows happen at the close of trading day 21, 42, 63, ... (end of each month).
  Month m's horizon value is the balance *after* that month's withdrawal/contribution.
* A withdrawal can never take the balance below zero; once a path hits $0 it stays
  there ("depleted"), and later withdrawals are simply not paid.
* "Total wealth" = balance + cash actually withdrawn so far. "Net cash in" = initial +
  contributions. A path is a *loss* when total wealth < net cash in, so taking your own
  money out is never counted as a loss, only bad returns are.
"""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .monte_carlo import FAN_PERCENTILES, TRADING_DAYS

DAYS_PER_MONTH = 21                       # 252 / 12
HORIZON_LABELS = {3: "3M", 6: "6M", 12: "1Y", 36: "3Y", 60: "5Y"}


def withdrawal_label(monthly_withdrawal: float) -> str:
    if monthly_withdrawal == 0:
        return "Untouched"
    if monthly_withdrawal > 0:
        return f"Withdraw ${monthly_withdrawal:,.0f}/mo"
    return f"Add ${-monthly_withdrawal:,.0f}/mo"


@dataclass
class CashflowPaths:
    """Month-end state of every path for one (allocation, cash-flow mode)."""
    balance: np.ndarray        # (n_months + 1, n_paths) balance after each month's cash flow
    withdrawn: np.ndarray      # (n_months + 1, n_paths) cumulative cash actually withdrawn
    running_min: np.ndarray    # (n_months + 1, n_paths) lowest balance seen so far (daily)
    fan: pd.DataFrame | None   # percentiles every `fan_stride` trading days, or None


def simulate_cashflows(
    port_returns: np.ndarray,
    initial: float,
    monthly_withdrawal: float,
    interval: int = DAYS_PER_MONTH,
    fan_stride: int | None = None,
) -> CashflowPaths:
    """Roll balances forward month by month, applying the cash flow at each month-end.

    port_returns: daily simple portfolio returns, shape (n_steps, n_paths).
    monthly_withdrawal: > 0 withdraws, < 0 contributes, 0 = untouched.
    """
    n_steps, n_paths = port_returns.shape
    n_months = n_steps // interval
    bal = np.full(n_paths, initial, dtype=np.float64)
    out_bal = np.empty((n_months + 1, n_paths))
    out_wd = np.zeros((n_months + 1, n_paths))
    out_min = np.empty((n_months + 1, n_paths))
    out_bal[0] = out_min[0] = bal
    run_min = bal.copy()
    withdrawn = np.zeros(n_paths)

    fan_steps, fan_rows = [], []
    if fan_stride:
        fan_steps.append(0)
        fan_rows.append(bal.copy())

    for m in range(n_months):
        block = port_returns[m * interval:(m + 1) * interval].astype(np.float64)
        daily = bal * np.cumprod(1.0 + block, axis=0)          # (interval, n_paths)
        end = daily[-1].copy()
        if monthly_withdrawal > 0:
            taken = np.minimum(monthly_withdrawal, end)
            end -= taken
            withdrawn = withdrawn + taken
        elif monthly_withdrawal < 0:
            end += -monthly_withdrawal
        daily[-1] = end                                         # month-end shows post-flow value
        run_min = np.minimum(run_min, daily.min(axis=0))
        bal = end
        out_bal[m + 1], out_wd[m + 1], out_min[m + 1] = bal, withdrawn, run_min
        if fan_stride:
            for i in range(interval):
                step = m * interval + i + 1
                if step % fan_stride == 0 or i == interval - 1:
                    fan_steps.append(step)
                    fan_rows.append(daily[i])

    fan = None
    if fan_stride:
        vals = np.vstack(fan_rows)                              # (n_fan_steps, n_paths)
        pct = np.percentile(vals, FAN_PERCENTILES, axis=1)
        fan = pd.DataFrame({
            "step": fan_steps,
            **{f"p{p:02d}": pct[i] for i, p in enumerate(FAN_PERCENTILES)},
            "mean": vals.mean(axis=1),
        }).drop_duplicates("step")
    return CashflowPaths(out_bal, out_wd, out_min, fan)


def net_cash_in(initial: float, monthly_withdrawal: float, months: int) -> float:
    """Initial investment plus contributions made by month `months`."""
    return initial + max(-monthly_withdrawal, 0.0) * months


def tbill_wealth(initial: float, monthly_withdrawal: float, months: int, rf_annual: float,
                 interval: int = DAYS_PER_MONTH) -> float:
    """Total wealth (balance + cash withdrawn) of the same cash-flow plan held 100% in T-bills."""
    r = np.full((months * interval, 1), rf_annual / TRADING_DAYS)
    p = simulate_cashflows(r, initial, monthly_withdrawal, interval)
    return float(p.balance[-1, 0] + p.withdrawn[-1, 0])


def horizon_metrics(paths: CashflowPaths, initial: float, monthly_withdrawal: float,
                    floor: float, horizons=tuple(HORIZON_LABELS)) -> list[dict]:
    """Risk metrics at each horizon (months) for one allocation and cash-flow mode."""
    rows = []
    for h in horizons:
        if h >= paths.balance.shape[0]:
            continue
        bal, wd = paths.balance[h], paths.withdrawn[h]
        wealth = bal + wd
        cash_in = net_cash_in(initial, monthly_withdrawal, h)
        q = np.quantile(bal, [0.05, 0.25, 0.5, 0.75, 0.95])
        w05, w50, w95 = np.quantile(wealth, [0.05, 0.5, 0.95])
        rows.append({
            "horizon_months": h,
            "value_mean": float(bal.mean()),
            "value_p05": float(q[0]), "value_p25": float(q[1]), "value_p50": float(q[2]),
            "value_p75": float(q[3]), "value_p95": float(q[4]),
            "withdrawn_median": float(np.median(wd)),
            "wealth_mean": float(wealth.mean()),
            "wealth_p05": float(w05), "wealth_p50": float(w50), "wealth_p95": float(w95),
            "prob_loss": float((wealth < cash_in).mean()),
            "prob_below_initial": float((bal < initial).mean()),
            "prob_below_floor": float((paths.running_min[h] < floor).mean()),
            "prob_depleted": float((bal <= 0.0).mean()),
            # $ lost in a bad (1-in-20) outcome, % of the initial $50k; negative = still a gain
            "var95_pct": float((cash_in - w05) / initial * 100),
            "median_return_pct": float((w50 / cash_in - 1) * 100),
        })
    return rows


def portfolio_returns(asset_returns: np.ndarray, qqq_weight: float,
                      equity_fraction: float = 1.0, rf_annual: float = 0.0) -> np.ndarray:
    """Daily-rebalanced SPY/QQQ mix, optionally with (1 - equity_fraction) in T-bills."""
    w = np.array([1.0 - qqq_weight, qqq_weight], dtype=np.float32)
    r = asset_returns @ w
    if equity_fraction < 1.0:
        r = equity_fraction * r + np.float32((1 - equity_fraction) * rf_annual / TRADING_DAYS)
    return r


@dataclass
class CashflowResults:
    horizon_summary: pd.DataFrame      # per (qqq_weight, monthly_withdrawal, horizon_months)
    cashflow_horizon: pd.DataFrame     # per (monthly_withdrawal, horizon_months): net cash in, T-bills
    fan: pd.DataFrame                  # per (qqq_weight, monthly_withdrawal, step)
    recommendations: pd.DataFrame      # per (profile, monthly_withdrawal, horizon_months)


def run_cashflow_grid(
    asset_returns: np.ndarray,
    initial: float,
    rf_annual: float,
    weights: list[float],
    withdrawals: tuple[float, ...],
    floor: float,
    fan_stride: int = 5,
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    """All-equity SPY/QQQ grid x cash-flow modes -> (horizon_summary, cashflow_horizon, fan)."""
    n_months = asset_returns.shape[0] // DAYS_PER_MONTH
    horizons = [h for h in HORIZON_LABELS if h <= n_months]
    summary, fans = [], []
    for w in weights:
        port_r = portfolio_returns(asset_returns, w)
        for wd in withdrawals:
            paths = simulate_cashflows(port_r, initial, wd, fan_stride=fan_stride)
            for row in horizon_metrics(paths, initial, wd, floor, horizons):
                summary.append({"qqq_weight": round(w, 3), "monthly_withdrawal": wd, **row})
            fans.append(paths.fan.assign(qqq_weight=round(w, 3), monthly_withdrawal=wd))
    cash = pd.DataFrame([
        {"monthly_withdrawal": wd, "horizon_months": h,
         "net_cash_in": net_cash_in(initial, wd, h),
         "planned_withdrawals": max(wd, 0.0) * h,
         "tbill_wealth": tbill_wealth(initial, wd, h, rf_annual)}
        for wd in withdrawals for h in horizons
    ])
    return pd.DataFrame(summary), cash, pd.concat(fans, ignore_index=True)


def recommend_by_horizon(
    asset_returns: np.ndarray,
    initial: float,
    rf_annual: float,
    withdrawals: tuple[float, ...],
    floor: float,
    profiles: list[tuple[int, str, float, float]],
    qqq_weight: float,
    step: float = 0.05,
) -> pd.DataFrame:
    """Personalised allocator: how much of the $50k to put in stocks vs. T-bills, per goal.

    Same idea as the base allocator (Tobin separation): keep the max-Sharpe SPY/QQQ mix
    (`qqq_weight`) and size a T-bill sleeve. For each horizon x cash-flow x risk profile,
    hold the LARGEST equity fraction (on a `step` grid) that satisfies both limits:
      * chance of ANY loss at the horizon  <= profile max_prob_loss
      * 1-in-20 bad-case loss              <= profile max loss (% of $50k)
    More equity = higher expected wealth, so the largest feasible fraction is also the
    best expected outcome. Short horizons fail the probability test (a 3-month stock
    position loses money ~40% of the time), so they lean on T-bills; long horizons can
    hold much more stock. 100% T-bills never loses money, so an answer always exists.

    profiles: (profile_id, name, max_loss_pct, max_prob_loss).
    """
    n_months = asset_returns.shape[0] // DAYS_PER_MONTH
    horizons = [h for h in HORIZON_LABELS if h <= n_months]
    equity = portfolio_returns(asset_returns, qqq_weight)
    rows = []
    for ef in np.round(np.arange(0, 1 + 1e-9, step), 3):
        port_r = equity if ef == 1 else ef * equity + np.float32((1 - ef) * rf_annual / TRADING_DAYS)
        for wd in withdrawals:
            paths = simulate_cashflows(port_r, initial, wd)
            for row in horizon_metrics(paths, initial, wd, floor, horizons):
                rows.append({"equity_fraction": float(ef), "monthly_withdrawal": wd, **row})
    grid = pd.DataFrame(rows)

    recs = []
    for (wd, h), g in grid.groupby(["monthly_withdrawal", "horizon_months"]):
        for profile_id, name, max_loss_pct, max_prob_loss in profiles:
            ok = g[(g["var95_pct"] <= max_loss_pct) & (g["prob_loss"] <= max_prob_loss)]
            best = ok.sort_values("equity_fraction").iloc[-1]
            ef = best["equity_fraction"]
            mix = (f"{ef * (1 - qqq_weight):.0%} SPY / {ef * qqq_weight:.0%} QQQ / {1 - ef:.0%} T-bills"
                   if ef > 0 else "100% T-bills")
            binding = ("chance of a loss" if ef < 1 and _limit_hit(g, ef, step, "prob_loss", max_prob_loss)
                       else "bad-case loss" if ef < 1 else None)
            rationale = (
                f"{name}, {HORIZON_LABELS[h]} horizon, {withdrawal_label(wd).lower()}: {mix}. "
                f"Chance of any loss {best['prob_loss']:.0%} (limit {max_prob_loss:.0%}); "
                f"1-in-20 bad case {max(best['var95_pct'], 0):.1f}% of ${initial:,.0f} (limit {max_loss_pct:.0f}%)."
            )
            if binding:
                rationale += f" More stock would break the {binding} limit."
            if wd > 0 and best["prob_depleted"] > 0:
                rationale += f" Warning: money runs out in {best['prob_depleted']:.0%} of paths."
            recs.append({
                "profile_id": profile_id, "monthly_withdrawal": wd, "horizon_months": int(h),
                "recommended_qqq_weight": float(qqq_weight), "equity_fraction": float(ef),
                "rationale": rationale,
                **{k: float(best[k]) for k in (
                    "value_p05", "value_p50", "value_p95", "wealth_mean", "wealth_p05", "wealth_p50",
                    "var95_pct", "prob_loss", "prob_below_floor", "prob_depleted")},
            })
    return pd.DataFrame(recs)


def _limit_hit(g: pd.DataFrame, ef: float, step: float, col: str, limit: float) -> bool:
    """Does the next-larger equity fraction break `col`'s limit?"""
    nxt = g[np.isclose(g["equity_fraction"], round(ef + step, 3))]
    return bool(not nxt.empty and nxt[col].iloc[0] > limit)
