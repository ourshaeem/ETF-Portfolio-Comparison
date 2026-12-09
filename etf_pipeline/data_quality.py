"""Exchange-aware price checks. Pure validation; persistence lives in pipeline.py."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone

import numpy as np
import pandas as pd
import pandas_market_calendars as mcal


@dataclass
class MarketWindow:
    sessions: pd.DatetimeIndex
    expected_date: date
    today: date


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


def audit_prices(
    frame: pd.DataFrame, symbol: str, scope: str, window: MarketWindow,
    history_start: str, inception: date | None = None, source: str | None = None,
) -> AssetReport:
    required = {"trade_date", "open", "high", "low", "close", "adj_close", "volume"}
    missing_columns = sorted(required - set(frame.columns))
    if missing_columns:
        return unavailable(symbol, scope, "Missing required columns: " + ", ".join(missing_columns))
    frame = completed_prices(frame, window)
    report = AssetReport(symbol, scope, len(frame))
    if frame.empty:
        return unavailable(symbol, scope, "No completed daily price rows available")
    dates = pd.to_datetime(frame["trade_date"], errors="coerce", format="mixed").dt.normalize()

    def add(name: str, count: int, severity: str, message: str, samples=None) -> None:
        if count and samples is not None:
            examples = [str(x)[:10] for x in list(samples)[:5]]
            message += " Examples: " + ", ".join(examples)
        report.checks.append(Check(name, severity if count else "passed", int(count), message))

    add("invalid_dates", int(dates.isna().sum()), "failed", "Dates must be valid calendar dates.")
    add("duplicate_dates", int(dates.dropna().duplicated().sum()), "failed", "Extra rows for the same asset and date.", dates[dates.duplicated() & dates.notna()])
    future = dates > pd.Timestamp(window.today)
    add("future_dates", int(future.sum()), "failed", "Price dates cannot be in the future.", dates[future])
    non_session = dates.notna() & ~future & ~dates.isin(window.sessions)
    add("non_session_dates", int(non_session.sum()), "warning" if symbol.startswith("^") else "failed",
        "Index observations outside the equity calendar; review calendar differences." if symbol.startswith("^")
        else "ETF prices must fall on US equity trading sessions.", dates[non_session])

    values = frame[["open", "high", "low", "close", "adj_close"]].apply(pd.to_numeric, errors="coerce")
    invalid = (~np.isfinite(values) | (values <= 0)).any(axis=1)
    add("invalid_prices", int(invalid.sum()), "failed", "OHLC and adjusted close must be finite positive numbers.", dates[invalid])
    inconsistent = ~invalid & ((values.high < values[["open", "low", "close"]].max(axis=1) - 0.0001)
                              | (values.low > values[["open", "high", "close"]].min(axis=1) + 0.0001))
    add("inconsistent_ohlc", int(inconsistent.sum()), "failed", "High/low must contain the open and close (0.0001 rounding tolerance).", dates[inconsistent])
    volume = pd.to_numeric(frame["volume"], errors="coerce")
    invalid_volume = ~np.isfinite(volume) | (volume < 0) | (volume % 1 != 0)
    add("invalid_volume", int(invalid_volume.sum()), "failed", "Volume must be a finite nonnegative integer; zero is allowed for indices.", dates[invalid_volume])

    observed = pd.DatetimeIndex(dates.dropna().unique()).sort_values()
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
    ordered = pd.DataFrame({"date": dates, "price": values.adj_close}).dropna().drop_duplicates("date").sort_values("date")
    changes = ordered.price.pct_change(fill_method=None).abs()
    large = changes > 0.20
    add("large_moves", int(large.sum()), "warning", "Adjusted daily move above 20%; review only, real market events are retained.", ordered.loc[large, "date"])
    if source and "alphavantage" in source:
        add("unadjusted_fallback", 1, "warning", "Alpha Vantage fallback prices are not dividend-adjusted; return comparisons may differ.")
    return report
