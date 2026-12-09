"""Exchange-aware price checks. Pure validation; persistence lives in pipeline.py."""
from __future__ import annotations

from dataclasses import dataclass, field
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal


@dataclass
class MarketWindow:
    sessions: pd.DatetimeIndex
    expected_date: date
    today: date


_active_window: ContextVar[MarketWindow | None] = ContextVar("quality_window", default=None)


@contextmanager
def use_window(window: MarketWindow):
    """Freeze the same session cutoff for extraction, audits and model readers."""
    token = _active_window.set(window)
    try:
        yield window
    finally:
        _active_window.reset(token)


def current_window(start: str) -> MarketWindow:
    return _active_window.get() or market_window(start)


def market_window(start: str, now: datetime | None = None) -> MarketWindow:
    """NYSE sessions, allowing one hour after the actual close for publication.

    The calendar includes holidays, exceptional closures and early closes. All
    configured ETFs trade on the same US equity session dates. VIX calendar
    differences are warnings: the model aligns the index to ETF session dates.
    """
    instant = pd.Timestamp(now or datetime.now(timezone.utc))
    if instant.tzinfo is None:
        raise ValueError("Data quality checks require a timezone-aware timestamp")
    today = instant.tz_convert("America/New_York").date()
    calendar = mcal.get_calendar("NYSE")
    schedule = calendar.schedule(start_date=min(pd.Timestamp(start).date(), today - timedelta(days=14)), end_date=today)
    completed = schedule.loc[schedule["market_close"] + pd.Timedelta(hours=1) <= instant]
    if completed.empty:
        raise ValueError("No completed market session in quality-check window")
    return MarketWindow(pd.DatetimeIndex(schedule.index).normalize(), completed.index[-1].date(), today)


@dataclass
class Check:
    name: str
    status: str
    count: int
    message: str


@dataclass
class AssetReport:
    symbol: str
    scope: str
    row_count: int
    latest_date: date | None = None
    coverage_start: date | None = None
    checks: list[Check] = field(default_factory=list)

    @property
    def status(self) -> str:
        if any(c.status == "failed" for c in self.checks):
            return "failed"
        return "warning" if any(c.status == "warning" for c in self.checks) else "passed"


def unavailable(symbol: str, scope: str, message: str) -> AssetReport:
    return AssetReport(symbol, scope, 0, checks=[Check("available", "failed", 1, message[:1000])])


def completed_prices(frame: pd.DataFrame, window: MarketWindow) -> pd.DataFrame:
    """Do not load a still-forming daily bar; retain invalid dates for validation."""
    dates = pd.to_datetime(frame["trade_date"], errors="coerce", format="mixed").dt.normalize()
    partial = dates.gt(pd.Timestamp(window.expected_date)) & dates.le(pd.Timestamp(window.today)) & dates.isin(window.sessions)
    return frame.loc[~partial].copy()


def requested_prices(frame: pd.DataFrame, window: MarketWindow, history_start: str) -> pd.DataFrame:
    """Ignore older fallback history, retaining unparseable dates for the audit."""
    dates = pd.to_datetime(frame["trade_date"], errors="coerce", format="mixed").dt.normalize()
    return completed_prices(frame.loc[dates.isna() | dates.ge(pd.Timestamp(history_start))], window)


def row_masks(frame: pd.DataFrame, symbol: str, window: MarketWindow) -> dict[str, pd.Series]:
    """The audit and model/download filtering must agree on unusable rows."""
    dates = pd.to_datetime(frame["trade_date"], errors="coerce", format="mixed").dt.normalize()
    values = frame[["open", "high", "low", "close", "adj_close"]].apply(pd.to_numeric, errors="coerce")
    invalid = (~np.isfinite(values) | (values <= 0)).any(axis=1)
    volume = pd.to_numeric(frame["volume"], errors="coerce")
    return {
        "invalid_dates": dates.isna(),
        "future_dates": dates > pd.Timestamp(window.today),
        "non_session_dates": dates.notna() & dates.le(pd.Timestamp(window.today)) & ~dates.isin(window.sessions) if not symbol.startswith("^") else pd.Series(False, index=frame.index),
        "invalid_prices": invalid,
        "inconsistent_ohlc": ~invalid & ((values.high < values[["open", "low", "close"]].max(axis=1) - 0.0001)
                                       | (values.low > values[["open", "high", "close"]].min(axis=1) + 0.0001)),
        "invalid_volume": ~np.isfinite(volume) | (volume < 0) | (volume % 1 != 0),
    }


def usable_prices(frame: pd.DataFrame, symbol: str, window: MarketWindow, history_start: str) -> pd.DataFrame:
    """Exclude invalid bars from downloads and model reads without repairing prices.

    Historical stored rows remain available for inspection in the database, but
    they are never passed into models. No forward filling or interpolation.
    """
    out = requested_prices(frame, window, history_start).copy()
    masks = row_masks(out, symbol, window)
    bad = pd.concat(masks.values(), axis=1).any(axis=1)
    out = out.loc[~bad].copy()
    out["trade_date"] = pd.to_datetime(out["trade_date"], format="mixed").dt.normalize()
    out = out.loc[out.trade_date.le(pd.Timestamp(window.expected_date))].copy()
    for col in ("open", "high", "low", "close", "adj_close", "volume"):
        out[col] = pd.to_numeric(out[col], errors="coerce")
    return out.drop_duplicates("trade_date", keep="last").sort_values("trade_date")


def audit_prices(
    frame: pd.DataFrame, symbol: str, scope: str, window: MarketWindow,
    history_start: str, inception: date | None = None, source: str | None = None,
) -> AssetReport:
    required = {"trade_date", "open", "high", "low", "close", "adj_close", "volume"}
    missing_columns = sorted(required - set(frame.columns))
    if missing_columns:
        return unavailable(symbol, scope, "Missing required columns: " + ", ".join(missing_columns))
    frame = requested_prices(frame, window, history_start)
    report = AssetReport(symbol, scope, len(frame))
    if frame.empty:
        return unavailable(symbol, scope, "No completed daily price rows available")
    dates = pd.to_datetime(frame["trade_date"], errors="coerce", format="mixed").dt.normalize()
    masks = row_masks(frame, symbol, window)
    completed = window.sessions[window.sessions <= pd.Timestamp(window.expected_date)]
    recent_start = completed[max(0, len(completed) - 21)]

    def add(name: str, count: int, severity: str, message: str, samples=None) -> None:
        if count and samples is not None:
            examples = [str(x)[:10] for x in list(samples)[:5]]
            message += " Examples: " + ", ".join(examples)
        report.checks.append(Check(name, severity if count else "passed", int(count), message))

    def row_issue(name: str, mask: pd.Series, message: str) -> None:
        # Recoverable download defects are recorded before filtering. Stored
        # defects block only in the most recent 21 sessions (unknown dates block).
        recent = mask & (dates.isna() | dates.ge(recent_start))
        severity = "failed" if scope == "stored" and recent.any() else "warning"
        add(name, int(mask.sum()), severity, message, dates[mask])

    row_issue("invalid_dates", masks["invalid_dates"], "Invalid dates are excluded from loading and model inputs.")
    row_issue("duplicate_dates", dates.duplicated() & dates.notna(), "Duplicate dated rows; retain the last valid bar.")
    future = dates > pd.Timestamp(window.today)
    row_issue("future_dates", future, "Future-dated prices are excluded from loading and model inputs.")
    non_session = dates.notna() & ~future & ~dates.isin(window.sessions)
    if symbol.startswith("^"):
        add("non_session_dates", int(non_session.sum()), "warning", "Index observations outside the equity calendar; review calendar differences.", dates[non_session])
    else:
        row_issue("non_session_dates", masks["non_session_dates"], "ETF observations outside the equity calendar are excluded.")

    row_issue("invalid_prices", masks["invalid_prices"], "OHLC and adjusted close must be finite positive numbers; invalid bars are excluded.")
    row_issue("inconsistent_ohlc", masks["inconsistent_ohlc"], "High/low must contain open and close (0.0001 tolerance); invalid bars are excluded.")
    row_issue("invalid_volume", masks["invalid_volume"], "Volume must be a finite nonnegative integer; invalid bars are excluded.")

    usable = usable_prices(frame, symbol, window, history_start)
    add("usable_rows", int(usable.empty), "failed", "No usable completed price rows remain." if usable.empty else f"{len(usable)} usable completed rows remain after filtering.")
    observed = pd.DatetimeIndex(usable.trade_date.unique()).sort_values()
    observed = observed[observed <= pd.Timestamp(window.expected_date)]
    if len(observed):
        report.latest_date = observed[-1].date()
        start = max(pd.Timestamp(history_start).date(), inception or observed[0].date())
        report.coverage_start = start
        expected = window.sessions[(window.sessions >= pd.Timestamp(start)) & (window.sessions <= pd.Timestamp(window.expected_date))]
        missing = expected.difference(observed)
        add("missing_sessions", len(missing), "warning", "Expected completed trading sessions without a row.", missing)
        add("stale_data", int(report.latest_date < window.expected_date), "warning",
            f"Latest completed row: {report.latest_date}; expected through {window.expected_date}.")
        add("inception_unknown", int(inception is None), "warning",
            "Inception metadata unavailable: leading coverage is checked only from the first observed row, not before it.")
    else:
        add("available", 1, "failed", "No dated prices on or before the latest completed session.")

    # Use adjusted close to avoid flagging splits/dividend adjustments as crashes.
    ordered = pd.DataFrame({"date": usable.trade_date, "price": usable.adj_close})
    changes = ordered.price.pct_change(fill_method=None).abs()
    large = changes > 0.20 if not symbol.startswith("^") else pd.Series(False, index=ordered.index)
    add("large_moves", int(large.sum()), "warning",
        "ETF-only large-move check is not applied to volatility indices." if symbol.startswith("^")
        else "Adjusted daily move above 20%; review only, real market events are retained.", ordered.loc[large, "date"])
    if source and "alphavantage" in source:
        add("unadjusted_fallback", 1, "warning", "Alpha Vantage fallback prices are not dividend-adjusted; return comparisons may differ.")
    return report
