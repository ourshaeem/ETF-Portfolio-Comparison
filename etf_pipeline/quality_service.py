"""Persist audit snapshots and gate model execution on valid stored inputs."""
from __future__ import annotations

import logging
from dataclasses import replace

import pandas as pd
from sqlalchemy import text

from . import data_quality as dq, db
from .config import Settings

log = logging.getLogger(__name__)


class DataQualityError(RuntimeError):
    """A persisted quality report contains blocking input errors."""


def optional_failure(report: dq.AssetReport, s: Settings) -> dq.AssetReport:
    """Optional download outages/absent assets should not stop core models.

    Existing stored input defects still go through the stored quality gate.
    Preserve the original report; download and model-input snapshots are separate.
    """
    optional = report.symbol not in s.core_symbols
    if optional and (report.scope == "download" or report.row_count == 0):
        return replace(report, checks=[replace(c, status="warning",
            message=c.message + " Optional asset; continuing with validated stored inputs where available.")
            if c.status == "failed" else c for c in report.checks])
    return report


def save_report(reports: list[dq.AssetReport], window: dq.MarketWindow, phase: str) -> int:
    status = "failed" if any(r.status == "failed" for r in reports) else (
        "warning" if any(r.status == "warning" for r in reports) else "passed")
    with db.transaction() as conn:
        run_id = conn.execute(text(
            "INSERT INTO data_quality_run (phase, expected_date, status) VALUES (:p, :d, :s) RETURNING quality_run_id"
        ), {"p": phase, "d": window.expected_date, "s": status}).scalar_one()
        for report in reports:
            conn.execute(text(
                "INSERT INTO data_quality_asset VALUES (:r, :symbol, :scope, :n, :latest, :start, :status)"
            ), {"r": run_id, "symbol": report.symbol, "scope": report.scope, "n": report.row_count,
                "latest": report.latest_date, "start": report.coverage_start, "status": report.status})
            for check in report.checks:
                conn.execute(text(
                    "INSERT INTO data_quality_check VALUES (:r, :symbol, :scope, :name, :status, :n, :message)"
                ), {"r": run_id, "symbol": report.symbol, "scope": report.scope, "name": check.name,
                    "status": check.status, "n": check.count, "message": check.message})
        # Retain complete snapshots, including failures; child records cascade.
        conn.execute(text("DELETE FROM data_quality_run WHERE quality_run_id NOT IN "
                          "(SELECT quality_run_id FROM data_quality_run ORDER BY quality_run_id DESC LIMIT 50)"))
    log.info("Data quality report %s (%s): %s", run_id, phase, status)
    return run_id


def run_quality(s: Settings, downloads: list[dq.AssetReport] | None = None) -> int:
    prices = db.read_sql(
        """SELECT a.symbol, p.trade_date, p.open::float AS open, p.high::float AS high,
                  p.low::float AS low, p.close::float AS close, p.adj_close::float AS adj_close,
                  p.volume, ds.name AS source
           FROM price_daily p JOIN asset a USING (asset_id) JOIN data_source ds USING (source_id)
           ORDER BY a.symbol, p.trade_date""", parse_dates=["trade_date"])
    assets = db.read_sql("SELECT symbol, inception_date FROM asset")
    inception = dict(zip(assets.symbol, assets.inception_date))
    window = dq.current_window(s.history_start)
    reports = [optional_failure(report, s) for report in downloads or []]
    for symbol in s.all_symbols:
        frame = prices.loc[prices.symbol == symbol]
        launched = inception.get(symbol)
        if pd.isna(launched):
            launched = None
        report = dq.audit_prices(frame, symbol, "stored", window, s.history_start,
            inception=launched, source=",".join(sorted(frame.source.unique())))
        reports.append(optional_failure(report, s))
    run_id = save_report(reports, window, "model_input")
    failures = [r for r in reports if r.status == "failed"]
    if failures:
        affected = ", ".join(f"{r.symbol} ({r.scope})" for r in failures)
        raise DataQualityError(f"Data quality report {run_id} blocked model execution: {affected}")
    return run_id
