"""Historical walk-forward evaluation of the production base-case simulator.

Run with ``python -m etf_pipeline.validation --help``. This research command reads
prices and writes local artifacts; it never updates production model tables.
"""
from __future__ import annotations

import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path

import numpy as np
import pandas as pd

from .analytics import cashflow as cf, monte_carlo as mc

log = logging.getLogger(__name__)
GROUPS = ["horizon_months", "qqq_weight", "monthly_withdrawal"]


@dataclass(frozen=True)
class ValidationConfig:
    horizons: tuple[int, ...] = (3, 6, 12, 36, 60)
    weights: tuple[float, ...] = (0.0, 0.4, 0.5, 1.0)
    withdrawals: tuple[float, ...] = (0.0, 500.0, 1000.0, -500.0)
    min_train_sessions: int = 1260
    origin_every_months: int = 1
    n_paths: int = 2000
    initial: float = 50_000.0
    floor: float = 25_000.0
    seed: int = 42
    bootstrap_samples: int = 1000

    def __post_init__(self):
        if not self.horizons or any(h < 1 or not isinstance(h, int) for h in self.horizons):
            raise ValueError("Horizons must be positive integer months (21 trading sessions each)")
        if not self.weights or any(not np.isfinite(w) or not 0 <= w <= 1 for w in self.weights):
            raise ValueError("QQQ weights must be between zero and one")
        if not self.withdrawals or any(not np.isfinite(w) for w in self.withdrawals):
            raise ValueError("At least one finite cash-flow setting is required")
        if any(len(set(x)) != len(x) for x in (self.horizons, self.weights, self.withdrawals)):
            raise ValueError("Duplicate settings would duplicate evaluation observations")
        if self.min_train_sessions < 20 or self.n_paths < 50 or self.origin_every_months < 1:
            raise ValueError("Require >=20 training returns, >=50 paths, and a positive origin spacing")
        if self.initial <= 0 or self.floor < 0 or self.bootstrap_samples < 100 or self.seed < 0:
            raise ValueError("Invalid wealth, bootstrap or seed configuration")


def validate_panel(prices: pd.DataFrame) -> pd.DataFrame:
    """Require an explicit ordered SPY/QQQ panel; never fill bad prices."""
    if list(prices.columns) != ["SPY", "QQQ"]:
        raise ValueError("Prices must have columns SPY, QQQ in that order")
    if not isinstance(prices.index, pd.DatetimeIndex) or prices.index.hasnans:
        raise ValueError("Prices need valid trading-date timestamps")
    if prices.index.tz is not None or not prices.index.equals(prices.index.normalize()):
        raise ValueError("Price dates must be timezone-naive daily session dates")
    if prices.index.has_duplicates or not prices.index.is_monotonic_increasing:
        raise ValueError("Price dates must be unique and increasing")
    if len(prices) < 2 or not np.isfinite(prices.to_numpy(dtype=float)).all() or (prices <= 0).any().any():
        raise ValueError("Require finite positive prices and at least two sessions")
    return prices.astype(float)


def require_complete_sessions(prices: pd.DataFrame, sessions: pd.DatetimeIndex) -> None:
    """Missing sessions must not compress a 63-session horizon into more time."""
    expected = sessions[(sessions >= prices.index[0]) & (sessions <= prices.index[-1])]
    missing, extra = expected.difference(prices.index), prices.index.difference(expected)
    if len(missing) or len(extra):
        raise ValueError(f"Incomplete equity session panel: {len(missing)} missing, {len(extra)} off-calendar dates. "
                         "Review the data quality report; validation does not fill or skip missing sessions.")


def interval_score(actual, lower, upper, alpha=0.10):
    """Proper central-interval score: width plus penalties for missed outcomes."""
    return upper - lower + 2 / alpha * np.maximum(lower - actual, 0) + 2 / alpha * np.maximum(actual - upper, 0)


def walk_forward(prices: pd.DataFrame, config: ValidationConfig = ValidationConfig()) -> pd.DataFrame:
    prices = validate_panel(prices)
    import pandas_market_calendars as mcal
    sessions = mcal.get_calendar("NYSE").valid_days(prices.index[0], prices.index[-1]).tz_localize(None)
    require_complete_sessions(prices, sessions)
    month_ends = prices.groupby(prices.index.to_period("M")).tail(1).index
    candidates = [prices.index.get_loc(d) for d in month_ends if prices.index.get_loc(d) >= config.min_train_sessions]
    origins = candidates[::config.origin_every_months]
    rows = []
    for fold, origin in enumerate(origins):
        horizons = [h for h in config.horizons if origin + h * cf.DAYS_PER_MONTH < len(prices)]
        if not horizons:
            continue # immature outcomes are not extrapolated or scored
        train = prices.iloc[:origin + 1]
        cal = mc.calibrate(np.log(train).diff().dropna())
        steps = max(horizons) * cf.DAYS_PER_MONTH
        date_seed = int(np.random.SeedSequence([config.seed, prices.index[origin].toordinal()]).generate_state(1)[0])
        simulated = mc.simulate_asset_returns(cal, config.n_paths, steps, date_seed)
        # These future returns are used only for scoring, after fitting the forecast.
        realized = prices.iloc[origin:origin + steps + 1].pct_change(fill_method=None).iloc[1:].to_numpy()
        for weight in config.weights:
            simulated_port = cf.portfolio_returns(simulated, weight)
            realized_port = cf.portfolio_returns(realized[:, None, :], weight)
            for withdrawal in config.withdrawals:
                forecast_paths = cf.simulate_cashflows(simulated_port, config.initial, withdrawal)
                actual_paths = cf.simulate_cashflows(realized_port, config.initial, withdrawal)
                predictions = cf.horizon_metrics(forecast_paths, config.initial, withdrawal, config.floor, horizons)
                actuals = cf.horizon_metrics(actual_paths, config.initial, withdrawal, config.floor, horizons)
                for prediction, actual in zip(predictions, actuals):
                    h = prediction["horizon_months"]
                    y = actual["wealth_p50"]
                    lo, hi = prediction["wealth_p05"], prediction["wealth_p95"]
                    loss = int(actual["prob_loss"])
                    rows.append({
                        "origin_date": prices.index[origin].date().isoformat(),
                        "training_start": train.index[0].date().isoformat(), "training_end": cal.end.isoformat(),
                        "target_date": prices.index[origin + h * cf.DAYS_PER_MONTH].date().isoformat(),
                        "origin_session": int(origin), "target_session": int(origin + h * cf.DAYS_PER_MONTH),
                        "training_returns": len(train) - 1, "simulation_seed": date_seed,
                        "horizon_months": h, "qqq_weight": weight, "monthly_withdrawal": withdrawal,
                        "predicted_loss": prediction["prob_loss"], "actual_loss": loss,
                        "wealth_p05": lo, "wealth_p50": prediction["wealth_p50"], "wealth_p95": hi,
                        "actual_wealth": y, "actual_balance": actual["value_p50"],
                        "covered_90": int(lo <= y <= hi), "below_p05": int(y < lo), "above_p95": int(y > hi),
                        "brier_loss": (prediction["prob_loss"] - loss) ** 2,
                        "interval_score_90": float(interval_score(y, lo, hi)),
                        "predicted_floor": prediction["prob_below_floor"], "actual_floor": int(actual["prob_below_floor"]),
                        "predicted_depleted": prediction["prob_depleted"], "actual_depleted": int(actual["prob_depleted"]),
                    })
        if fold % 12 == 0:
            log.info("Evaluated origin %s (%d scenario observations so far)", train.index[-1].date(), len(rows))
    if not rows:
        raise ValueError("No mature forecasts: need more history or a shorter warmup/horizon")
    forecasts = pd.DataFrame(rows).sort_values([*GROUPS, "origin_date"]).reset_index(drop=True)
    # Prequential reference: only outcomes that had matured by this origin may
    # inform the historical loss-frequency baseline. Laplace smoothing avoids 0/1.
    for _, group in forecasts.groupby(GROUPS, sort=True):
        n = np.searchsorted(group.target_session.to_numpy(), group.origin_session.to_numpy(), side="right")
        prefix = np.r_[0, group.actual_loss.to_numpy().cumsum()]
        p = (prefix[n] + 1) / (n + 2)
        forecasts.loc[group.index, "baseline_loss"] = p
        forecasts.loc[group.index, "baseline_observations"] = n
        forecasts.loc[group.index, "baseline_last_target"] = [group.target_date.iloc[k - 1] if k else None for k in n]
        forecasts.loc[group.index, "baseline_brier"] = (p - group.actual_loss.to_numpy()) ** 2
    return forecasts


def overlap_block_length(group: pd.DataFrame) -> int:
    starts = group.origin_session.to_numpy()
    ends = group.target_session.to_numpy()
    return max(1, int(np.max(np.searchsorted(starts, ends, side="left") - np.arange(len(starts)))))


def summarize(forecasts: pd.DataFrame, config: ValidationConfig) -> tuple[pd.DataFrame, pd.DataFrame]:
    summaries, reliability = [], []
    for settings, group in forecasts.groupby(GROUPS, sort=True):
        group = group.sort_values("origin_session")
        n = len(group)
        block = overlap_block_length(group)
        independent = 0
        last_end = -1
        for row in group.itertuples():
            if row.origin_session >= last_end:
                independent += 1
                last_end = row.target_session
        gap = group.actual_loss.to_numpy() - group.predicted_loss.to_numpy()
        coverage = group.covered_90.to_numpy(dtype=float)
        score_difference = (group.brier_loss - group.baseline_brier).to_numpy()
        metrics = np.column_stack([coverage, gap, score_difference])
        row = dict(zip(GROUPS, settings))
        baseline = float(group.baseline_brier.mean())
        row.update({"n_forecasts": n, "n_nonoverlapping": independent, "block_length_origins": block,
            "first_origin": group.origin_date.min(), "last_origin": group.origin_date.max(),
            "coverage_90": float(coverage.mean()), "lower_tail_rate": float(group.below_p05.mean()),
            "upper_tail_rate": float(group.above_p95.mean()), "mean_predicted_loss": float(group.predicted_loss.mean()),
            "observed_loss_rate": float(group.actual_loss.mean()), "loss_calibration_gap": float(gap.mean()),
            "brier_loss": float(group.brier_loss.mean()), "baseline_brier": baseline,
            "brier_difference": float(score_difference.mean()),
            "brier_skill": float(1 - group.brier_loss.mean() / baseline) if baseline > 0 else None,
            "mean_interval_score_90": float(group.interval_score_90.mean()),
            "floor_brier": float(((group.predicted_floor - group.actual_floor) ** 2).mean()),
            "depletion_brier": float(((group.predicted_depleted - group.actual_depleted) ** 2).mean()),
        })
        # Monthly origins overlap. Resample contiguous circular blocks jointly,
        # never individual folds or cash-flow scenarios as independent trials.
        # A five-block floor is a conservative reporting rule, not a guarantee.
        enough = independent >= 5 and n / block >= 5
        row["uncertainty_note"] = "Circular block-bootstrap approximation" if enough else "Too few independent periods; confidence intervals withheld"
        if enough:
            settings_seed = int.from_bytes(hashlib.sha256(json.dumps(list(settings)).encode()).digest()[:4], "little")
            seed = np.random.SeedSequence([config.seed, settings_seed])
            rng = np.random.default_rng(seed)
            starts = rng.integers(0, n, size=(config.bootstrap_samples, int(np.ceil(n / block))))
            indices = ((starts[:, :, None] + np.arange(block)) % n).reshape(config.bootstrap_samples, -1)[:, :n]
            lo, hi = np.quantile(metrics[indices].mean(axis=1), [0.025, 0.975], axis=0)
        else:
            lo = hi = [None] * 3
        for j, name in enumerate(("coverage_90", "loss_calibration_gap", "brier_difference")):
            row[name + "_ci_low"], row[name + "_ci_high"] = lo[j], hi[j]
        summaries.append(row)
        bins = np.minimum((group.predicted_loss * 10).astype(int), 9)
        for bin_id, bucket in group.groupby(bins):
            reliability.append({**dict(zip(GROUPS, settings)), "bin_low": bin_id / 10, "bin_high": (bin_id + 1) / 10,
                "n_forecasts": len(bucket), "mean_predicted_loss": float(bucket.predicted_loss.mean()),
                "observed_loss_rate": float(bucket.actual_loss.mean())})
    return pd.DataFrame(summaries), pd.DataFrame(reliability)


def snapshot(prices: pd.DataFrame) -> dict:
    return {"dates": prices.index.strftime("%Y-%m-%d").tolist(), "columns": list(prices.columns), "values": prices.to_numpy().tolist()}


def snapshot_hash(data: dict) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=Path("outputs/validation"))
    parser.add_argument("--publish-web", action="store_true", help="Publish untouched summary results to the website's bundled study snapshot")
    parser.add_argument("--snapshot", type=Path, help="Replay an existing input snapshot instead of reading PostgreSQL")
    parser.add_argument("--paths", type=int, default=2000)
    parser.add_argument("--horizons", default="3,6,12,36,60")
    parser.add_argument("--withdrawals", default="0,500,1000,-500")
    parser.add_argument("--min-train-sessions", type=int, default=1260)
    parser.add_argument("--origin-every-months", type=int, default=1)
    parser.add_argument("--bootstrap-samples", type=int, default=1000)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    config = ValidationConfig(n_paths=args.paths, horizons=tuple(int(x) for x in args.horizons.split(",")),
        withdrawals=tuple(float(x) for x in args.withdrawals.split(",")), min_train_sessions=args.min_train_sessions,
        origin_every_months=args.origin_every_months, bootstrap_samples=args.bootstrap_samples)
    from . import data_quality as dq
    as_of = datetime.now(timezone.utc)
    if args.snapshot:
        data = json.loads(args.snapshot.read_text())
        prices = validate_panel(pd.DataFrame(data["values"], index=pd.to_datetime(data["dates"]), columns=data["columns"]))
        window = dq.market_window(str(prices.index[0].date()), as_of)
    else:
        from . import db
        from .config import get_settings
        settings = get_settings()
        window = dq.market_window(settings.history_start, as_of)
        raw = db.read_sql("SELECT a.symbol, p.trade_date, p.adj_close::float AS adj_close "
            "FROM price_daily p JOIN asset a USING (asset_id) WHERE a.symbol IN ('SPY','QQQ') "
            "AND p.trade_date >= :start AND p.trade_date <= :end ORDER BY p.trade_date, a.symbol",
            {"start": settings.history_start, "end": window.expected_date}, parse_dates=["trade_date"])
        if raw.empty or set(raw.symbol) != {"SPY", "QQQ"}:
            raise ValueError("Load both SPY and QQQ prices before running validation")
        first = raw.groupby("symbol").trade_date.min().max()
        last = raw.groupby("symbol").trade_date.max().min()
        prices = validate_panel(raw.pivot(index="trade_date", columns="symbol", values="adj_close").loc[first:last, ["SPY", "QQQ"]])
    require_complete_sessions(prices, window.sessions)
    data = snapshot(prices)
    forecasts = walk_forward(prices, config)
    summary, reliability = summarize(forecasts, config)
    from .validation_report import write_artifacts
    metadata = {
        "generated_at_utc": as_of.isoformat(), "input_sha256": snapshot_hash(data), "config": asdict(config),
        "price_start": str(prices.index[0].date()), "price_end": str(prices.index[-1].date()),
        "completed_session_cutoff": str(window.expected_date), "price_rows": len(prices),
        "numpy_version": np.__version__, "pandas_version": pd.__version__,
    }
    write_artifacts(args.output_dir, forecasts, summary, reliability, metadata, data)
    if args.publish_web:
        from .validation_report import publish_web_results
        publish_web_results(Path(__file__).resolve().parent.parent / "frontend/public/data/simulator-validation.json",
                            summary, reliability, metadata)
    log.info("Saved %d forecast observations and %d scenario summaries to %s", len(forecasts), len(summary), args.output_dir)


if __name__ == "__main__":
    main()
