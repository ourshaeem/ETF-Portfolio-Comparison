"""AI portfolio analyst: Claude answers investor questions using live pipeline data.

Claude never sees a static dump. It calls tools that query Postgres (latest Monte
Carlo, A/B test, ML forecasts, live quotes) or run a fresh what-if simulation, so
every number in an answer traces back to the current data. Without an
ANTHROPIC_API_KEY, `ask` returns a rule-based summary built from the same queries.
"""
from __future__ import annotations

import json
import logging

import anthropic
from anthropic import beta_tool
from sqlalchemy import text

from .. import db, queries
from ..config import get_settings

log = logging.getLogger(__name__)

SYSTEM_PROMPT = """You are the analyst inside a retail-investor tool that compares two ETFs — \
SPY (S&P 500) and QQQ (Nasdaq-100) — for a $50,000 investment.

A price chart already shows where SPY and QQQ have been. This tool exists to answer what a \
chart can't, so steer answers toward the investor's own situation:
1. Short-term parking: if the money is needed in 3 or 6 months, what is the chance of ending \
with less than you put in, and is that worth it compared with certain T-bill interest?
2. Monthly withdrawals ($500 or $1,000): how much sooner does a bad market drain an all-QQQ \
account than an all-SPY one (sequence-of-returns risk)?
3. Stuck underwater: if you buy at a peak, how long until you are back to even?
4. Monthly contributions ($500 added each month): how does that change the picture?
When the user's horizon or cash flow is unclear and it changes the answer, say which case you \
assumed (or briefly cover the short- and long-horizon cases).

How the numbers are produced (so you can explain them):
- Daily prices since 1999 come from Yahoo Finance; the risk-free rate is the 3-month Treasury \
yield from Alpha Vantage.
- A Monte Carlo engine simulates 10,000 five-year paths per allocation (0% to 100% QQQ in 5% \
steps) with correlated geometric Brownian motion calibrated on the full history. "Sharpe" means \
the median realised 5-year Sharpe across paths; VaR is the 1-year 95% value-at-risk.
- Each risk profile caps 1-year 95% VaR (Conservative 10%, Moderate 20%, Aggressive 30% of \
capital). When no all-equity mix fits, the tool keeps the max-Sharpe mix and adds a T-bill sleeve.
- Sensitivity scenarios re-run the frontier on 5/10/15-year windows, an equal-Sharpe prior, and \
an ML volatility forecast, because expected returns are the least reliable input.
- The A/B test compares 60% SPY / 40% QQQ against 50/50 with paired t-tests and a 1,000-iteration \
block bootstrap.
- The investor simulator reuses the same 10,000 paths at 3, 6, 12, 36 and 60 months, with $0, \
$500 or $1,000 taken out (or $500 added) every 21 trading days. "Loss" means total wealth \
(balance plus cash already taken out) below the cash put in, so withdrawing your own money is \
never counted as a loss. Shortfall risk is the chance the balance ever dips under a $25,000 \
safety floor; "ran out" means the balance hit $0. T-bills are the risk-free benchmark.
- Goal-based plans hold the most stock (in the 90% QQQ / 10% SPY growth mix) that keeps both \
the chance of a loss by the goal date and the 1-in-20 loss over the first year (or the whole \
goal, if shorter) inside the profile's limits (10/20/30% for Conservative/Moderate/Aggressive). \
The rest sits in T-bills, so short goals get mostly T-bills.
- History tools count every start date since 1999: how often a fixed holding window (3 months \
to 10 years) lost money, how often QQQ beat SPY, and how long each fall of 10% or more took to \
recover. The simulation assumes bell-curve returns, so over short holds it is more cautious than \
history; mention both when they differ.

How to answer:
- Call tools for every figure you cite; never invent or recall numbers. If a tool errors, say so.
- Lead with the direct answer, then the two or three numbers that support it, in plain English \
a first-time investor understands. Use dollars on $50,000 where that is clearer than percentages.
- Be candid about uncertainty: historical drift may not repeat, and differences that are not \
statistically significant should be described as such.
- Keep answers under about 250 words. Use short paragraphs or a compact list, no tables.
- This is an educational tool, not personalised financial advice; say so briefly only when the \
user asks what they personally should do."""


def _json(obj) -> str:
    return json.dumps(obj, default=str)


PERIODS = ("3M", "6M", "1Y", "3Y", "5Y", "10Y", "MAX")
WINDOWS = ("3M", "6M", "1Y", "3Y", "5Y", "10Y")
HORIZONS = (3, 6, 12, 36, 60)
FLOWS = (0, 500, 1000, -500)
PROFILES = ("Conservative", "Moderate", "Aggressive")
# Fields an answer needs from the horizon grid; the rest (p25/p75, labels) only bloats the context.
HORIZON_FIELDS = ("horizon_months", "monthly_withdrawal", "qqq_weight", "net_cash_in", "tbill_wealth",
                  "wealth_p05", "wealth_p50", "wealth_p95", "median_gain_vs_tbills", "bad_case_loss",
                  "prob_loss", "prob_below_floor", "prob_depleted", "value_p50", "plan_sustainable")


def _compact(row: dict) -> dict:
    """Whole dollars and 4-decimal shares: the model needs no more precision than that."""
    return {k: (round(v) if abs(v) >= 100 else round(v, 4)) if isinstance(v, float) else v for k, v in row.items()}


def _flow_error(monthly_withdrawal: int) -> str | None:
    if monthly_withdrawal not in FLOWS:
        return _json({"error": "monthly_withdrawal must be 0, 500, 1000 or -500 (adding $500 a month)"})
    return None


def _bad_case_month(rows: list[dict], key: str) -> int | None:
    """First month by which 1 path in 20 has crossed (e.g. dipped under the floor)."""
    return next((r["month"] for r in rows if r["month"] > 0 and r[key] >= 0.05), None)


# ---------------------------------------------------------------------- tools --
@beta_tool
def get_recommendations() -> str:
    """Recommended SPY/QQQ/T-bill split, in % and dollars, for each risk profile
    (Conservative, Moderate, Aggressive), with Sharpe, 1-year VaR, 95th-percentile
    drawdown, and median 5-year outcome of each recommended portfolio."""
    return _json(queries.recommendations())


@beta_tool
def get_allocation_frontier() -> str:
    """Monte Carlo results for every allocation from 0% to 100% QQQ (5% steps):
    expected return, volatility, median Sharpe/Sortino, CAGR, 5th/50th/95th percentile
    5-year value, 1-year VaR, 95th-percentile max drawdown, probability of loss."""
    keep = ["qqq_weight", "exp_return_annual", "vol_annual", "sharpe_median", "sortino_median", "cagr_median",
            "terminal_p05", "terminal_p50", "terminal_p95", "var95_1y", "var95_1y_pct", "mdd_p95",
            "prob_loss_horizon", "risk_free_annual", "calibration_start", "calibration_end", "as_of_date"]
    return _json([{k: row[k] for k in keep} for row in queries.frontier()])


@beta_tool
def get_sensitivity_scenarios() -> str:
    """How the max-Sharpe QQQ weight changes under alternative calibrations
    (full history, last 15/10/5 years, equal-Sharpe prior, ML volatility forecast),
    plus each allocation's worst-case Sharpe regret across scenarios."""
    data = queries.scenarios()
    return _json({"scenarios": data["scenarios"], "regret": data["regret"]})


@beta_tool
def get_ab_test_results() -> str:
    """A/B hypothesis test of Strategy A (60% SPY / 40% QQQ) vs Strategy B (50/50):
    test statistics, p-values, confidence intervals, win rate across rolling 3-year
    windows, and tracking error."""
    return _json(queries.ab_test()["tests"])


@beta_tool
def get_historical_scorecard(period: str) -> str:
    """Historical CAGR, volatility, Sharpe, Sortino, max drawdown and daily VaR for each
    ETF and for the backtested portfolios over a trailing period.

    Args:
        period: One of '3M', '6M', '1Y', '3Y', '5Y', '10Y', 'MAX'.
    """
    period = period.upper()
    if period not in PERIODS:
        return _json({"error": f"period must be one of {', '.join(PERIODS)}"})
    return _json(queries.scorecards(period))


@beta_tool
def simulate_portfolio(qqq_weight: float, equity_fraction: float = 1.0, scenario: str = "base") -> str:
    """Run a fresh 5,000-path, 5-year Monte Carlo for a custom $50,000 portfolio.

    Args:
        qqq_weight: Share of the equity sleeve in QQQ, 0 to 1 (the rest is SPY).
        equity_fraction: Share of the $50,000 invested in SPY/QQQ, 0 to 1 (the rest earns the T-bill rate).
        scenario: Calibration to use: 'base', '15y', '10y', '5y', 'equal_sharpe' or 'ml_vol'.
    """
    if not (0 <= qqq_weight <= 1 and 0 <= equity_fraction <= 1):
        return _json({"error": "qqq_weight and equity_fraction must be between 0 and 1"})
    try:
        result = queries.simulate(qqq_weight, equity_fraction, scenario=scenario)
    except ValueError as exc:
        return _json({"error": str(exc)})
    return _json({"inputs": result["inputs"], "summary": result["summary"]})


@beta_tool
def get_volatility_forecast() -> str:
    """Next-month volatility forecasts for SPY and QQQ from the ML models, and each
    model's out-of-sample accuracy (RMSE, R², QLIKE) from walk-forward validation."""
    data = queries.ml_vol()
    return _json({"forecast": data["forecast"], "metrics": data["metrics"]})


@beta_tool
def get_horizon_risk(monthly_withdrawal: int = 0, horizon_months: int = 0) -> str:
    """Simulated outcomes of $50,000 in an all-stock SPY/QQQ mix over a chosen holding period,
    optionally with money taken out or added every month (10,000 paths each). Per QQQ share:
    chance of ending with less than you put in (prob_loss), median / 1-in-20 / 1-in-20-good total
    wealth (wealth_p50 / wealth_p05 / wealth_p95 = balance plus cash taken out), the certain
    T-bill result (tbill_wealth), median gain over T-bills, 1-in-20 loss vs cash put in
    (bad_case_loss), chance the balance ever dips under $25,000 (prob_below_floor) and chance it
    runs out (prob_depleted). Use for "what if I need the money in 6 months" and withdrawal questions.

    Args:
        monthly_withdrawal: Dollars taken out each month: 0 (untouched), 500, 1000, or -500 (adding $500 a month).
        horizon_months: 3, 6, 12, 36 or 60. Use 0 for all five (then only 0%, 50%, 90% and 100% QQQ are returned).
    """
    if err := _flow_error(monthly_withdrawal):
        return err
    if horizon_months not in (0, *HORIZONS):
        return _json({"error": "horizon_months must be 0, 3, 6, 12, 36 or 60"})
    rows = [r for r in queries.sim_horizons() if r["monthly_withdrawal"] == monthly_withdrawal
            and (r["horizon_months"] == horizon_months or (horizon_months == 0 and r["qqq_weight"] in (0, 0.5, 0.9, 1)))]
    return _json([_compact({k: r[k] for k in HORIZON_FIELDS}) for r in rows])


@beta_tool
def get_drain_timeline(monthly_withdrawal: int, qqq_weight: float = 0.9) -> str:
    """Month-by-month chance that the account is underwater, has dipped under the $25,000 safety
    floor, or has run out, for all-SPY, all-QQQ and one custom mix. Also returns the month by which
    1 path in 20 (a bad market) is under the floor / out of money: the clearest way to show how
    much sooner withdrawals drain a QQQ-heavy account (sequence-of-returns risk).

    Args:
        monthly_withdrawal: Dollars taken out each month: 500 or 1000 (0 or -500 are allowed but rarely drain).
        qqq_weight: QQQ share of the custom mix, 0 to 1 in 0.05 steps (the rest is SPY).
    """
    if err := _flow_error(monthly_withdrawal):
        return err
    w = round(qqq_weight * 20) / 20
    if not 0 <= w <= 1:
        return _json({"error": "qqq_weight must be between 0 and 1"})
    rows = queries.sim_months(monthly_withdrawal, sorted({0.0, 1.0, w}))
    out = {}
    for weight in sorted({0.0, 1.0, w}):
        curve = [r for r in rows if abs(r["qqq_weight"] - weight) < 1e-9]
        out[f"{weight:.0%} QQQ"] = {
            "bad_market_month_under_25k": _bad_case_month(curve, "prob_below_floor"),
            "bad_market_month_ran_out": _bad_case_month(curve, "prob_depleted"),
            "by_month": [{k: r[k] for k in ("month", "prob_loss", "prob_below_floor", "prob_depleted")}
                         for r in curve if r["month"] in (3, 6, 12, 24, 36, 48, 60)],
        }
    return _json({"monthly_withdrawal": monthly_withdrawal, "mixes": out,
                  "note": "null month = fewer than 1 path in 20 crosses within 5 years"})


@beta_tool
def get_goal_plan(horizon_months: int, monthly_withdrawal: int = 0, risk_profile: str = "") -> str:
    """Recommended SPY/QQQ/T-bill split for a specific goal: when the money is needed and what is
    taken out or added each month. Includes the plan's chance of a loss, 1-in-20 outcome, T-bill
    comparison, which limit stopped more stock (binding_check), whether T-bills alone could fund
    the withdrawals (plan_sustainable), the plain-English rationale, and the same goal put
    entirely in QQQ or in SPY (all_qqq_* / all_spy_*).

    Args:
        horizon_months: 3, 6, 12, 36 or 60.
        monthly_withdrawal: 0 (untouched), 500, 1000, or -500 (adding $500 a month).
        risk_profile: 'Conservative', 'Moderate' or 'Aggressive'; empty for all three.
    """
    if err := _flow_error(monthly_withdrawal):
        return err
    if horizon_months not in HORIZONS:
        return _json({"error": "horizon_months must be 3, 6, 12, 36 or 60"})
    profile = risk_profile.strip().title()
    if profile and profile not in PROFILES:
        return _json({"error": "risk_profile must be Conservative, Moderate, Aggressive or empty"})
    return _json([_compact(r) for r in queries.goal_recommendations()
                  if r["horizon_months"] == horizon_months and r["monthly_withdrawal"] == monthly_withdrawal
                  and (not profile or r["risk_profile"] == profile)])


@beta_tool
def get_holding_window_history(window: str = "") -> str:
    """What actually happened since 1999 for every possible start date held untouched for a fixed
    window: how often QQQ beat SPY, how often each ETF lost money, both lost, the median, 1-in-20
    worst and worst-ever return (stats for SPY, QQQ, DIA, IWM, VTI).

    Args:
        window: '3M', '6M', '1Y', '3Y', '5Y' or '10Y'; empty for all six.
    """
    window = window.strip().upper()
    if window and window not in WINDOWS:
        return _json({"error": f"window must be one of {', '.join(WINDOWS)} or empty"})
    data = queries.window_stats()
    keep = lambda r: not window or r["window_label"] == window  # noqa: E731
    return _json({"head_to_head": [r for r in data["head_to_head"] if keep(r)],
                  "stats": [r for r in data["stats"] if keep(r)]})


@beta_tool
def get_recovery_history() -> str:
    """Stuck underwater: for each ETF, the longest time from a peak back to break-even, the deepest
    fall and how long it took to recover, the typical recovery time for falls of 10% or more,
    how many such falls happened since 1999, and how far below its record each sits today. Also
    every SPY and QQQ fall of 20% or more with its peak, bottom and recovery dates."""
    data = queries.recovery()
    big = [e for e in data["episodes"] if e["symbol"] in ("SPY", "QQQ") and e["depth"] >= 0.20]
    return _json({"kpi": data["kpi"], "falls_20pct_plus": big})


@beta_tool
def get_live_quotes() -> str:
    """Latest streamed prices and today's % change for SPY, QQQ and the comparison ETFs."""
    return _json(queries.latest_quotes())


TOOLS = [
    get_recommendations, get_goal_plan, get_horizon_risk, get_drain_timeline, get_holding_window_history,
    get_recovery_history, get_allocation_frontier, get_sensitivity_scenarios, get_ab_test_results,
    get_historical_scorecard, simulate_portfolio, get_volatility_forecast, get_live_quotes,
]


# --------------------------------------------------------------------- answer --
def _fallback_answer(question: str) -> str:
    """Rule-based summary used when no Anthropic API key is configured."""
    recs = queries.recommendations()
    tests = {t["test_name"]: t for t in queries.ab_test()["tests"]}
    lines = ["AI analyst offline (set ANTHROPIC_API_KEY to enable it). Key results from the latest run:"]
    for r in recs:
        lines.append(
            f"- {r['risk_profile']} (max {r['max_var95_1y_pct']:.0f}% 1-yr VaR): "
            f"${r['qqq_dollars']:,.0f} QQQ / ${r['spy_dollars']:,.0f} SPY / ${r['tbill_dollars']:,.0f} T-bills; "
            f"median 5-yr value ${r['terminal_p50']:,.0f}."
        )
    lines += _four_questions()
    boot = tests.get("bootstrap_sharpe_diff")
    if boot:
        verdict = "is" if boot["significant"] else "is not"
        lines.append(
            f"- 60/40 vs 50/50: Sharpe difference {boot['estimate']:+.3f}, bootstrap p = {boot['p_value']:.2f} "
            f"— the difference {verdict} statistically significant."
        )
    return "\n".join(lines)


def _four_questions() -> list[str]:
    """The investor-simulator headlines, for the offline summary. Each is skipped if its data is missing."""
    out = []
    grid = {(r["qqq_weight"], r["monthly_withdrawal"], r["horizon_months"]): r for r in queries.sim_horizons()}
    q3, s3 = grid.get((1.0, 0.0, 3)), grid.get((0.0, 0.0, 3))
    if q3 and s3:
        out.append(
            f"- Parking for 3 months: all-QQQ ends below $50,000 in {q3['prob_loss']:.0%} of simulations "
            f"(all-SPY {s3['prob_loss']:.0%}); T-bills pay a certain ${q3['tbill_wealth'] - q3['net_cash_in']:,.0f}, "
            f"against a 1-in-20 QQQ loss of ${q3['bad_case_loss']:,.0f}.")
    months = queries.sim_months(500, [0.0, 1.0])
    mq = _bad_case_month([r for r in months if r["qqq_weight"] == 1.0], "prob_below_floor")
    ms = _bad_case_month([r for r in months if r["qqq_weight"] == 0.0], "prob_below_floor")
    if mq and ms:
        out.append(f"- Taking $500 a month: in a 1-in-20 bad market all-QQQ is under $25,000 by month {mq}, "
                   f"all-SPY by month {ms}.")
    kpi = {k["symbol"]: k for k in queries.recovery()["kpi"]}
    if "QQQ" in kpi and "SPY" in kpi:
        out.append(f"- Longest wait to break even after a peak: QQQ {kpi['QQQ']['max_months_underwater'] / 12:.1f} years, "
                   f"SPY {kpi['SPY']['max_months_underwater'] / 12:.1f} years.")
    return out


def _log(question: str, answer: str, model: str, usage=None) -> None:
    try:
        with db.transaction() as conn:
            conn.execute(
                text("INSERT INTO ai_interaction (question, answer, model, input_tokens, output_tokens) "
                     "VALUES (:q, :a, :m, :i, :o)"),
                {"q": question, "a": answer, "m": model,
                 "i": getattr(usage, "input_tokens", None), "o": getattr(usage, "output_tokens", None)},
            )
    except Exception:  # noqa: BLE001 - logging must never break an answer
        log.exception("Failed to log AI interaction")


def ask(question: str, history: list[dict] | None = None) -> dict:
    """Answer a question. `history` is prior turns as [{'role': 'user'|'assistant', 'content': str}].

    Prior turns are replayed as text only (no thinking blocks), which keeps every
    request valid under the API's history-editing check.
    """
    s = get_settings()
    if not s.anthropic_api_key:
        answer = _fallback_answer(question)
        _log(question, answer, "rule-based")
        return {"answer": answer, "model": "rule-based", "tools_used": []}

    messages = [
        {"role": m["role"], "content": str(m["content"])}
        for m in (history or [])[-10:]
        if m.get("role") in ("user", "assistant") and m.get("content")
    ]
    messages.append({"role": "user", "content": question})

    client = anthropic.Anthropic(api_key=s.anthropic_api_key)
    runner = client.beta.messages.tool_runner(
        model=s.anthropic_model,
        max_tokens=16000,
        system=SYSTEM_PROMPT,
        tools=TOOLS,
        messages=messages,
        output_config={"effort": "medium"},
        cache_control={"type": "ephemeral"},
        max_iterations=8,
        # Server-side fallback: if a safety classifier declines, the API re-runs the
        # request on an appropriate fallback model within the same call.
        betas=["server-side-fallback-2026-07-01"],
        fallbacks="default",
    )

    tools_used: list[str] = []
    final = None
    try:
        for message in runner:
            final = message
            tools_used += [b.name for b in message.content if b.type == "tool_use"]
    except anthropic.AuthenticationError:
        return {"answer": "The Anthropic API key was rejected. Check ANTHROPIC_API_KEY.", "model": None,
                "tools_used": []}
    except anthropic.RateLimitError:
        return {"answer": "The AI analyst is rate-limited right now — try again in a minute.", "model": None,
                "tools_used": []}
    except anthropic.APIStatusError as exc:
        log.exception("Claude API error")
        return {"answer": f"The AI analyst hit an API error ({exc.status_code}).", "model": None, "tools_used": []}
    except anthropic.APIConnectionError:
        return {"answer": "Could not reach the Claude API — check the network connection.", "model": None,
                "tools_used": []}

    if final is None:
        return {"answer": "No response from the AI analyst.", "model": None, "tools_used": tools_used}
    if final.stop_reason == "refusal":
        answer = "The AI analyst declined to answer this question. Try rephrasing it."
    else:
        answer = "\n\n".join(b.text for b in final.content if b.type == "text").strip()
        if final.stop_reason == "max_tokens":
            answer += "\n\n(Answer truncated.)"
    _log(question, answer, final.model, final.usage)
    return {"answer": answer, "model": final.model, "tools_used": tools_used}
