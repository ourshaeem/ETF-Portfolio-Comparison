from contextlib import contextmanager
from datetime import date
from unittest.mock import Mock

import pandas as pd
import pytest

from etf_pipeline import data_quality as dq, pipeline, quality_service
from etf_pipeline.config import Settings
from tests.test_data_quality import prices, window


def test_invalid_download_is_rejected_before_cleaning_or_loading(monkeypatch):
    frame = prices()
    frame["close"] = 0 # no usable rows remain; this still blocks even a core download
    monkeypatch.setattr(pipeline.yfc, "fetch_profile", lambda _: pipeline.yfc.FundProfile("SPY", inception_date=date(1993, 1, 22)))
    monkeypatch.setattr(pipeline.yfc, "fetch_prices", lambda *_: frame)
    clean = Mock()
    load = Mock()
    monkeypatch.setattr(pipeline.transform, "clean_prices", clean)
    monkeypatch.setattr(pipeline, "_load_profile", load)

    @contextmanager
    def transaction():
        yield None

    monkeypatch.setattr(pipeline.db, "transaction", transaction)
    monkeypatch.setattr(pipeline.db, "log_ingestion", Mock())
    report = pipeline.extract_asset("SPY", Settings(), window())
    assert report.status == "failed"
    clean.assert_not_called()
    load.assert_not_called()


@pytest.mark.parametrize("steps", [["monte_carlo"], ["transform", "ml"], ["quality", "ab_test"]])
def test_partial_model_runs_cannot_bypass_quality_gate(monkeypatch, steps):
    monkeypatch.setattr(pipeline.db, "wait_for_db", Mock())
    monkeypatch.setattr(pipeline.db, "ensure_schema", Mock())
    monkeypatch.setattr(pipeline.db, "prune_runs", Mock())
    gate = Mock(side_effect=quality_service.DataQualityError("bad data"))
    model = Mock()
    monkeypatch.setattr(pipeline, "STEPS", {"quality": gate, "monte_carlo": model,
        "transform": model, "ml": model, "ab_test": model})
    with pytest.raises(quality_service.DataQualityError):
        pipeline.run(steps)
    gate.assert_called_once()
    model.assert_not_called()


def test_failed_download_cannot_be_hidden_by_valid_old_database_rows(monkeypatch):
    report = dq.unavailable("SPY", "download", "bad prices")
    for name in ("wait_for_db", "ensure_schema", "prune_runs"):
        monkeypatch.setattr(pipeline.db, name, Mock())
    gate = Mock(side_effect=quality_service.DataQualityError("bad download"))
    model = Mock()
    monkeypatch.setattr(pipeline, "STEPS", {"extract": lambda _: [report], "quality": gate, "transform": model})
    with pytest.raises(quality_service.DataQualityError):
        pipeline.run()
    assert gate.call_args.args[1] == [report]
    model.assert_not_called()


def test_recoverable_download_is_reported_and_only_valid_rows_are_loaded(monkeypatch):
    frame = prices().assign(dividend=0.0)
    frame = pd.concat([frame, frame.iloc[:1]], ignore_index=True)
    frame.loc[1, "close"] = 0
    monkeypatch.setattr(pipeline.yfc, "fetch_profile", lambda _: pipeline.yfc.FundProfile("SPY", inception_date=date(1993, 1, 22)))
    monkeypatch.setattr(pipeline.yfc, "fetch_prices", lambda *_: frame)
    monkeypatch.setattr(pipeline, "_load_profile", lambda *_: 1)
    monkeypatch.setattr(pipeline.db, "source_id", lambda *_: 1)
    monkeypatch.setattr(pipeline.db, "log_ingestion", Mock())
    writes = {}
    def upsert(_conn, table, data, *_args, **_kwargs):
        writes[table] = data.copy()
        return len(data)
    @contextmanager
    def transaction():
        yield None
    monkeypatch.setattr(pipeline.db, "transaction", transaction)
    monkeypatch.setattr(pipeline.db, "upsert_df", upsert)
    report = pipeline.extract_asset("SPY", Settings(history_start="2024-07-01"), window())
    assert report.status == "warning"
    assert len(writes["price_daily"]) == 4
    assert writes["price_daily"].trade_date.is_unique
    assert (writes["price_daily"].close > 0).all()


def test_optional_download_failures_warn_but_core_failures_still_block():
    s = Settings()
    for symbol in ("DIA", "IWM", "VTI", "^VIX"):
        failed = dq.unavailable(symbol, "download", "Rate limited")
        assert quality_service.optional_failure(failed, s).status == "warning"
        assert failed.status == "failed" # policy does not mutate the original report
    assert quality_service.optional_failure(dq.unavailable("SPY", "download", "Rate limited"), s).status == "failed"


def test_configured_symbols_are_unique_preserving_order():
    s = Settings(extra_symbols=("DIA", "DIA", "SPY", "IWM"), index_symbols=("^VIX", "^VIX"))
    assert s.price_symbols == ("SPY", "QQQ", "DIA", "IWM")
    assert s.all_symbols == ("SPY", "QQQ", "DIA", "IWM", "^VIX")


def test_pipeline_freezes_one_window_even_when_clock_would_cross_close(monkeypatch):
    first = window("2024-07-08T20:59:00+00:00")
    later = window("2024-07-08T21:01:00+00:00")
    clock = Mock(side_effect=[first, later])
    monkeypatch.setattr(dq, "market_window", clock)
    for name in ("wait_for_db", "ensure_schema", "prune_runs"):
        monkeypatch.setattr(pipeline.db, name, Mock())
    seen = []
    def step(s, *_args):
        seen.append(dq.current_window(s.history_start))
    monkeypatch.setattr(pipeline, "STEPS", {"extract": step, "quality": step, "transform": step})
    pipeline.run()
    assert len(seen) == 3 and all(w is first for w in seen)
    clock.assert_called_once()
    assert dq.current_window("2024-07-01") is later # scoped cutoff is released after the run


def test_price_and_rate_readers_share_frozen_cutoff_and_exclude_bad_history(monkeypatch):
    frozen = window()
    s = Settings(history_start="2024-07-01")
    monkeypatch.setattr(pipeline, "get_settings", lambda: s)
    captured = []
    frame = prices().assign(symbol="SPY", asset_class="ETF")
    frame.loc[0, "close"] = 0
    def read(sql, params=None, **_kwargs):
        captured.append(params)
        if "FROM price_daily" in sql:
            return frame
        if "AS r FROM" in sql:
            return pd.DataFrame({"r": [0.04]})
        return pd.DataFrame({"rate_date": [date(2024, 7, 1)], "annual_rate": [0.04]})
    monkeypatch.setattr(pipeline.db, "read_sql", read)
    monkeypatch.setattr(dq, "market_window", Mock(side_effect=AssertionError("unexpected new clock")))
    with dq.use_window(frozen):
        loaded = pipeline.load_prices()
        assert len(loaded) == 4 and (loaded.close > 0).all()
        assert pipeline.current_risk_free() == 0.04
        pipeline.load_rf(pd.DatetimeIndex(["2024-07-08"]))
    assert len(captured) == 3
    assert all(p["completed"] == frozen.expected_date for p in captured)
