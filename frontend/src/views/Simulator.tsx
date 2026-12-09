import { useEffect, useMemo, useState } from "react";
import {
  Area, Bar, BarChart, CartesianGrid, Cell, ComposedChart, Line, LineChart, ReferenceLine,
  ResponsiveContainer, Tooltip, XAxis, YAxis,
} from "recharts";
import { api, Row } from "../api";
import { useCachedApi } from "../useCachedApi";
import { Colors } from "../theme";
import { money, moneyCompact, pct, signedMoney } from "../format";
import { FLOOR, FLOWS, HORIZONS, horizonLong, horizonShort } from "../goals";
import { axis, categoryTick, moneyTicks, pctTicks } from "../chart";
import { ChartCard } from "../components/ChartCard";
import { ChartTooltip } from "../components/ChartTooltip";
import { Legend } from "../components/Legend";
import { Segmented } from "../components/Segmented";
import { StatTile } from "../components/StatTile";

const near = (a: number, b: number) => Math.abs(a - b) < 1e-6;

type Metric = "prob_loss" | "prob_below_floor" | "prob_depleted";
const METRICS: { value: Metric; label: string; title: string; long: string }[] = [
  { value: "prob_loss", label: "Underwater", title: "chance you're underwater", long: "is below what you put in" },
  { value: "prob_below_floor", label: "Under $25K", title: "chance it has dipped under $25K", long: `has dipped under ${money(FLOOR)}` },
  { value: "prob_depleted", label: "Empty", title: "chance it has run out", long: "has run out of money" },
];

export const mixLabel = (w: number) =>
  w >= 0.995 ? "100% QQQ" : w <= 0.005 ? "100% SPY" : `${pct(w, 0)} QQQ / ${pct(1 - w, 0)} SPY`;

const flowPhrase = (wd: number) =>
  wd === 0 ? "left untouched" : wd > 0 ? `taking ${money(wd)} out a month` : `adding ${money(-wd)} a month`;

/** Deep links from the Overview: #simulator?h=3&wd=0&w=100 */
function fromHash(key: string, allowed: number[], fallback: number): number {
  const q = new URLSearchParams(location.hash.split("?")[1] ?? "");
  const v = Number(q.get(key));
  return q.has(key) && allowed.includes(v) ? v : fallback;
}

function monthTicks(h: number): number[] {
  const step = h <= 6 ? 1 : h <= 12 ? 3 : h <= 36 ? 6 : 12;
  return Array.from({ length: h / step + 1 }, (_, i) => i * step);
}

/** The plain-English answer: chance of loss, worth it over T-bills, and the drain. */
function story(row: Row, spy: Row | undefined, qqq: Row | undefined, h: number, wd: number, w: number,
               tbillFloor: number | null, tbillEmpty: number | null): string[] {
  const out: string[] = [];
  const when = horizonLong(h);
  out.push(
    `${mixLabel(w)}, ${flowPhrase(wd)} for ${when}: ${pct(row.prob_loss, 0)} chance you end up with less than you put in` +
    (spy && qqq ? ` (all-SPY ${pct(spy.prob_loss, 0)}, all-QQQ ${pct(qqq.prob_loss, 0)}).` : "."),
  );
  const gain = row.median_gain_vs_tbills, bad = row.bad_case_loss;
  const tbillGain = row.tbill_wealth - row.net_cash_in;
  if (gain <= 0) {
    out.push(`T-bills would pay a certain ${money(tbillGain)}, and the typical outcome doesn't even beat that.`);
  } else if (bad > 0) {
    const ratio = bad / gain;
    out.push(
      `T-bills would pay a certain ${money(tbillGain)}. The typical outcome beats that by ${money(gain)}, but a 1-in-20 bad case ends ` +
      `${money(bad)} behind: ${ratio >= 1.5 ? `${Math.round(ratio)} times` : ratio >= 0.95 ? "about the same as" : `${pct(ratio, 0)} of`} the typical gain.`,
    );
  } else {
    out.push(`The typical outcome beats T-bills by ${money(gain)}, and even a 1-in-20 bad case ends ahead of what you put in.`);
  }
  if (wd > 0) {
    out.push(row.prob_below_floor < 0.005
      ? `Over ${when}, ${money(wd)} a month barely dents the balance: practically no path dips under ${money(FLOOR)}.`
      : `Taking ${money(wd)} a month, the balance dips under ${money(FLOOR)} in ${pct(row.prob_below_floor, 0)} of paths` +
        `${row.prob_depleted >= 0.005 ? ` and runs out in ${pct(row.prob_depleted, 0)}` : ""} by month ${h}.`);
    if (tbillFloor != null && tbillFloor <= 60) {
      out.push(
        `The withdrawals outpace T-bill interest: even a risk-free account dips under ${money(FLOOR)} in month ${tbillFloor}` +
        `${tbillEmpty != null && tbillEmpty <= 60 ? ` and runs out in month ${tbillEmpty}` : ""}.`,
      );
    }
  }
  return out;
}

export function Simulator({ colors }: { colors: Colors }) {
  const [h, setH] = useState(() => fromHash("h", HORIZONS.map((x) => x.value), 6));
  const [wd, setWd] = useState(() => fromHash("wd", FLOWS.map((x) => x.value), 0));
  const [wPct, setWPct] = useState(() => fromHash("w", Array.from({ length: 21 }, (_, i) => i * 5), 50));
  const w = wPct / 100;
  const [metric, setMetric] = useState<Metric>(wd > 0 ? "prob_below_floor" : "prob_loss");
  useEffect(() => setMetric(wd > 0 ? "prob_below_floor" : "prob_loss"), [wd]);

  const horizons = useCachedApi("sim:horizons", api.simHorizons);
  const windows = useCachedApi("history:windows", api.windows);
  const fan = useCachedApi(`sim:fan:${w}:${wd}`, (signal) => api.simFan(w, wd, signal), 300, w);
  const hist = useCachedApi(`sim:hist:${w}:${wd}:${h}`, (signal) => api.simHistogram(w, wd, h, signal), 300, w);
  const months = useCachedApi(`sim:months:${w}:${wd}`, (signal) => api.simMonths(wd, [...new Set([0, 1, w])], signal), 300, w);
  const requests = [
    { ...horizons, label: "Horizon summary" }, { ...windows, label: "Historical windows" },
    { ...fan, label: "Balance chart" }, { ...hist, label: "Outcome histogram" }, { ...months, label: "Monthly risk" },
  ];
  const updating = requests.some((request) => request.loading);
  const failed = requests.filter((request) => request.error);

  const at = (q: number, hm: number) =>
    horizons.data?.find((r) => near(r.qqq_weight, q) && r.monthly_withdrawal === wd && r.horizon_months === hm);
  const row = at(w, h), spyRow = at(0, h), qqqRow = at(1, h);
  const errors = failed.map((request) => `${request.label}: ${request.error}`).join("; ");
  const noData = !horizons.data?.length;
  const settledMessage = failed.length ? `Some results could not load. ${errors}` : updating ? ""
    : noData ? "Simulation results are not available yet. The data pipeline may still be running."
    : !row ? "No results for this combination. Choose another mix, cash flow, or horizon."
    : `Results ready · ${mixLabel(w)} · ${horizonLong(h)}`;
  // Announce only a settled result/error, including when cached slider positions
  // update instantly. Visual progress remains immediate and outside the live region.
  const [announcement, setAnnouncement] = useState("");
  useEffect(() => {
    setAnnouncement("");
    if (!settledMessage) return;
    const timer = setTimeout(() => setAnnouncement(settledMessage), 300);
    return () => clearTimeout(timer);
  }, [settledMessage, w, wd, h]);
  const showMix = w > 0.005 && w < 0.995;
  const past = windows.data?.head_to_head.find((r) => r.window_label === horizonShort(h));

  // The same plan held in T-bills: first month-end under the floor / at zero.
  const monthEnds = (fan.data ?? []).filter((r) => Number.isInteger(r.months_ahead));
  const tbillFloor = monthEnds.find((r) => r.tbill != null && r.tbill < FLOOR)?.months_ahead ?? null;
  const tbillEmpty = monthEnds.find((r) => r.tbill != null && r.tbill <= 0.5)?.months_ahead ?? null;

  // Short goals keep the 5-day detail; from 1 year up, month-end points only (post-cash-flow
  // balances), so withdrawals read as a smooth decline instead of a sawtooth.
  const fanRows: Row[] = (fan.data ?? []).filter((r) => r.months_ahead <= h + 1e-9 && (h < 12 || Number.isInteger(r.months_ahead))).map((r) => ({
    ...r, m: r.months_ahead, band90: [r.p05, r.p95], band50: [r.p25, r.p75],
  }));
  // Draw the $25K floor (and start the axis at $0) only when the bad paths get near it.
  const showFloor = wd > 0 && fanRows.some((r) => r.p05 < FLOOR * 1.5);
  const bins = hist.data ?? [];
  const zoneColor = (z: string) => (z.includes("floor") ? colors["bad-text"] : z.startsWith("Under") ? colors.muted : colors.mix);
  const zones = [...new Set(bins.map((b) => b.zone))];
  const binLo = bins[0]?.bin_lo ?? 0, binHi = bins.at(-1)?.bin_hi ?? 100_000;

  const byHorizon = HORIZONS.map((x) => ({
    label: x.label, spy: at(0, x.value)?.prob_loss, qqq: at(1, x.value)?.prob_loss, mix: at(w, x.value)?.prob_loss,
  }));
  const lossTicks = pctTicks(Math.max(0, ...byHorizon.flatMap((r) => [r.spy ?? 0, r.qqq ?? 0, r.mix ?? 0])));
  const selected = byHorizon.find((r) => r.label === horizonShort(h));

  const monthRows = useMemo(() => {
    const m = new Map<number, Row>();
    for (const r of months.data ?? []) {
      const row = m.get(r.month) ?? { month: r.month };
      row[near(r.qqq_weight, 0) ? "spy" : near(r.qqq_weight, 1) ? "qqq" : "mix"] = r[metric];
      m.set(r.month, row);
    }
    return [...m.values()].sort((a, b) => a.month - b.month);
  }, [months.data, metric]);
  const metricInfo = METRICS.find((m) => m.value === metric)!;
  const badCase = (key: string) => monthRows.find((r) => r.month > 0 && (r[key] ?? 0) >= 0.05)?.month ?? null;
  const atGoal = monthRows.find((r) => r.month === h);
  const monthTicksY = pctTicks(Math.max(0, ...monthRows.flatMap((r) => [r.spy ?? 0, r.qqq ?? 0, r.mix ?? 0])));

  const shortName = (key: string) => (key === "spy" ? "all-SPY" : key === "qqq" ? "all-QQQ" : "your mix");
  const seriesDefs = [
    { key: "spy", label: "All SPY", color: colors.spy },
    { key: "qqq", label: "All QQQ", color: colors.qqq },
    ...(showMix ? [{ key: "mix", label: `Your mix (${pct(w, 0)} QQQ)`, color: colors.mix }] : []),
  ];
  const seriesLegend = <Legend items={seriesDefs.map((s) => ({ label: s.label, color: s.color, shape: "box" as const }))} />;
  const lineLegend = <Legend items={seriesDefs.map((s) => ({ label: s.label, color: s.color }))} />;

  return (
    <div className="stack">
      <div>
        <h2 className="section-title">Investor simulator: your timeline, your cash flows</h2>
        <p className="section-sub">
          A price chart shows where SPY and QQQ have been. It can't tell you the odds of losing money if you need the cash in
          6 months, or how fast monthly withdrawals drain each one. Pick how long the $50,000 stays invested and what you do
          each month. 10,000 simulated futures per mix give the answer, measured against the sure thing: T-bills.
        </p>
      </div>

      <div className="filters">
        <div className="filter-group">
          <span className="filter-label">Need the money in</span>
          <Segmented label="Horizon" value={h} onChange={setH} options={HORIZONS.map((x) => ({ value: x.value, label: x.label }))} />
        </div>
        <div className="filter-group">
          <span className="filter-label">Each month</span>
          <Segmented label="Monthly cash flow" value={wd} onChange={setWd} options={FLOWS.map((x) => ({ value: x.value, label: x.label }))} />
        </div>
        <label className="filter-group">
          <span className="filter-label">Your mix</span>
          <input type="range" min={0} max={100} step={5} value={wPct} onChange={(e) => setWPct(Number(e.target.value))} />
          <b style={{ minWidth: 150 }}>{wPct}% QQQ / {100 - wPct}% SPY</b>
        </label>
      </div>

      <div className="sim-status">
        {failed.length > 0 ? (
          <><span className="down">{settledMessage}</span>{" "}
            <button className="link-btn" onClick={() => failed.forEach((request) => request.retry())}>Retry</button></>
        ) : updating ? `Updating results for ${mixLabel(w)}…` : noData
          ? <>Simulation results are not available yet. If this is the first startup, the data pipeline may still be running.{" "}
              <button className="link-btn" onClick={() => requests.forEach((request) => request.retry())}>Check again</button></>
          : settledMessage}
      </div>
      <span className="sr-only" role="status" aria-live="polite">
        {!updating && announcement === settledMessage ? announcement : ""}
      </span>
      {row && (
        <section className={`card ${horizons.loading ? "loading" : ""}`}>
          <div className="grid grid-2" style={{ alignItems: "center" }}>
            <div className="stack" style={{ gap: 12 }}>
              <StatTile hero label="Chance you end up with less than you put in" value={pct(row.prob_loss, 0)}
                        note={wd > 0 ? "Cash you took out counts as yours, so only bad returns count as a loss"
                          : wd < 0 ? `You put in ${money(row.net_cash_in)} in total by month ${h}` : `After ${horizonLong(h)}, ${mixLabel(w)}`} />
              <div className="callout" style={{ margin: 0 }}>
                {story(row, spyRow, qqqRow, h, wd, w, tbillFloor, tbillEmpty).map((s, i) => <p key={i} style={{ margin: i ? "6px 0 0" : 0 }}>{s}</p>)}
              </div>
            </div>
            <div className="grid grid-2">
              <StatTile label="T-bills instead (no risk)" value={money(row.tbill_wealth)}
                        note={`${signedMoney(row.tbill_wealth - row.net_cash_in)} guaranteed${wd > 0 ? ", incl. cash taken out" : ""}`} />
              <StatTile label="Typical outcome (median)" value={money(row.wealth_p50)}
                        note={`${signedMoney(row.median_gain_vs_tbills)} vs T-bills`} />
              <StatTile label="1-in-20 bad case" value={money(row.wealth_p05)}
                        note={row.bad_case_loss > 0 ? `${money(row.bad_case_loss)} less than you put in` : "Still ahead of what you put in"} />
              {wd > 0 ? (
                <StatTile label={`Dips under ${money(FLOOR)}`} value={pct(row.prob_below_floor, 0)}
                          note={row.prob_depleted < 0.0005 ? "No path runs out of money" : `Runs out completely: ${pct(row.prob_depleted, row.prob_depleted < 0.01 ? 1 : 0)} of paths`} />
              ) : past ? (
                <StatTile label={`Real ${horizonShort(h)} holds that lost money`} value={`QQQ ${pct(past.pct_qqq_loses, 0)} · SPY ${pct(past.pct_spy_loses, 0)}`}
                          note="Every start date since 1999. The model assumes bell-curve returns, so it is more cautious than history over short holds" />
              ) : null}
            </div>
          </div>
        </section>
      )}

      <div className="grid grid-2">
        <ChartCard title={`Your balance over ${horizonLong(h)}`}
                   subtitle={`${mixLabel(w)} · ${FLOWS.find((f) => f.value === wd)!.label.toLowerCase()} · bands hold 50% and 90% of paths`}
                   legend={<Legend items={[
                     { label: "Median", color: colors.mix },
                     { label: "Middle 50%", color: colors.mix + "66", shape: "box" },
                     { label: "90% of outcomes", color: colors.mix + "33", shape: "box" },
                     { label: "T-bills (certain)", color: colors.cash },
                   ]} />}
                   loading={fan.loading}
                   table={{ rows: fanRows, columns: [
                     { key: "m", label: "Month", format: (v) => v.toFixed(1) },
                     { key: "p05", label: "5th", format: money }, { key: "p25", label: "25th", format: money },
                     { key: "p50", label: "Median", format: money }, { key: "p75", label: "75th", format: money },
                     { key: "p95", label: "95th", format: money }, { key: "tbill", label: "T-bills", format: money }] }}>
          <ResponsiveContainer width="100%" height={300}>
            <ComposedChart data={fanRows} margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
              <CartesianGrid vertical={false} stroke={colors.grid} />
              <XAxis dataKey="m" type="number" domain={[0, h]} ticks={monthTicks(h)}
                     tickFormatter={(v) => (v === 0 ? "Now" : `${v} mo`)} axisLine={{ stroke: colors.axis }} {...axis(colors)} />
              <YAxis tickFormatter={moneyCompact} axisLine={false} width={64} domain={showFloor ? [0, "auto"] : ["auto", "auto"]} {...axis(colors)} />
              <ReferenceLine y={50_000} stroke={colors.axis} />
              {showFloor && <ReferenceLine y={FLOOR} stroke={colors["ink-2"]}
                                        label={{ value: "$25K floor", position: "insideBottomLeft", fill: colors["ink-2"], fontSize: 12 }} />}
              <Tooltip cursor={{ stroke: colors["ink-2"], strokeWidth: 1 }}
                       content={(p: any) => <ChartTooltip {...p} labelFormat={(l) => `Month ${Number(l).toFixed(1)}`} valueFormat={(v) => moneyCompact(v)} />} />
              <Area dataKey="band90" name="90% of outcomes" stroke="none" fill={colors.mix} fillOpacity={0.2} isAnimationActive={false} />
              <Area dataKey="band50" name="Middle 50%" stroke="none" fill={colors.mix} fillOpacity={0.4} isAnimationActive={false} />
              <Line dataKey="p50" name="Median" stroke={colors.mix} strokeWidth={2} dot={false} isAnimationActive={false} />
              <Line dataKey="tbill" name="T-bills" stroke={colors.cash} strokeWidth={2} dot={false} isAnimationActive={false} />
            </ComposedChart>
          </ResponsiveContainer>
        </ChartCard>

        <ChartCard title={`Where the 10,000 paths end after ${horizonLong(h)}`}
                   subtitle={wd > 0 ? "Account balance after withdrawals; red bars are under the $25,000 safety floor" : "Account balance; gray bars end below $50,000"}
                   legend={<Legend items={zones.map((z) => ({ label: z, color: zoneColor(z), shape: "box" }))} />}
                   loading={hist.loading}
                   table={{ rows: bins, columns: [
                     { key: "bin_lo", label: "From", format: money }, { key: "bin_hi", label: "To", format: money },
                     { key: "n_paths", label: "Paths" }, { key: "share_of_paths", label: "Share", format: (v) => pct(v, 1) },
                     { key: "zone", label: "Zone" }] }}>
          <ResponsiveContainer width="100%" height={300}>
            <BarChart data={bins} barCategoryGap={2} margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
              <CartesianGrid vertical={false} stroke={colors.grid} />
              <XAxis dataKey="bin_mid" type="number" tickFormatter={moneyCompact} domain={[binLo, binHi]}
                     ticks={moneyTicks(binLo, binHi)} axisLine={{ stroke: colors.axis }} {...axis(colors)} />
              <YAxis tickFormatter={(v) => pct(v, 0)} axisLine={false} width={48} {...axis(colors)} />
              {wd > 0 && binLo < FLOOR && binHi > FLOOR && (
                <ReferenceLine x={FLOOR} stroke={colors["ink-2"]} label={{ value: "$25K floor", fill: colors["ink-2"], fontSize: 12, position: "insideTopRight" }} />
              )}
              {wd <= 0 && binLo < 50_000 && binHi > 50_000 && (
                <ReferenceLine x={50_000} stroke={colors["ink-2"]} label={{ value: "$50K start", fill: colors["ink-2"], fontSize: 12, position: "insideTopRight" }} />
              )}
              <Tooltip cursor={{ fill: colors["surface-2"] }}
                       content={(p: any) => p.active && p.payload?.[0] ? (
                         <div className="tt">
                           <div className="tt-row"><strong>{pct(p.payload[0].payload.share_of_paths, 1)} of paths</strong></div>
                           <div className="tt-title">{money(p.payload[0].payload.bin_lo)} – {money(p.payload[0].payload.bin_hi)}</div>
                         </div>) : null} />
              <Bar dataKey="share_of_paths" radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={false}>
                {bins.map((b, i) => <Cell key={i} fill={zoneColor(b.zone)} />)}
              </Bar>
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
      </div>

      <div className="grid grid-2">
        <ChartCard title="Chance of ending with less than you put in, by horizon"
                   subtitle={`${FLOWS.find((f) => f.value === wd)!.label} · T-bills: 0% at every horizon`}
                   legend={seriesLegend} loading={horizons.loading}
                   table={{ rows: byHorizon, columns: [
                     { key: "label", label: "Horizon" }, { key: "spy", label: "All SPY", format: (v) => pct(v, 1) },
                     { key: "qqq", label: "All QQQ", format: (v) => pct(v, 1) },
                     ...(showMix ? [{ key: "mix", label: "Your mix", format: (v: any) => pct(v, 1) }] : [])] }}>
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={byHorizon} barGap={2} barCategoryGap="22%" margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
              <CartesianGrid vertical={false} stroke={colors.grid} />
              <XAxis dataKey="label" axisLine={{ stroke: colors.axis }} tickLine={false} tick={categoryTick(horizonShort(h), colors)} />
              <YAxis tickFormatter={(v) => pct(v, 0)} axisLine={false} width={48} domain={[0, lossTicks.at(-1)!]} ticks={lossTicks} {...axis(colors)} />
              <Tooltip cursor={{ fill: colors["surface-2"] }}
                       content={(p: any) => <ChartTooltip {...p} labelFormat={(l) => `${l} horizon`} valueFormat={(v) => pct(v, 1)} />} />
              {seriesDefs.map((s) => (
                <Bar key={s.key} dataKey={s.key} name={s.label} fill={s.color} radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={false} />
              ))}
            </BarChart>
          </ResponsiveContainer>
          {selected && (
            <p className="small muted" style={{ margin: "8px 0 0" }}>
              Your {horizonShort(h)} goal: {seriesDefs.map((s) => `${shortName(s.key)} ${pct((selected as Row)[s.key], 0)}`).join(" · ")}.
              {" "}The longer the money can stay put, the less likely a loss: short holds are close to a coin flip.
            </p>
          )}
        </ChartCard>

        <ChartCard title={`Month by month: ${metricInfo.title}`}
                   subtitle={`${FLOWS.find((f) => f.value === wd)!.label} · the line marks your ${horizonShort(h)} goal`}
                   actions={<Segmented label="Measure" value={metric} onChange={setMetric} options={METRICS.map((m) => ({ value: m.value, label: m.label }))} />}
                   legend={lineLegend} loading={months.loading}
                   table={{ rows: monthRows, columns: [
                     { key: "month", label: "Month" },
                     ...seriesDefs.map((s) => ({ key: s.key, label: s.label, format: (v: any) => pct(v, 1) }))] }}>
          <ResponsiveContainer width="100%" height={240}>
            <LineChart data={monthRows} margin={{ top: 16, right: 16, bottom: 0, left: 4 }}>
              <CartesianGrid vertical={false} stroke={colors.grid} />
              <XAxis dataKey="month" type="number" domain={[0, 60]} ticks={[0, 12, 24, 36, 48, 60]}
                     tickFormatter={(v) => (v === 0 ? "Now" : `${v} mo`)} axisLine={{ stroke: colors.axis }} {...axis(colors)} />
              <YAxis tickFormatter={(v) => pct(v, 0)} axisLine={false} width={48} domain={[0, monthTicksY.at(-1)!]} ticks={monthTicksY} {...axis(colors)} />
              <ReferenceLine x={h} stroke={colors["ink-2"]}
                             label={{ value: "Your goal", position: h >= 48 ? "insideTopRight" : "insideTopLeft", fill: colors["ink-2"], fontSize: 12 }} />
              <Tooltip cursor={{ stroke: colors["ink-2"], strokeWidth: 1 }}
                       content={(p: any) => <ChartTooltip {...p} labelFormat={(l) => `Month ${l}`} valueFormat={(v) => pct(v, 1)} />} />
              {seriesDefs.map((s) => (
                <Line key={s.key} dataKey={s.key} name={s.label} stroke={s.color} strokeWidth={2} dot={false}
                      activeDot={{ r: 4, stroke: colors.surface, strokeWidth: 2 }} isAnimationActive={false} />
              ))}
            </LineChart>
          </ResponsiveContainer>
          <p className="small muted" style={{ margin: "8px 0 0" }}>
            {months.data && (metric === "prob_loss"
              ? atGoal && <>At your {horizonShort(h)} goal: {seriesDefs.map((s) => `${shortName(s.key)} ${pct(atGoal[s.key], 0)}`).join(" · ")}.</>
              : <>In a 1-in-20 bad market the account {metricInfo.long}:{" "}
                  {seriesDefs.map((s) => {
                    const m = badCase(s.key);
                    return `${shortName(s.key)} ${m == null ? "not within 5 years" : `by month ${m}`}`;
                  }).join(", ")}.
                  {wd > 0 && " Bigger swings mean a bad early stretch forces you to sell more shares at low prices: sequence-of-returns risk."}</>)}
          </p>
        </ChartCard>
      </div>
    </div>
  );
}
