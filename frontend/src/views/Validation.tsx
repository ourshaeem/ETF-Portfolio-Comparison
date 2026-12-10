import { useState } from "react";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "../api";
import { useApi } from "../hooks";
import { Colors } from "../theme";
import { fullDate, money, pct } from "../format";
import { ChartCard } from "../components/ChartCard";
import { ChartTooltip } from "../components/ChartTooltip";
import { DataTable } from "../components/DataTable";
import { StatTile } from "../components/StatTile";
import { axis } from "../chart";

const mixLabel = (w: number) => w === 0 ? "All SPY" : w === 1 ? "All QQQ" : `${pct(1 - w, 0)} SPY / ${pct(w, 0)} QQQ`;
const horizonLabel = (months: number) => months < 12 ? `${months} months` : `${months / 12} year${months === 12 ? "" : "s"}`;

export function Validation({ colors }: { colors: Colors }) {
  const [attempt, setAttempt] = useState(0);
  const report = useApi(api.validation, [attempt]);
  const [h, setH] = useState(12);
  const [weight, setWeight] = useState(0.5);
  const study = report.data;
  const horizons = [...new Set(study?.scenarios.map((row) => row.horizon_months) ?? [])].sort((a, b) => a - b);
  const weights = [...new Set(study?.scenarios.map((row) => row.qqq_weight) ?? [])].sort((a, b) => a - b);
  const selectedH = horizons.includes(h) ? h : horizons[0];
  const selectedW = weights.includes(weight) ? weight : weights[0];
  const selected = study?.scenarios.find((row) => row.horizon_months === selectedH && row.qqq_weight === selectedW);

  const title = <div>
    <h2 className="section-title">How reliable are these estimates?</h2>
    <p className="section-sub">We checked what the simulator would have predicted at past dates, then compared it with what happened next.</p>
    <p><a href="#simulator">← Back to the Investor simulator</a></p>
  </div>;
  if (report.loading) return <div className="stack">{title}<section className="card" role="status">Loading the historical validation study…</section></div>;
  if (report.error) return <div className="stack">{title}<section className="card" role="alert">
    <p>The saved validation study could not be loaded.</p><p className="small muted">{report.error}</p>
    <button className="link-btn" onClick={() => setAttempt((n) => n + 1)}>Try again</button>
  </section></div>;
  if (!study || !study.scenarios.length) return <div className="stack">{title}<section className="card">No historical validation results have been published yet.</section></div>;

  const coverageRows = selected ? [
    { label: "Intended coverage", rate: 0.9, color: colors.cash },
    { label: "Observed coverage", rate: selected.coverage_90, color: colors.mix },
  ] : [];
  const lossRows = selected ? [
    { label: "Model estimate", rate: selected.mean_predicted_loss, color: colors.qqq },
    { label: "Observed in history", rate: selected.observed_loss_rate, color: colors.spy },
  ] : [];
  const chart = (rows: typeof lossRows) => <ResponsiveContainer width="100%" height={280}>
    <BarChart data={rows} margin={{ top: 8, right: 12, left: 0, bottom: 0 }}>
      <CartesianGrid vertical={false} stroke={colors.grid} />
      <XAxis dataKey="label" height={50} interval={0} tickLine={false} axisLine={{ stroke: colors.axis }}
        tick={({ x, y, payload }: any) => {
          const words = String(payload.value).split(" ");
          return <text x={x} y={y + 12} textAnchor="middle" fill={colors["ink-2"]} fontSize={12}>
            <tspan x={x}>{words.slice(0, 1).join(" ")}</tspan><tspan x={x} dy={16}>{words.slice(1).join(" ")}</tspan>
          </text>;
        }} />
      <YAxis domain={[0, 1]} ticks={[0, 0.25, 0.5, 0.75, 1]} tickFormatter={(v) => pct(v, 0)} axisLine={false} width={52} {...axis(colors)} />
      <Tooltip cursor={{ fill: colors["surface-2"] }} content={(props: any) => <ChartTooltip {...props} valueFormat={(v) => pct(v)} />} />
      <Bar dataKey="rate" name="Share of outcomes" maxBarSize={88} radius={[4, 4, 0, 0]} isAnimationActive={false}>
        {rows.map((row) => <Cell key={row.label} fill={row.color} />)}
      </Bar>
    </BarChart>
  </ResponsiveContainer>;

  return <div className="stack">
    {title}
    <section className="card">
      <span className="badge">Historical study · saved snapshot</span>
      <p>This page tests <b>money left untouched in SPY and QQQ</b>, starting with {money(study.metadata.config.initial)}.
        It does not validate the Treasury-bill allocation or your withdrawal plan.</p>
      <p className="small muted">Price history: {fullDate(study.metadata.price_start)}–{fullDate(study.metadata.price_end)}.
        {" "}Study generated {new Date(study.metadata.generated_at_utc).toLocaleDateString(undefined, { month: "short", day: "numeric", year: "numeric" })}. These are saved research results, not a live forecast.</p>
    </section>
    <div className="filters">
      <label className="filter-group"><span className="filter-label">Tested portfolio</span>
        <select aria-label="Tested portfolio" value={selectedW} onChange={(e) => setWeight(Number(e.target.value))}>
          {weights.map((w) => <option key={w} value={w}>{mixLabel(w)}</option>)}
        </select>
      </label>
      <label className="filter-group"><span className="filter-label">Holding period</span>
        <select aria-label="Validation holding period" value={selectedH} onChange={(e) => setH(Number(e.target.value))}>
          {horizons.map((months) => <option key={months} value={months}>{horizonLabel(months)}</option>)}
        </select>
      </label>
      <span className="small muted">Cash flow: untouched · all equities</span>
    </div>
    {!selected ? <section className="card" role="status">This combination was not part of the saved study. Choose another tested portfolio or holding period.</section> : <>
      <section className="card" aria-label="Selected validation results">
        <h3 className="card-title">What happened for {mixLabel(selectedW)} over {horizonLabel(selectedH)}?</h3>
        <div className="grid grid-3" style={{ marginTop: 16 }}>
          <StatTile label="Average predicted chance of loss" value={pct(selected.mean_predicted_loss)} />
          <StatTile label="Periods that actually lost money" value={pct(selected.observed_loss_rate)} />
          <StatTile label="Outcomes inside the 90% range" value={pct(selected.coverage_90)} note="Compare with the intended 90%" />
        </div>
        <p className="callout" style={{ marginTop: 16 }}>
          {selected.mean_predicted_loss > selected.observed_loss_rate
            ? "Losses occurred less often than the model estimated in these historical periods. The model was conservative in this sample."
            : selected.mean_predicted_loss < selected.observed_loss_rate
              ? "Losses occurred more often than the model estimated in these historical periods. The model understated loss frequency in this sample."
              : "Average predicted and observed loss rates matched in this historical sample."}
          {" "}This does not establish what the chance of loss will be in future markets.
        </p>
        <p>{selected.n_forecasts} monthly starting dates, from {fullDate(selected.first_origin)} to {fullDate(selected.last_origin)}.
          Many periods overlap: only {selected.n_nonoverlapping} can be selected without sharing holding-period dates.</p>
        {selected.coverage_90_ci_low === null || selected.coverage_90_ci_high === null
          ? <p className="callout">There are too few independent historical periods to show a meaningful confidence interval for this setting.</p>
          : <p className="small muted">Approximate 95% uncertainty range for historical coverage: {pct(selected.coverage_90_ci_low)}–{pct(selected.coverage_90_ci_high)}.
            This accounts for overlapping periods using blocks; it is not a range for future investment returns.</p>}
      </section>
      <div className="grid grid-2">
        <ChartCard title="Did the outcome range contain what actually happened?"
          subtitle="A 90% range is intended to contain about 90 out of 100 outcomes. Compare intended and observed coverage."
          table={{ rows: coverageRows, columns: [{ key: "label", label: "Measure" }, { key: "rate", label: "Coverage", format: (v) => pct(v) }] }}>
          {chart(coverageRows)}
          <p className="small muted">{Math.round(selected.coverage_90 * selected.n_forecasts)} of {selected.n_forecasts} outcomes fell inside the range.
            Higher coverage is not automatically better: a very wide range can contain almost everything and still be unhelpful.</p>
        </ChartCard>
        <ChartCard title="Did the estimated chance of loss match history?"
          subtitle="These bars would be closer if the average loss estimate matched the historical loss frequency."
          table={{ rows: lossRows, columns: [{ key: "label", label: "Measure" }, { key: "rate", label: "Loss rate", format: (v) => pct(v) }] }}>
          {chart(lossRows)}
          <p className="small muted">This is an average across the tested periods. Matching averages alone does not prove that every probability estimate was accurate.</p>
        </ChartCard>
      </div>
      <details className="card">
        <summary>See how different probability estimates compared</summary>
        <p>Predictions are grouped into probability bands. Each row compares the model’s average estimate with the observed loss rate in that band.
          Counts are monthly starting dates, not independent trials.</p>
        <DataTable rows={study.reliability.filter((r) => r.horizon_months === selectedH && r.qqq_weight === selectedW)} columns={[
          { key: "mean_predicted_loss", label: "Predicted loss", format: (v) => pct(v) },
          { key: "observed_loss_rate", label: "Observed loss", format: (v) => pct(v) },
          { key: "n_forecasts", label: "Starting dates" },
        ]} />
      </details>
    </>}
    <section className="card">
      <h3 className="card-title">How to interpret this study</h3>
      <ul className="findings" style={{ marginTop: 12 }}>
        <li>At each historical starting date, the model used only earlier prices. It then checked the actual outcome {horizonLabel(selectedH)} later, using 21 trading sessions per month.</li>
        <li>The default study waits about five years before making its first forecast, so it cannot test predictions made at the start of the dot-com crash.</li>
        <li>The price history has been revised over time. This is not a replay of the exact dataset that was available on every historical date.</li>
        <li>The model and study settings were chosen with knowledge of history. Future, untouched data is still needed to judge how well the findings generalize.</li>
        <li>These findings assess the estimates; they do not make the production simulator more accurate or change its recommendations.</li>
      </ul>
      <details style={{ marginTop: 12 }}><summary>How was it tested?</summary>
        <p>Training expanded from the beginning of the price history at every monthly starting date, after at least {study.metadata.config.min_train_sessions} daily returns.
          Each starting date used {study.metadata.config.n_paths.toLocaleString()} simulated futures and the same base model as the simulator.
          Only periods with a known final outcome were scored. Very long horizons have little independent historical evidence.</p>
        <p className="small muted">The detailed notebook also includes withdrawals, contributions, probability scores and checks that future prices cannot change an earlier forecast.
          Those extra cash-flow scenarios are not displayed on this page.</p>
      </details>
    </section>
  </div>;
}
