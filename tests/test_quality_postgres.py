"""Optional PostgreSQL integration tests; each test uses its own disposable schema."""
import os
from datetime import date
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from sqlalchemy import create_engine, text

from etf_pipeline import data_quality as dq, db, quality_service, queries
from etf_pipeline.config import Settings
from tests.test_data_quality import prices, window


@pytest.fixture
def database(monkeypatch):
    url = os.getenv("QUALITY_TEST_DATABASE_URL")
    if not url:
        pytest.skip("Set QUALITY_TEST_DATABASE_URL to run isolated PostgreSQL integration tests")
    admin = create_engine(url)
    schema = "quality_test_" + uuid4().hex
    with admin.begin() as conn:
        conn.execute(text(f'CREATE SCHEMA "{schema}"'))
    engine = create_engine(url, connect_args={"options": f"-csearch_path={schema}"})
    monkeypatch.setattr(db, "get_engine", lambda: engine)
    try:
        yield engine
    finally:
        engine.dispose()
        with admin.begin() as conn:
            conn.execute(text(f'DROP SCHEMA "{schema}" CASCADE'))
        admin.dispose()


def test_concurrent_initialization_is_safe(database):
    with ThreadPoolExecutor(max_workers=2) as pool:
        list(pool.map(lambda _: db.ensure_schema(), range(2)))
    assert queries.data_quality_report() == {"run": None, "assets": [], "checks": []}


def test_reports_persist_and_invalid_inputs_block_models(database, monkeypatch):
    db.ensure_schema()
    window_saved = window()
    monkeypatch.setattr(dq, "market_window", lambda *_: window_saved)
    s = Settings(history_start="2024-07-01", core_symbols=("SPY",), extra_symbols=(), index_symbols=())
    with db.transaction() as conn:
        aid = db.upsert_asset(conn, "SPY", inception_date=date(1993, 1, 22))
        frame = prices().assign(asset_id=aid, source_id=db.source_id(conn, "yfinance"))
        db.upsert_df(conn, "price_daily", frame, ["asset_id", "trade_date"])
    quality_service.run_quality(s)
    assert queries.data_quality_report()["run"]["status"] == "passed"

    with db.transaction() as conn:
        conn.execute(text("UPDATE price_daily SET close = 0 WHERE trade_date = '2024-07-08'"))
    with pytest.raises(quality_service.DataQualityError, match="blocked model execution"):
        quality_service.run_quality(s)
    report = queries.data_quality_report()
    assert report["run"]["status"] == "failed"
    assert any(c["check_name"] == "invalid_prices" and c["issue_count"] == 1 for c in report["checks"])


def test_current_download_failure_is_saved_even_with_valid_stored_data(database, monkeypatch):
    db.ensure_schema()
    window_saved = window()
    monkeypatch.setattr(dq, "market_window", lambda *_: window_saved)
    s = Settings(history_start="2024-07-01", core_symbols=("SPY",), extra_symbols=(), index_symbols=())
    with db.transaction() as conn:
        aid = db.upsert_asset(conn, "SPY", inception_date=date(1993, 1, 22))
        db.upsert_df(conn, "price_daily", prices().assign(asset_id=aid, source_id=db.source_id(conn, "yfinance")), ["asset_id", "trade_date"])
    bad_download = dq.unavailable("SPY", "download", "Duplicate rows in source download")
    with pytest.raises(quality_service.DataQualityError):
        quality_service.run_quality(s, [bad_download])
    report = queries.data_quality_report()
    assert {a["scope"]: a["status"] for a in report["assets"]} == {"download": "failed", "stored": "passed"}
