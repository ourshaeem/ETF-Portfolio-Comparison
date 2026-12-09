from datetime import date, datetime, timezone

import numpy as np
import pandas as pd
import pytest

from etf_pipeline import data_quality as dq


def window(now="2024-07-08T22:00:00+00:00"):
    return dq.market_window("2024-07-01", datetime.fromisoformat(now))


def prices(dates=("2024-07-01", "2024-07-02", "2024-07-03", "2024-07-05", "2024-07-08")):
    return pd.DataFrame({"trade_date": pd.to_datetime(dates), "open": 100.0,
                         "high": 101.0, "low": 99.0, "close": 100.0,
                         "adj_close": 100.0, "volume": 1000})


def audit(frame, **kwargs):
    return dq.audit_prices(frame, "SPY", "download", window(), "2024-07-01",
                           inception=date(1993, 1, 22), **kwargs)


def check(report, name):
    return next(c for c in report.checks if c.name == name)


def test_holiday_and_weekend_are_not_missing_sessions():
    report = audit(prices())
    assert report.status == "passed"
    assert check(report, "missing_sessions").count == 0


@pytest.mark.parametrize("now,expected", [
    ("2024-07-03T17:30:00+00:00", date(2024, 7, 2)),  # early close + grace
    ("2024-07-03T18:01:00+00:00", date(2024, 7, 3)),
    ("2024-07-04T22:00:00+00:00", date(2024, 7, 3)),  # holiday
    ("2024-07-06T22:00:00+00:00", date(2024, 7, 5)),  # Saturday
    ("2024-07-08T15:00:00+00:00", date(2024, 7, 5)),  # Monday morning
])
def test_latest_expected_session_uses_actual_close(now, expected):
    assert window(now).expected_date == expected


def test_exceptional_market_closure_is_not_a_missing_day():
    w = dq.market_window("2001-09-10", datetime(2001, 9, 17, 22, tzinfo=timezone.utc))
    report = dq.audit_prices(prices(("2001-09-10", "2001-09-17")), "SPY", "stored", w,
                             "2001-09-10", inception=date(1993, 1, 22))
    assert check(report, "missing_sessions").count == 0


def test_missing_and_stale_sessions_warn_without_blocking():
    report = audit(prices().drop(index=[1, 4]))
    assert report.status == "warning"
    assert check(report, "missing_sessions").count == 2
    assert check(report, "stale_data").count == 1


def test_coverage_starts_at_inception_not_before_launch():
    report = dq.audit_prices(prices(("2024-07-05", "2024-07-08")), "NEW", "stored", window(),
                             "2024-07-01", inception=date(2024, 7, 5))
    assert report.status == "passed"
    assert report.coverage_start == date(2024, 7, 5)


def test_unknown_inception_discloses_leading_coverage_limit():
    report = dq.audit_prices(prices(), "SPY", "stored", window(), "1999-03-10")
    assert check(report, "inception_unknown").status == "warning"
    assert check(report, "missing_sessions").count == 0


def test_duplicates_are_reported_before_cleaning_can_remove_them():
    report = audit(pd.concat([prices(), prices().iloc[:1]], ignore_index=True))
    assert report.status == "failed"
    assert check(report, "duplicate_dates").count == 1


@pytest.mark.parametrize("column,value,check_name", [
    ("close", 0, "invalid_prices"), ("adj_close", -1, "invalid_prices"),
    ("open", np.inf, "invalid_prices"), ("close", np.nan, "invalid_prices"),
    ("high", 98, "inconsistent_ohlc"), ("low", 102, "inconsistent_ohlc"),
    ("volume", -1, "invalid_volume"), ("volume", np.inf, "invalid_volume"),
])
def test_invalid_inputs_block(column, value, check_name):
    frame = prices().astype({column: float})
    frame.loc[0, column] = value
    report = audit(frame)
    assert report.status == "failed"
    assert check(report, check_name).count == 1


def test_large_adjusted_move_warns_and_retains_rows():
    frame = prices()
    frame.loc[4, "adj_close"] = 130
    report = audit(frame)
    assert report.status == "warning"
    assert check(report, "large_moves").count == 1
    assert report.row_count == len(frame)


def test_partial_session_is_excluded_from_daily_checks_and_loading():
    w = window("2024-07-08T15:00:00+00:00")
    frame = prices()
    frame.loc[4, "close"] = 0  # still-forming bar is not final data
    report = dq.audit_prices(frame, "SPY", "download", w, "2024-07-01", date(1993, 1, 22))
    assert report.status == "passed"
    assert report.latest_date == date(2024, 7, 5)
    assert len(dq.completed_prices(frame, w)) == 4


def test_future_and_weekend_rows_block():
    report = audit(prices(("2024-07-06", "2024-07-09")))
    assert report.status == "failed"
    assert check(report, "future_dates").count == 1
    assert check(report, "non_session_dates").count == 1


def test_bad_dates_missing_columns_and_empty_inputs_block():
    frame = prices().astype({"trade_date": object})
    frame.loc[0, "trade_date"] = "not-a-date"
    assert check(audit(frame), "invalid_dates").count == 1
    assert audit(prices().drop(columns="close")).status == "failed"
    assert audit(prices().iloc[:0]).status == "failed"


def test_unadjusted_fallback_warns():
    assert check(audit(prices(), source="alphavantage"), "unadjusted_fallback").status == "warning"


def test_index_calendar_differences_warn_without_claiming_invalid_prices():
    frame = pd.concat([prices(), prices(("2024-07-06",))], ignore_index=True)
    report = dq.audit_prices(frame, "^VIX", "stored", window(), "2024-07-01", date(1990, 1, 1))
    assert report.status == "warning"
    assert check(report, "non_session_dates").count == 1
