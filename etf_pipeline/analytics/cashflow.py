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
HIST_BINS = 40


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


def tbill_paths(initial: float, monthly_withdrawal: float, months: int, rf_annual: float,
                interval: int = DAYS_PER_MONTH) -> CashflowPaths:
    """The same cash-flow plan held 100% in T-bills: one deterministic path."""
    r = np.full((months * interval, 1), rf_annual / TRADING_DAYS)
    return simulate_cashflows(r, initial, monthly_withdrawal, interval)


def tbill_wealth(initial: float, monthly_withdrawal: float, months: int, rf_annual: float,
                 interval: int = DAYS_PER_MONTH) -> float:
    """Total wealth (balance + cash withdrawn) of the same cash-flow plan held 100% in T-bills."""
    p = tbill_paths(initial, monthly_withdrawal, months, rf_annual, interval)
    return float(p.balance[-1, 0] + p.withdrawn[-1, 0])


def first_month_below(balance: np.ndarray, level: float) -> int | None:
    """First month-end at which a single path's balance is below `level` (None if never)."""
    hit = np.flatnonzero(balance < level)
    return int(hit[0]) if hit.size else None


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


def monthly_curves(paths: CashflowPaths, initial: float, monthly_withdrawal: float, floor: float) -> pd.DataFrame:
    """Month-by-month share of paths that are underwater (total wealth below net cash in),
    have ever dipped below the safety floor, or have run out of money."""
    months = np.arange(paths.balance.shape[0])
    cash_in = initial + max(-monthly_withdrawal, 0.0) * months
    wealth = paths.balance + paths.withdrawn
    return pd.DataFrame({
        "month": months,
        "prob_loss": (wealth < cash_in[:, None]).mean(axis=1),
        "prob_below_floor": (paths.running_min < floor).mean(axis=1),
        "prob_depleted": (paths.balance <= 0.0).mean(axis=1),
    })


def histogram_edges(samples: list[np.ndarray], n_bins: int = HIST_BINS) -> np.ndarray:
    """Bin edges shared by every allocation at one (horizon, cash-flow mode), so moving the
    QQQ slider moves the bars instead of rescaling the axis. Each mode gets its own edges:
    $1,000/month withdrawals and untouched money end up in very different ranges. Covers the
    0.5th-99.5th percentiles of all samples, rounded out to $1k; the end bins are open-ended."""
    lo = min(float(np.quantile(x, 0.005)) for x in samples)
    hi = max(float(np.quantile(x, 0.995)) for x in samples)
    lo = max(0.0, np.floor(lo / 1000) * 1000)
    hi = max(np.ceil(hi / 1000) * 1000, lo + 1000)
    return np.linspace(lo, hi, n_bins + 1)


@dataclass
class CashflowGrid:
    summary: pd.DataFrame   # per (qqq_weight, monthly_withdrawal, horizon_months)
    cash: pd.DataFrame      # per (monthly_withdrawal, horizon_months): net cash in, T-bill plan
    fan: pd.DataFrame       # per (qqq_weight, monthly_withdrawal, step)
    monthly: pd.DataFrame   # per (qqq_weight, monthly_withdrawal, month)
    bins: pd.DataFrame      # per (horizon_months, monthly_withdrawal, bin): histogram edges
    hist: pd.DataFrame      # per (horizon_months, bin, qqq_weight, monthly_withdrawal): path counts


def run_cashflow_grid(
    asset_returns: np.ndarray,
    initial: float,
    rf_annual: float,
    weights: list[float],
    withdrawals: tuple[float, ...],
    floor: float,
    fan_stride: int = 5,
    n_bins: int = HIST_BINS,
) -> CashflowGrid:
    """All-equity SPY/QQQ grid x cash-flow modes, measured at every horizon."""
    n_months = asset_returns.shape[0] // DAYS_PER_MONTH
    horizons = [h for h in HORIZON_LABELS if h <= n_months]
    summary, fans, monthly = [], [], []
    balances: dict[tuple, np.ndarray] = {}            # (horizon, weight, mode) -> balances
    for w in weights:
        w = round(w, 3)
        port_r = portfolio_returns(asset_returns, w)
        for wd in withdrawals:
            paths = simulate_cashflows(port_r, initial, wd, fan_stride=fan_stride)
            for row in horizon_metrics(paths, initial, wd, floor, horizons):
                summary.append({"qqq_weight": w, "monthly_withdrawal": wd, **row})
            fans.append(paths.fan.assign(qqq_weight=w, monthly_withdrawal=wd))
            monthly.append(monthly_curves(paths, initial, wd, floor).assign(qqq_weight=w, monthly_withdrawal=wd))
            for h in horizons:
                balances[(h, w, wd)] = paths.balance[h]

    cash = []
    for wd in withdrawals:
        tb = tbill_paths(initial, wd, max(horizons), rf_annual)
        for h in horizons:
            cash.append({
                "monthly_withdrawal": wd, "horizon_months": h,
                "net_cash_in": net_cash_in(initial, wd, h),
                "planned_withdrawals": max(wd, 0.0) * h,
                "tbill_wealth": float(tb.balance[h, 0] + tb.withdrawn[h, 0]),
                "tbill_balance": float(tb.balance[h, 0]),
                # Sustainable = the plan keeps the balance above the floor even risk-free
                "plan_sustainable": bool(tb.running_min[h, 0] >= floor),
            })

    bins, hist = [], []
    for h in horizons:
        for wd in withdrawals:
            keys = [k for k in balances if k[0] == h and k[2] == wd]
            edges = histogram_edges([balances[k] for k in keys], n_bins)
            bins += [{"horizon_months": h, "monthly_withdrawal": wd, "bin": i,
                      "bin_lo": float(edges[i]), "bin_hi": float(edges[i + 1])} for i in range(n_bins)]
            for k in keys:
                counts, _ = np.histogram(np.clip(balances[k], edges[0], edges[-1]), bins=edges)
                hist += [{"horizon_months": h, "monthly_withdrawal": wd, "bin": i, "qqq_weight": k[1],
                          "n_paths": int(c)} for i, c in enumerate(counts)]

    return CashflowGrid(
        summary=pd.DataFrame(summary), cash=pd.DataFrame(cash),
        fan=pd.concat(fans, ignore_index=True), monthly=pd.concat(monthly, ignore_index=True),
        bins=pd.DataFrame(bins), hist=pd.DataFrame(hist),
    )


# ------------------------------------------------------- horizon-aware allocator --
def _plan_grid(equity: np.ndarray, rf_annual: float, fractions, withdrawals, initial: float,
               floor: float, horizons: list[int]) -> pd.DataFrame:
    """Horizon metrics for the tangency mix at each equity fraction (rest in T-bills), plus
    the month by which 1 path in 20 has run out of money (inf if fewer do)."""
    rows = []
    for ef in fractions:
        ef = float(ef)
        port_r = equity if ef >= 1 else ef * equity + np.float32((1 - ef) * rf_annual / TRADING_DAYS)
        for wd in withdrawals:
            paths = simulate_cashflows(port_r, initial, wd)
            empty = paths.balance <= 0.0
            first_empty = np.where(empty.any(axis=0), empty.argmax(axis=0), np.inf)
            empty_p05 = float(np.percentile(first_empty, 5, method="lower"))
            rows += [{"equity_fraction": round(ef, 4), "monthly_withdrawal": wd, **r, "depleted_month_p05": empty_p05}
                     for r in horizon_metrics(paths, initial, wd, floor, horizons)]
    return pd.DataFrame(rows)


def _checks(g: pd.DataFrame, h: int, max_loss_pct: float, max_prob_loss: float, floor_applies: bool) -> pd.DataFrame:
    """Pass/fail of each limit for every equity fraction (index) for a goal `h` months away."""
    at_h = g[g["horizon_months"] == h].set_index("equity_fraction").sort_index()
    first_year = g[g["horizon_months"] == min(h, 12)].set_index("equity_fraction").sort_index()
    eps = 1e-9
    return pd.DataFrame({
        "chance of a loss": at_h["prob_loss"] <= max_prob_loss + eps,
        "bad-year loss": first_year["var95_pct"] <= max_loss_pct + eps,
        "safety floor": (at_h["prob_below_floor"] <= max_prob_loss + eps) if floor_applies else True,
    })


def _best_fraction(checks: pd.DataFrame) -> tuple[float, str | None]:
    """Largest fraction that passes every check, and the check the next fraction fails."""
    ok = checks.all(axis=1)
    best = float(ok[ok].index.max())                  # 0% equity (all T-bills) always passes
    above = checks[checks.index > best]
    if above.empty:
        return best, None
    failed = above.iloc[0]
    return best, next(c for c in checks.columns if not failed[c])


def _mix_text(ef: float, qqq_weight: float) -> str:
    if ef <= 0:
        return "100% T-bills"
    parts = [f"{ef * qqq_weight:.0%} QQQ", f"{ef * (1 - qqq_weight):.0%} SPY"]
    if ef < 1:
        parts.append(f"{1 - ef:.0%} T-bills")
    return " / ".join(parts)


def recommend_by_horizon(
    asset_returns: np.ndarray,
    initial: float,
    rf_annual: float,
    withdrawals: tuple[float, ...],
    floor: float,
    profiles: list[tuple[int, str, float, float]],
    qqq_weight: float,
    step: float = 0.05,
    fine_step: float = 0.01,
    summary: pd.DataFrame | None = None,
) -> pd.DataFrame:
    """Personalised allocator: how much of the $50k to put in stocks vs. T-bills, per goal.

    Same idea as the base allocator (Tobin separation): keep the max-Sharpe SPY/QQQ mix
    (`qqq_weight`) and size a T-bill sleeve. For each horizon x cash flow x risk profile,
    hold the LARGEST equity fraction that passes every check:
      * chance of ANY loss by the goal date          <= profile max_prob_loss
      * 1-in-20 loss over the first year (or by the
        goal date, if sooner)                         <= profile max loss (% of $50k)
      * chance the balance dips below the safety
        floor by the goal date                        <= profile max_prob_loss
    More equity = higher expected wealth, so the largest passing fraction is also the best
    expected outcome. The bad-year check is the same 1-year VaR limit that defines the
    profiles, so the 5-year untouched answer equals the headline recommendation. Short
    goals fail the chance-of-loss check (a 3-month stock position loses money ~40% of the
    time) and lean on T-bills. Withdrawals add sequence-of-returns risk (selling after a
    drop), which the floor check catches. A plan that dips below the floor even in T-bills
    (withdrawing faster than interest can replace) is a spend-down that no mix can keep
    above the floor: the floor check is dropped and the rationale warns, giving the
    trade-off instead (when T-bills run out for sure vs. this mix's odds of lasting).
    0% equity passes every check a plan can pass, so an answer always exists.

    The search runs on a `step` grid, then refines to `fine_step` just above each answer.
    `summary` (the all-equity grid) adds an all-in-QQQ comparison to each rationale.

    profiles: (profile_id, name, max_loss_pct, max_prob_loss).
    """
    n_months = asset_returns.shape[0] // DAYS_PER_MONTH
    horizons = [h for h in HORIZON_LABELS if h <= n_months]
    equity = portfolio_returns(asset_returns, qqq_weight)

    tbill = {wd: tbill_paths(initial, wd, max(horizons), rf_annual) for wd in withdrawals}
    floor_month = {wd: first_month_below(tbill[wd].running_min[:, 0], floor) for wd in withdrawals}
    empty_month = {wd: first_month_below(tbill[wd].balance[:, 0], 0.01) for wd in withdrawals}
    sustainable = {(wd, h): floor_month[wd] is None or floor_month[wd] > h for wd in withdrawals for h in horizons}

    def answers(grid: pd.DataFrame) -> dict:
        out = {}
        for wd, g in grid.groupby("monthly_withdrawal"):
            for h in horizons:
                for pid, _, max_loss, max_p in profiles:
                    out[(wd, h, pid)] = _best_fraction(_checks(g, h, max_loss, max_p, sustainable[(wd, h)]))
        return out

    grid = _plan_grid(equity, rf_annual, np.round(np.arange(0, 1 + 1e-9, step), 4), withdrawals,
                      initial, floor, horizons)
    coarse = answers(grid)
    n_fine = int(round(step / fine_step))
    for wd in withdrawals:
        extra = sorted({round(ef + k * fine_step, 4)
                        for (m, _, _), (ef, _) in coarse.items() if m == wd and ef < 1
                        for k in range(1, n_fine)})
        if extra:
            grid = pd.concat([grid, _plan_grid(equity, rf_annual, extra, (wd,), initial, floor, horizons)],
                             ignore_index=True)
    best = answers(grid)

    all_qqq = (summary[summary["qqq_weight"].round(3) == 1.0].set_index(["monthly_withdrawal", "horizon_months"])
               if summary is not None else None)
    recs = []
    for (wd, h, pid), (ef, binding) in best.items():
        name, max_loss, max_p = next((n, m, p) for i, n, m, p in profiles if i == pid)
        g = grid[(grid["monthly_withdrawal"] == wd) & np.isclose(grid["equity_fraction"], ef)]
        row = g[g["horizon_months"] == h].iloc[0]
        bad_year = float(g[g["horizon_months"] == min(h, 12)]["var95_pct"].iloc[0])
        when = "by then" if h < 12 else "in the first year"
        text = (
            f"{name}, {HORIZON_LABELS[h]} goal, {withdrawal_label(wd).lower()}: {_mix_text(ef, qqq_weight)}. "
            f"Chance of a loss by then {row['prob_loss']:.0%} (limit {max_p:.0%}); "
            f"1-in-20 bad case {when} {max(bad_year, 0):.1f}% of ${initial:,.0f} (limit {max_loss:.0f}%)."
        )
        if wd > 0 and sustainable[(wd, h)]:
            text += (f" Chance the balance dips under ${floor:,.0f} by then {row['prob_below_floor']:.0%} "
                     f"(limit {max_p:.0%}).")
        if binding:
            text += f" More stock would break the {binding} limit."
        if all_qqq is not None and (wd, h) in all_qqq.index and ef < 1:
            q = all_qqq.loc[(wd, h)]
            text += (f" All-in QQQ instead: {q['prob_loss']:.0%} chance of a loss and a 1-in-20 bad case of "
                     f"${max(q['var95_pct'], 0) / 100 * initial:,.0f} lost.")
        if not sustainable[(wd, h)]:
            tb = f"dips under ${floor:,.0f} in month {floor_month[wd]}"
            if empty_month[wd] is not None and empty_month[wd] <= h:
                tb += f" and runs out in month {empty_month[wd]}"
            if row["prob_depleted"] >= 0.005:
                odds = f"the money lasts all {h} months in {1 - row['prob_depleted']:.0%} of paths"
                bad = row["depleted_month_p05"]
                if np.isfinite(bad) and bad <= h:
                    odds += f" but runs out by month {bad:.0f} in a 1-in-20 bad case"
            else:
                odds = f"the balance dips under ${floor:,.0f} by month {h} in {row['prob_below_floor']:.0%} of paths"
            text += (f" Warning: ${wd:,.0f}/month outpaces T-bill interest. Even a risk-free plan {tb}, so no mix "
                     f"can protect the floor; with this one {odds}.")
        recs.append({
            "profile_id": pid, "monthly_withdrawal": wd, "horizon_months": int(h),
            "recommended_qqq_weight": float(qqq_weight), "equity_fraction": ef,
            "binding_check": binding, "bad_year_loss_pct": bad_year, "rationale": text,
            **{k: float(row[k]) for k in (
                "value_p05", "value_p50", "value_p95", "wealth_mean", "wealth_p05", "wealth_p50",
                "var95_pct", "prob_loss", "prob_below_floor", "prob_depleted")},
        })
    return pd.DataFrame(recs)
