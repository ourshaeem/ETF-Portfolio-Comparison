// Two history questions a price chart can't answer at a glance: how often a fixed holding
// window lost money (every start date since 1999), and how long a fall kept you underwater.
import { useMemo, useState } from "react";
import {
  Bar, BarChart, CartesianGrid, LabelList, ResponsiveContainer, Scatter, ScatterChart, Tooltip, XAxis, YAxis,
} from "recharts";
import { api, Row } from "../api";
import { useApi } from "../hooks";
import { Colors } from "../theme";
import { months, pct, shortDate, year } from "../format";
import { ChartCard } from "../components/ChartCard";
import { ChartTooltip } from "../components/ChartTooltip";
import { DataTable } from "../components/DataTable";
import { Legend } from "../components/Legend";
import { Segmented } from "../components/Segmented";
import { StatTile } from "../components/StatTile";
import { TimeLineChart } from "../components/TimeLineChart";
import { axis, categoryTick, pctTicks } from "../chart";

const WINDOWS = ["3M", "6M", "1Y", "3Y", "5Y", "10Y"] as const;
type Win = (typeof WINDOWS)[number];
const WINDOW_LONG: Record<Win, string> = {
  "3M": "3-month", "6M": "6-month", "1Y": "1-year", "3Y": "3-year", "5Y": "5-year", "10Y": "10-year",
};

export function HoldingWindows({ colors }: { colors: Colors }) {
  const [win, setWin] = useState<Win>("6M");
  const stats = useApi(api.windows);
  const series = useApi(() => api.windowSeries(win, ["SPY", "QQQ"]), [win]);

  const h2h = stats.data?.head_to_head.find((r) => r.window_label === win);
  const get = (sym: string, w: string) => stats.data?.stats.find((r) => r.symbol === sym && r.window_label === w);
  const spy = get("SPY", win), qqq = get("QQQ", win);
  const lossRows = WINDOWS.map((w) => ({ label: w, SPY: get("SPY", w)?.pct_negative, QQQ: get("QQQ", w)?.pct_negative }));
  const lossTicks = pctTicks(Math.max(0, ...lossRows.flatMap((r) => [r.SPY ?? 0, r.QQQ ?? 0])));

  const rolling = useMemo(() => {
    const byDate = new Map<string, Row>();
    for (const r of series.data ?? []) {
      const row = byDate.get(r.window_end) ?? { date: r.window_end };
      row[r.symbol] = r.window_return;
      byDate.set(r.window_end, row);
    }
    return [...byDate.values()].sort((a, b) => (a.date < b.date ? -1 : 1));
  }, [series.data]);

  const etfs = [{ key: "SPY", label: "SPY", color: colors.spy }, { key: "QQQ", label: "QQQ", color: colors.qqq }];

  return (
    <>
      <div className="section-break">
        <h2 className="section-title">Hold for a fixed window: how often did you lose money?</h2>
        <p className="section-sub">
          The growth chart above shows one start date. This counts every start date since 1999, each held untouched for the
          window you pick: how often QQQ beat SPY, and how often each one ended below what you put in.
        </p>
      </div>
      <div className="filters">
        <div className="filter-group">
          <span className="filter-label">Holding window</span>
          <Segmented label="Holding window" value={win} onChange={setWin} options={WINDOWS.map((w) => ({ value: w, label: w }))} />
        </div>
      </div>
      {h2h && <p className="callout" style={{ margin: 0 }}>{h2h.headline}</p>}
      {h2h && spy && qqq && (
        <section className={`card grid grid-4 ${stats.loading ? "loading" : ""}`}>
          <StatTile label="QQQ beat SPY" value={pct(h2h.pct_qqq_beats_spy, 0)} note={`of ${h2h.n_windows.toLocaleString()} ${WINDOW_LONG[win]} holds`} />
          <StatTile label="QQQ lost money" value={pct(qqq.pct_negative, 0)} note={`1-in-20 worst: ${pct(qqq.p05_return, 0)} · worst ever ${pct(qqq.worst_return, 0)}`} />
          <StatTile label="SPY lost money" value={pct(spy.pct_negative, 0)} note={`1-in-20 worst: ${pct(spy.p05_return, 0)} · worst ever ${pct(spy.worst_return, 0)}`} />
          <StatTile label="Both lost money" value={pct(h2h.pct_both_lose, 0)} note="Splitting between them didn't help in these" />
        </section>
      )}
      <div className="grid grid-2">
        <ChartCard title="Share of holds that lost money, by window"
                   subtitle={`Shorter holds lose more often · ${win} highlighted; its numbers are in the tiles above`}
                   legend={<Legend items={etfs.map((e) => ({ label: e.label, color: e.color, shape: "box" }))} />}
                   loading={stats.loading}
                   table={{ rows: lossRows, columns: [
                     { key: "label", label: "Window" }, { key: "SPY", label: "SPY lost money", format: (v) => pct(v, 1) },
                     { key: "QQQ", label: "QQQ lost money", format: (v) => pct(v, 1) }] }}>
          <ResponsiveContainer width="100%" height={280}>
            <BarChart data={lossRows} barGap={2} barCategoryGap="28%" margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
              <CartesianGrid vertical={false} stroke={colors.grid} />
              <XAxis dataKey="label" axisLine={{ stroke: colors.axis }} tickLine={false} tick={categoryTick(win, colors)} />
              <YAxis tickFormatter={(v) => pct(v, 0)} axisLine={false} width={48} domain={[0, lossTicks.at(-1)!]} ticks={lossTicks} {...axis(colors)} />
              <Tooltip cursor={{ fill: colors["surface-2"] }}
                       content={(p: any) => <ChartTooltip {...p} labelFormat={(l) => `${l} holds that lost money`} valueFormat={(v) => pct(v, 1)} />} />
              {etfs.map((e) => (
                <Bar key={e.key} dataKey={e.key} name={e.label} fill={e.color} radius={[4, 4, 0, 0]} maxBarSize={24} isAnimationActive={false} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
        <ChartCard title={`Return of every ${WINDOW_LONG[win]} hold since 1999`}
                   subtitle="Plotted on the day each hold ends; below the zero line is a loss"
                   legend={<Legend items={etfs.map((e) => ({ label: e.label, color: e.color }))} />}
                   loading={series.loading}
                   table={{ rows: rolling, columns: [
                     { key: "date", label: "Hold ends" }, { key: "SPY", label: "SPY", format: (v) => pct(v, 1) },
                     { key: "QQQ", label: "QQQ", format: (v) => pct(v, 1) }] }}>
          <TimeLineChart data={rolling} series={etfs} colors={colors} yFormat={(v) => pct(v, 0)} referenceY={0} height={280} />
        </ChartCard>
      </div>
    </>
  );
}

/** Dot with a surface ring and a 24px transparent hit area; hollow = not yet recovered. */
function EpisodeDot(color: string, surface: string) {
  return (p: any) => (
    <g>
      <circle cx={p.cx} cy={p.cy} r={12} fill="transparent" />
      <circle cx={p.cx} cy={p.cy} r={5} fill={p.payload.recovered ? color : surface} stroke={p.payload.recovered ? surface : color}
              strokeWidth={2} />
    </g>
  );
}

export function Underwater({ colors }: { colors: Colors }) {
  const rec = useApi(api.recovery);
  const kpi = (s: string) => rec.data?.kpi.find((k) => k.symbol === s);
  const eps = (rec.data?.episodes ?? []).filter((e) => e.symbol === "SPY" || e.symbol === "QQQ")
    .map((e): Row => ({ ...e, years: e.months_underwater / 12, tag: e.months_underwater >= 48 ? `${e.symbol} ${year(e.peak_date)}–${e.recovery_date ? year(e.recovery_date) : "now"}` : "" }));
  const longest = (s: string) => {
    const k = kpi(s);
    return k && eps.find((e) => e.symbol === s && Math.abs(e.months_underwater - k.max_months_underwater) < 0.05);
  };
  const q = kpi("QQQ"), s = kpi("SPY"), ql = longest("QQQ"), sl = longest("SPY");
  const deepest = [...eps].sort((a, b) => b.depth - a.depth);

  return (
    <>
      <div className="section-break">
        <h2 className="section-title">Stuck underwater: how long until you break even?</h2>
        <p className="section-sub">
          Buy at a peak and the question is how long until you're back to even. These are every fall of 10% or more since 1999,
          from the previous high to the day it was regained.
        </p>
      </div>
      {q && s && (
        <section className={`card grid grid-4 ${rec.loading ? "loading" : ""}`}>
          <StatTile label="QQQ: longest wait to break even" value={months(q.max_months_underwater)}
                    note={ql ? `${shortDate(ql.peak_date)} peak → ${ql.recovery_date ? shortDate(ql.recovery_date) : "not yet"}, fell ${pct(ql.depth, 0)}` : undefined} />
          <StatTile label="SPY: longest wait to break even" value={months(s.max_months_underwater)}
                    note={sl ? `${shortDate(sl.peak_date)} peak → ${sl.recovery_date ? shortDate(sl.recovery_date) : "not yet"}, fell ${pct(sl.depth, 0)}` : undefined} />
          <StatTile label="Typical 10%+ fall: time to recover" value={`QQQ ${months(q.median_months_underwater_10pct)} · SPY ${months(s.median_months_underwater_10pct)}`}
                    note={`QQQ fell 10%+ ${q.n_drawdowns_10pct} times, SPY ${s.n_drawdowns_10pct} times`} />
          <StatTile label="Below the last high today" value={`QQQ ${pct(q.current_drawdown, 0)} · SPY ${pct(s.current_drawdown, 0)}`}
                    note="How far each sits under its record close" />
        </section>
      )}
      <div className="grid grid-2">
        <ChartCard title="Every 10%+ fall: how deep vs how long underwater"
                   subtitle="Most falls are back to even within 2 years; the crashes of 2000 and 2008 took 5 to 15. Hollow dots haven't recovered yet"
                   legend={<Legend items={[{ label: "SPY", color: colors.spy, shape: "box" }, { label: "QQQ", color: colors.qqq, shape: "box" }]} />}
                   loading={rec.loading}
                   table={{ rows: deepest, columns: [
                     { key: "symbol", label: "ETF" }, { key: "peak_date", label: "Peak", format: shortDate },
                     { key: "depth", label: "Fall", format: (v) => pct(v, 0) },
                     { key: "months_underwater", label: "Underwater", format: (v, r) => `${months(v)}${r.recovered ? "" : " so far"}` }] }}>
          <ResponsiveContainer width="100%" height={300}>
            <ScatterChart margin={{ top: 16, right: 24, bottom: 0, left: 4 }}>
              <CartesianGrid vertical={false} stroke={colors.grid} />
              <XAxis type="number" dataKey="depth" name="Fall" domain={[0.1, 0.9]} ticks={[0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9]}
                     tickFormatter={(v) => `−${pct(v, 0)}`} axisLine={{ stroke: colors.axis }} {...axis(colors)} />
              <YAxis type="number" dataKey="years" name="Years underwater" domain={[0, 15]} ticks={[0, 3, 6, 9, 12, 15]}
                     tickFormatter={(v) => `${v} yrs`} axisLine={false} width={52} {...axis(colors)} />
              <Tooltip cursor={false}
                       content={(p: any) => {
                         const e = p.active && p.payload?.[0]?.payload;
                         if (!e) return null;
                         return (
                           <div className="tt">
                             <div className="tt-row"><strong>{e.symbol} fell {pct(e.depth, 0)}</strong></div>
                             <div className="tt-title">Peak {shortDate(e.peak_date)} · bottom {shortDate(e.trough_date)}</div>
                             <div className="tt-title">{e.recovered ? `Back to even ${shortDate(e.recovery_date)}, ${months(e.months_underwater)} later` : `Not yet recovered: ${months(e.months_underwater)} so far`}</div>
                           </div>
                         );
                       }} />
              {[{ sym: "SPY", color: colors.spy }, { sym: "QQQ", color: colors.qqq }].map(({ sym, color }) => {
                const data = eps.filter((e) => e.symbol === sym);
                return (
                  <Scatter key={sym} name={sym} data={data} shape={EpisodeDot(color, colors.surface)} isAnimationActive={false}>
                    {/* Direct-label only the long waits; labels sit beside the dot, flipped left near the right edge */}
                    <LabelList dataKey="tag" content={(p: any) => {
                      if (!p.value) return null;
                      const left = (data[p.index]?.depth ?? 0) > 0.6;
                      return <text x={p.x + (left ? -10 : 10)} y={p.y + 4} textAnchor={left ? "end" : "start"} fill={colors["ink-2"]} fontSize={11}>{p.value}</text>;
                    }} />
                  </Scatter>
                );
              })}
            </ScatterChart>
          </ResponsiveContainer>
        </ChartCard>
        <section className={`card ${rec.loading ? "loading" : ""}`}>
          <div className="card-head">
            <div>
              <h3 className="card-title">The deepest falls, peak to break-even</h3>
              <p className="card-sub">SPY and QQQ, deepest first. "Underwater" is the time from the old high until it was regained.</p>
            </div>
          </div>
          <DataTable rows={deepest} maxRows={60} columns={[
            { key: "symbol", label: "" },
            { key: "peak_date", label: "Peak", format: shortDate },
            { key: "trough_date", label: "Bottom", format: shortDate },
            { key: "recovery_date", label: "Back to even", format: (v) => (v ? shortDate(v) : "Not yet") },
            { key: "depth", label: "Fall", format: (v) => pct(v, 0) },
            { key: "months_to_trough", label: "To bottom", format: (v) => months(v) },
            { key: "months_underwater", label: "Underwater", format: (v, r) => `${months(v)}${r.recovered ? "" : " so far"}` },
          ]} />
        </section>
      </div>
    </>
  );
}
