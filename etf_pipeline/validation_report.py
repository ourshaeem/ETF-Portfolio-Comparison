"""Standalone charts and a generated findings report for simulator validation."""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd


def publish_web_results(output: Path, summary: pd.DataFrame, reliability: pd.DataFrame, metadata: dict) -> None:
    """Publish a compact, finite snapshot; never send price paths to the browser."""
    scenarios = summary.loc[summary.monthly_withdrawal == 0].copy()
    bins = reliability.loc[reliability.monthly_withdrawal == 0].copy()
    if scenarios.empty or scenarios.duplicated(["horizon_months", "qqq_weight"]).any():
        raise ValueError("Web publication needs unique untouched scenarios")
    probabilities = ["coverage_90", "mean_predicted_loss", "observed_loss_rate"]
    values = scenarios[probabilities].to_numpy(dtype=float)
    if not np.isfinite(values).all() or ((values < 0) | (values > 1)).any():
        raise ValueError("Web results must contain finite probabilities between zero and one")
    if (scenarios.n_forecasts < 1).any() or (scenarios.n_nonoverlapping < 1).any():
        raise ValueError("Web results require historical observations")
    fields = ["horizon_months", "qqq_weight", "n_forecasts", "n_nonoverlapping", "first_origin", "last_origin",
        "coverage_90", "coverage_90_ci_low", "coverage_90_ci_high", "mean_predicted_loss", "observed_loss_rate",
        "loss_calibration_gap", "brier_loss", "baseline_brier", "brier_skill", "uncertainty_note"]
    meta_fields = ["generated_at_utc", "input_sha256", "price_start", "price_end", "price_rows", "config"]
    payload = {"schema_version": 1, "metadata": {key: metadata[key] for key in meta_fields},
        "scenarios": json.loads(scenarios[fields].to_json(orient="records")),
        "reliability": json.loads(bins.to_json(orient="records"))}
    encoded = json.dumps(payload, indent=2, allow_nan=False) + "\n"
    output.parent.mkdir(parents=True, exist_ok=True)
    temporary = output.with_suffix(".tmp")
    temporary.write_text(encoded)
    temporary.replace(output)


def write_artifacts(output: Path, forecasts: pd.DataFrame, summary: pd.DataFrame,
                    reliability: pd.DataFrame, metadata: dict, prices: dict) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.ticker import PercentFormatter, FuncFormatter
    from .analytics.cashflow import withdrawal_label

    output.mkdir(parents=True, exist_ok=True)
    (output / "metadata.json").write_text(json.dumps(metadata, indent=2, allow_nan=False) + "\n")
    (output / "prices.json").write_text(json.dumps(prices, separators=(",", ":"), allow_nan=False) + "\n")
    for name, frame in (("forecasts", forecasts), ("summary", summary), ("reliability", reliability)):
        (output / f"{name}.json").write_text(frame.to_json(orient="records", indent=2) + "\n")

    colors = {0.0: "#2874b8", 0.4: "#756bb1", 0.5: "#238b45", 1.0: "#d95f02"}
    label = lambda w: "All SPY" if w == 0 else "All QQQ" if w == 1 else f"{1-w:.0%} SPY / {w:.0%} QQQ"
    shown_flow = 0.0 if (summary.monthly_withdrawal == 0).any() else float(summary.monthly_withdrawal.iloc[0])
    flow_label = withdrawal_label(shown_flow).lower()
    untouched = summary.loc[summary.monthly_withdrawal == shown_flow]
    fig, ax = plt.subplots(figsize=(9, 5), layout="constrained")
    horizons = sorted(summary.horizon_months.unique())
    for j, (weight, group) in enumerate(untouched.groupby("qqq_weight")):
        x = np.array([horizons.index(h) for h in group.horizon_months]) + (j - (untouched.qqq_weight.nunique() - 1) / 2) * 0.08
        ax.plot(x, group.coverage_90, "o-", label=label(weight), color=colors.get(weight))
        valid = group.coverage_90_ci_low.notna()
        if valid.any():
            values = group.loc[valid]
            ax.vlines(x[valid], values.coverage_90_ci_low, values.coverage_90_ci_high, color=colors.get(weight))
            for endpoint in (values.coverage_90_ci_low, values.coverage_90_ci_high):
                ax.hlines(endpoint, x[valid] - 0.025, x[valid] + 0.025, color=colors.get(weight))
    ax.axhline(0.9, linestyle="--", color="#555555", label="90% target")
    low = min(0.8, float(untouched.coverage_90.min()) - 0.05,
              float(untouched.coverage_90_ci_low.min()) - 0.02 if untouched.coverage_90_ci_low.notna().any() else 0.8)
    ax.set(xticks=range(len(horizons)), xticklabels=[f"{h}M" for h in horizons], ylim=(max(0, low), 1.015),
           xlabel="Holding horizon (21 sessions/month)", ylabel="Actual outcomes inside the predicted 90% wealth range",
           title=f"Historical interval coverage · {flow_label} (zoomed scale)")
    ax.yaxis.set_major_formatter(PercentFormatter(1))
    ax.legend(loc="lower left")
    ax.grid(axis="y", alpha=0.2)
    fig.text(0.5, -0.03, "Bars: approximate 95% circular-block bootstrap intervals; withheld when fewer than five independent periods.", ha="center", fontsize=8)
    fig.savefig(output / "coverage.png", dpi=160, bbox_inches="tight")
    plt.close(fig)

    focus = 12 if 12 in horizons else horizons[0]
    groups = list(reliability.loc[(reliability.monthly_withdrawal == shown_flow) & (reliability.horizon_months == focus)].groupby("qqq_weight"))
    columns = min(2, len(groups))
    rows = int(np.ceil(len(groups) / columns))
    fig, axes = plt.subplots(rows, columns, figsize=(4.8 * columns, 4.6 * rows), layout="constrained", squeeze=False)
    for ax, (weight, group) in zip(axes.flat, groups):
        ax.plot(group.mean_predicted_loss, group.observed_loss_rate, "o-", color=colors.get(weight), label=label(weight))
        for row in group.itertuples():
            ax.annotate(str(row.n_forecasts), (row.mean_predicted_loss, row.observed_loss_rate), xytext=(3, 5), textcoords="offset points", fontsize=7)
        ax.plot([0, 1], [0, 1], "--", color="#777777", label="Perfect calibration")
        ax.set(xlim=(0, 1), ylim=(0, 1), aspect="equal", title=label(weight))
        ax.xaxis.set_major_formatter(PercentFormatter(1))
        ax.yaxis.set_major_formatter(PercentFormatter(1))
        ax.grid(alpha=0.2)
    for ax in list(axes.flat)[len(groups):]:
        ax.set_visible(False)
    fig.supxlabel("Mean predicted probability of loss")
    fig.supylabel("Observed share that lost money")
    fig.suptitle(f"Loss probability calibration · {focus}M, {flow_label}")
    fig.text(0.5, -0.025, "Labels are monthly forecast counts, not independent trials. Bins are descriptive, without confidence bars.", ha="center", fontsize=8)
    fig.savefig(output / "calibration.png", dpi=160, bbox_inches="tight")
    plt.close(fig)

    weight = min(forecasts.qqq_weight.unique(), key=lambda value: abs(value - 0.5))
    group = forecasts.loc[(forecasts.monthly_withdrawal == shown_flow) & (forecasts.horizon_months == focus) & (forecasts.qqq_weight == weight)].sort_values("origin_date")
    fig, ax = plt.subplots(figsize=(10, 5), layout="constrained")
    x = pd.to_datetime(group.origin_date)
    ax.fill_between(x, group.wealth_p05, group.wealth_p95, color="#2874b8", alpha=0.2, label="Predicted central 90% range")
    ax.plot(x, group.actual_wealth, color="#222222", linewidth=1, label=f"Actual wealth {focus} months later")
    below = group.actual_wealth < group.wealth_p05
    ax.scatter(x[below], group.loc[below, "actual_wealth"], color="#be3434", s=13, zorder=3, label="Below predicted 5th percentile")
    initial = metadata["config"]["initial"]
    ax.axhline(initial, color="#777777", linestyle=":", linewidth=1)
    ax.set(xlabel="Forecast origin (known information ends at this close)", ylabel=f"Total wealth from ${initial:,.0f}",
           title=f"Predicted ranges versus realized outcomes · {label(weight)}, {focus}M, {flow_label}")
    ax.yaxis.set_major_formatter(FuncFormatter(lambda value, _: f"${value / 1000:.0f}K"))
    ax.legend(loc="upper left", fontsize=8)
    ax.grid(axis="y", alpha=0.2)
    fig.savefig(output / "historical_ranges.png", dpi=160, bbox_inches="tight")
    plt.close(fig)
    (output / "report.md").write_text(report_text(forecasts, summary, metadata))


def report_text(forecasts: pd.DataFrame, summary: pd.DataFrame, metadata: dict) -> str:
    flow = 0.0 if (summary.monthly_withdrawal == 0).any() else float(summary.monthly_withdrawal.iloc[0])
    table = summary.loc[summary.monthly_withdrawal == flow].sort_values(["horizon_months", "qqq_weight"])
    lines = ["# Simulator historical validation", "",
        f"Price snapshot: {metadata['price_start']}–{metadata['price_end']} ({metadata['price_rows']:,} joint sessions).",
        f"Input SHA-256: `{metadata['input_sha256']}`.", "",
        "This evaluates the existing base GBM and daily-rebalanced equity mixes; it does not change the production model. "
        "Every monthly forecast is fitted on expanding historical returns ending at its origin, followed by strictly later realized outcomes. "
        "The default five-year warmup means this study cannot evaluate forecasts made before 2004, including the start of the dot-com crash.", "",
        f"Simulation paths per origin: {metadata['config']['n_paths']:,}; unique monthly origins: {forecasts.origin_date.nunique()}. "
        "Scenario observations share market outcomes and are not independent trials.", "",
        "## Findings" + (": money left untouched" if flow == 0 else f": monthly cash flow {flow:+,.0f}"), "",
        "Coverage should be close to 90%; Brier scores measure probability accuracy (lower is better), not calibration alone. "
        "Positive Brier skill means improvement over the past-only loss-frequency baseline; negative means worse.", "",
        "| Horizon | QQQ share | Forecasts | Non-overlapping periods | 90% coverage | Predicted loss | Actual loss | Brier | Baseline Brier | Skill |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|"]
    for row in table.itertuples():
        skill = f"{row.brier_skill:.1%}" if pd.notna(row.brier_skill) else "—"
        lines.append(f"| {row.horizon_months}M | {row.qqq_weight:.0%} | {row.n_forecasts} | {row.n_nonoverlapping} | {row.coverage_90:.1%} | {row.mean_predicted_loss:.1%} | {row.observed_loss_rate:.1%} | {row.brier_loss:.3f} | {row.baseline_brier:.3f} | {skill} |")
    focus = table.loc[(table.horizon_months == 12) & (table.qqq_weight == 0.5)]
    if not focus.empty:
        r = focus.iloc[0]
        lines += ["", f"For the 50/50 mix at 12 months in this sample, the model averaged a {r.mean_predicted_loss:.1%} loss probability "
            f"versus {r.observed_loss_rate:.1%} observed losses, with {r.coverage_90:.1%} coverage of its nominal 90% range. "
            "These are retrospective diagnostics, not a forecast of future loss frequency. Coverage above 90% alone does not identify "
            "whether excessive width, location bias, or changing regimes caused the mismatch."]
    lines += ["", "![Interval coverage](coverage.png)", "", "![Loss calibration](calibration.png)", "", "![Historical ranges](historical_ranges.png)", "",
        "## Cash flows and tail outcomes", "",
        "`summary.json` includes every evaluated cash-flow mode, with interval coverage, lower/upper tail miss rates, "
        "loss-probability Brier score, safety-floor/depletion Brier scores, and the 90% interval score in dollars. "
        "The interval score penalizes both wide ranges and missed outcomes; lower is better. Total wealth includes actual cash withdrawn, "
        "and loss is measured against initial money plus contributions, matching the production simulator.", "",
        "## Dependence and practical limits", "",
        "- Monthly holding periods overlap. Approximate 95% intervals resample contiguous circular blocks of origins, "
        "with block length set by the maximum number of overlapping outcomes for that horizon. Scenarios are scored separately, not pooled as independent evidence.",
        "- Intervals are withheld with fewer than five non-overlapping periods or five blocks. This is a reporting safeguard, "
        "not proof that remaining bootstrap intervals have exact coverage. Long horizons have very little independent historical evidence.",
        "- The prequential baseline uses only earlier forecasts whose outcomes had matured by the current origin, "
        "with Laplace smoothing. It starts at 50% before any eligible historical outcomes exist.",
        "- Historical adjusted prices are today's revised series, not point-in-time data vintages. Surviving asset selection, "
        "changing market regimes, finite Monte Carlo samples, and estimation uncertainty limit generalization. This is a historical diagnostic, not a guarantee.",
        "- Model family and evaluation defaults were selected with knowledge of this history. Past-only parameter fitting "
        "does not remove model-selection hindsight; an untouched future holdout is still needed.",
        "- Forecast ranges condition on fitted GBM parameters; parameter uncertainty is not simulated, matching production. "
        "The optimizer, Treasury-bill sleeve, ML sensitivity scenarios, taxes, fees, and alternative simulation models are not evaluated here.",
        "- Input sessions must be complete; the command fails on missing/invalid joint prices rather than filling or compressing time. "
        "No production database records are written.", "",
        "## Reproduce", "", "```bash",
        "python -m etf_pipeline.validation --output-dir outputs/validation",
        "python -m etf_pipeline.validation --snapshot outputs/validation/prices.json --output-dir outputs/validation-replay",
        "```", "",
        "Use the original configuration in `metadata.json` for non-default runs. Files include the input snapshot, per-forecast results, "
        "summary statistics, reliability bins and charts. Seeds are fixed by forecast date. Run higher path counts to assess Monte Carlo sensitivity.", "",
        "Methods: [probability calibration and Brier scores](https://scikit-learn.org/stable/modules/calibration.html); "
        "[Gneiting & Raftery (2007), proper scoring rules](https://sites.stat.washington.edu/raftery/Research/PDF/Gneiting2007jasa.pdf).", ""]
    return "\n".join(lines)
