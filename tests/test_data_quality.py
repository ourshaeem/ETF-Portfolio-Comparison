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


def audit(frame, scope="download", **kwargs):
    return dq.audit_prices(frame, "SPY", scope, window(), "2024-07-01",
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
    assert report.status == "warning"
    assert check(report, "duplicate_dates").count == 1
    assert len(dq.usable_prices(pd.concat([prices(), prices().iloc[:1]], ignore_index=True), "SPY", window(), "2024-07-01")) == 5


@pytest.mark.parametrize("column,value,check_name", [
    ("close", 0, "invalid_prices"), ("adj_close", -1, "invalid_prices"),
    ("open", np.inf, "invalid_prices"), ("close", np.nan, "invalid_prices"),
    ("high", 98, "inconsistent_ohlc"), ("low", 102, "inconsistent_ohlc"),
    ("volume", -1, "invalid_volume"), ("volume", np.inf, "invalid_volume"),
])
@pytest.mark.parametrize("scope,expected", [("download", "warning"), ("stored", "failed")])
def test_invalid_inputs_block(column, value, check_name, scope, expected):
    frame = prices().astype({column: float})
    frame.loc[0, column] = value
    report = audit(frame, scope=scope)
    assert report.status == expected
    assert check(report, check_name).count == 1
    assert len(dq.usable_prices(frame, "SPY", window(), "2024-07-01")) == 4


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


def test_historical_invalid_bar_is_reported_but_excluded_from_model_inputs():
    w = dq.market_window("2024-01-01", datetime.fromisoformat("2024-07-08T22:00:00+00:00"))
    frame = pd.concat([prices(("2024-01-02",)), prices()], ignore_index=True)
    frame.loc[0, "close"] = 0
    report = dq.audit_prices(frame, "SPY", "stored", w, "2024-01-01", date(1993, 1, 22))
    assert report.status == "warning"
    assert check(report, "invalid_prices").count == 1
    usable = dq.usable_prices(frame, "SPY", w, "2024-01-01")
    assert (usable.close > 0).all()
    assert pd.Timestamp("2024-01-02") not in set(usable.trade_date)
    assert check(report, "missing_sessions").count > 0


def test_full_history_fallback_is_trimmed_before_auditing():
    old = prices(("1999-03-10", "2000-01-03"))
    frame = pd.concat([old, prices()], ignore_index=True)
    report = audit(frame, source="alphavantage")
    assert check(report, "non_session_dates").count == 0
    assert report.row_count == 5
    assert len(dq.usable_prices(frame, "SPY", window(), "2024-07-01")) == 5


def test_large_move_rule_does_not_flag_normal_volatility_index_behavior():
    frame = prices()
    frame.loc[4, "adj_close"] = 150
    report = dq.audit_prices(frame, "^VIX", "stored", window(), "2024-07-01", date(1990, 1, 1))
    assert check(report, "large_moves").count == 0
    assert report.status == "passed"


def test_duplicate_resolution_prefers_a_valid_bar_over_an_invalid_last_row():
    frame = pd.concat([prices(), prices().iloc[:1]], ignore_index=True)
    frame.loc[5, "close"] = 0
    clean = dq.usable_prices(frame, "SPY", window(), "2024-07-01")
    assert len(clean) == 5
    assert clean.trade_date.is_unique
    assert clean.iloc[0].close == 100


def test_index_observations_after_frozen_equity_cutoff_are_not_loaded():
    frozen = window("2024-07-04T22:00:00+00:00")
    frame = prices(("2024-07-03", "2024-07-04"))
    clean = dq.usable_prices(frame, "^VIX", frozen, "2024-07-01")
    assert clean.trade_date.max().date() == frozen.expected_date == date(2024, 7, 3)
