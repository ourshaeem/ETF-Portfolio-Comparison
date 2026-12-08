from contextlib import contextmanager
from datetime import date
from unittest.mock import Mock

import pytest

from etf_pipeline import data_quality as dq, pipeline, quality_service
from etf_pipeline.config import Settings
from tests.test_data_quality import prices, window


def test_invalid_download_is_rejected_before_cleaning_or_loading(monkeypatch):
    frame = prices()
    frame.loc[0, "close"] = 0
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
