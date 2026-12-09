import json

import pandas as pd
import pytest

from etf_pipeline.validation import summarize
from etf_pipeline.validation_report import publish_web_results
from tests.test_validation import config, score_fixture


def metadata():
    return {"generated_at_utc": "2026-12-09T01:00:00+00:00", "input_sha256": "test-snapshot",
        "price_start": "1999-03-10", "price_end": "2026-12-08", "price_rows": 6981,
        "config": {"initial": 50000, "n_paths": 2000, "min_train_sessions": 1260},
        "database_url": "must-not-be-published"}


def test_export_matches_saved_summary_and_excludes_unshown_cashflows(tmp_path):
    base = score_fixture(100, 3)
    other = base.assign(monthly_withdrawal=500.0)
    summary, bins = summarize(pd.concat([base, other], ignore_index=True), config())
    destination = tmp_path / "study.json"
    publish_web_results(destination, summary, bins, metadata())
    payload = json.loads(destination.read_text())
    assert payload["schema_version"] == 1
    assert "database_url" not in payload["metadata"]
    assert len(payload["scenarios"]) == 1
    assert payload["scenarios"][0]["coverage_90"] == pytest.approx(0.9)
    assert payload["scenarios"][0]["mean_predicted_loss"] == 0.5
    assert all(row["monthly_withdrawal"] == 0 for row in payload["reliability"])


def test_failed_publication_preserves_previous_valid_study(tmp_path):
    summary, bins = summarize(score_fixture(), config())
    destination = tmp_path / "study.json"
    publish_web_results(destination, summary, bins, metadata())
    original = destination.read_bytes()
    summary.loc[0, "coverage_90"] = float("nan")
    with pytest.raises(ValueError, match="finite probabilities"):
        publish_web_results(destination, summary, bins, metadata())
    assert destination.read_bytes() == original


def test_web_does_not_turn_withheld_uncertainty_into_a_zero_width_interval(tmp_path):
    summary, bins = summarize(score_fixture(100, 60), config())
    destination = tmp_path / "study.json"
    publish_web_results(destination, summary, bins, metadata())
    row = json.loads(destination.read_text())["scenarios"][0]
    assert row["coverage_90_ci_low"] is None
    assert row["coverage_90_ci_high"] is None
