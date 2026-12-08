import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, Row } from "../api";
import { useApi, useDebounced } from "../hooks";
import { Colors } from "../theme";
import { money, num, pct, signedMoney } from "../format";
import { FLOOR, FLOWS, HORIZONS, flowLabel, horizonLong, horizonShort } from "../goals";
import { AllocationBar } from "../components/AllocationBar";
import { ChartCard } from "../components/ChartCard";
import { ChartTooltip } from "../components/ChartTooltip";
import { DataTable } from "../components/DataTable";
import { Legend } from "../components/Legend";
import { Segmented } from "../components/Segmented";
import { StatTile } from "../components/StatTile";
import { FanChart, fanLegend } from "./RiskMonteCarlo";
import { axis, categoryTick } from "../chart";

const PROFILES = ["Conservative", "Moderate", "Aggressive"] as const;
type Profile = (typeof PROFILES)[number];

/** Goal-based plan: the mix depends on WHEN you need the money and what you take out. */
function GoalPlanner({ colors }: { colors: Colors }) {
  const [h, setH] = useState(6);
  const [wd, setWd] = useState(0);
  const [profile, setProfile] = useState<Profile>("Moderate");
  const recs = useApi(api.goalRecs);
  const rows = recs.data ?? [];
  const find = (hm: number) => rows.find((r) => r.risk_profile === profile && r.horizon_months === hm && r.monthly_withdrawal === wd);
  const plan = find(h);
  const byHorizon = HORIZONS.map((x) => {
    const r = find(x.value);
    return { label: x.label, QQQ: r?.qqq_weight, SPY: r?.spy_weight, "T-bills": r?.tbill_weight, stock: r?.equity_fraction };
  });
  const short = find(3), long = find(60);
  const sleeves = [
    { key: "QQQ", color: colors.qqq }, { key: "SPY", color: colors.spy }, { key: "T-bills", color: colors.cash },
  ];
  const badCase = plan ? plan.net_cash_in - plan.wealth_p05 : 0;
  const compare: Row[] = plan ? [
    { name: "This plan", loss: plan.prob_loss, bad: badCase, mine: true },
    { name: "All SPY", loss: plan.all_spy_prob_loss, bad: plan.all_spy_bad_case_loss },
    { name: "All QQQ", loss: plan.all_qqq_prob_loss, bad: plan.all_qqq_bad_case_loss },
    { name: "All T-bills", loss: 0, bad: 0 },
  ] : [];

  return (
    <>
      <div>
        <h2 className="section-title">Plan by goal</h2>
        <p className="section-sub">
          The right mix depends on when you need the money and whether you take some out each month. For each risk profile we
          hold as much stock (in the 90% QQQ / 10% SPY growth mix) as keeps two numbers inside the profile's limits: the chance
          of ending below what you put in, and the 1-in-20 loss in a bad first year. Whatever isn't in stock sits in T-bills.
        </p>
      </div>
      <div className="filters">
        <div className="filter-group">
          <span className="filter-label">Need the money in</span>
          <Segmented label="Goal horizon" value={h} onChange={setH} options={HORIZONS.map((x) => ({ value: x.value, label: x.label }))} />
        </div>
        <div className="filter-group">
          <span className="filter-label">Each month</span>
          <Segmented label="Monthly cash flow" value={wd} onChange={setWd} options={FLOWS.map((x) => ({ value: x.value, label: x.label }))} />
        </div>
        <div className="filter-group">
          <span className="filter-label">Risk profile</span>
          <Segmented label="Risk profile" value={profile} onChange={setProfile} options={PROFILES.map((p) => ({ value: p, label: p }))} />
        </div>
      </div>

      {recs.error && <section className="card down">Goal plans unavailable: {recs.error}</section>}
      {plan && (
        <section className={`card ${recs.loading ? "loading" : ""}`}>
          <div className="grid grid-2" style={{ alignItems: "center" }}>
            <div className="stack" style={{ gap: 12 }}>
              <div style={{ display: "flex", flexWrap: "wrap", gap: 8 }}>
                <span className="badge">{profile} · {horizonLong(h)} · {flowLabel(wd).toLowerCase()}</span>
                {!plan.plan_sustainable && <span className="badge warn">Withdrawals outpace T-bill interest</span>}
                {plan.binding_check && <span className="badge">Limited by: {plan.binding_check}</span>}
              </div>
              <AllocationBar qqq={plan.qqq_weight} spy={plan.spy_weight} tbill={plan.tbill_weight} colors={colors} />
              <p className="callout" style={{ margin: 0 }}>{plan.rationale}</p>
            </div>
            <div className="grid grid-2">
              <StatTile label="Chance of a loss by then" value={pct(plan.prob_loss, 0)} note={`${profile} limit ${pct(plan.max_prob_loss, 0)}`} />
              <StatTile label="1-in-20 bad case" value={money(plan.wealth_p05)}
                        note={badCase > 0 ? `${money(badCase)} less than you put in` : "Still ahead of what you put in"} />
              <StatTile label="Typical outcome (median)" value={money(plan.wealth_p50)}
                        note={`${signedMoney(plan.wealth_p50 - plan.tbill_wealth)} vs all T-bills (${money(plan.tbill_wealth)})`} />
              {wd > 0 ? (
                <StatTile label={`Dips under ${money(FLOOR)}`} value={pct(plan.prob_below_floor, 0)}
                          note={`Runs out by month ${h}: ${pct(plan.prob_depleted, plan.prob_depleted < 0.01 ? 1 : 0)}`} />
              ) : h > 12 ? (
                <StatTile label="Bad first year (1-in-20 loss)" value={`${num(plan.bad_year_loss_pct, 1)}%`}
                          note={`${profile} limit ${plan.max_loss_pct}% of $50,000`} />
              ) : (
                <StatTile label="All-in QQQ instead" value={`${pct(plan.all_qqq_prob_loss, 0)} chance of a loss`}
                          note={`1-in-20 bad case: ${money(plan.all_qqq_bad_case_loss)} lost`} />
              )}
            </div>
          </div>
        </section>
      )}

      <div className="grid grid-2">
        <ChartCard title={`${profile}: how the plan changes with your goal date`}
                   subtitle={short && long ? `${flowLabel(wd)} · ${pct(short.equity_fraction, 0)} in stock for a 3-month goal, ${pct(long.equity_fraction, 0)} for 5 years` : flowLabel(wd)}
                   legend={<Legend items={sleeves.map((x) => ({ label: x.key, color: x.color, shape: "box" }))} />}
                   loading={recs.loading}
                   table={{ rows: byHorizon, columns: [
                     { key: "label", label: "Goal" }, { key: "QQQ", label: "QQQ", format: (v) => pct(v, 0) },
                     { key: "SPY", label: "SPY", format: (v) => pct(v, 0) }, { key: "T-bills", label: "T-bills", format: (v) => pct(v, 0) }] }}>
          <ResponsiveContainer width="100%" height={260}>
            <BarChart data={byHorizon} barCategoryGap="30%" margin={{ top: 8, right: 12, bottom: 0, left: 4 }}>
              <CartesianGrid vertical={false} stroke={colors.grid} />
              <XAxis dataKey="label" axisLine={{ stroke: colors.axis }} tickLine={false} tick={categoryTick(horizonShort(h), colors)} />
              <YAxis domain={[0, 1]} ticks={[0, 0.25, 0.5, 0.75, 1]} tickFormatter={(v) => pct(v, 0)} axisLine={false} width={48} {...axis(colors)} />
              <Tooltip cursor={{ fill: colors["surface-2"] }}
                       content={(p: any) => <ChartTooltip {...p} labelFormat={(l) => `${l} goal`} valueFormat={(v) => pct(v, 0)} />} />
              {sleeves.map((x) => (
                <Bar key={x.key} dataKey={x.key} name={x.key} stackId="mix" fill={x.color} stroke={colors.surface} strokeWidth={2}
                     maxBarSize={24} isAnimationActive={false} />
              ))}
            </BarChart>
          </ResponsiveContainer>
        </ChartCard>
        <section className={`card ${recs.loading ? "loading" : ""}`}>
          <div className="card-head">
            <div>
              <h3 className="card-title">Compared with going all-in</h3>
              <p className="card-sub">{horizonShort(h)} goal, {flowLabel(wd).toLowerCase()}. Same 10,000 simulated markets for every row.</p>
            </div>
          </div>
          <DataTable rows={compare} highlight={(r) => !!r.mine} columns={[
            { key: "name", label: "" },
            { key: "loss", label: "Chance of a loss", format: (v) => pct(v, 0) },
            { key: "bad", label: "1-in-20 bad case", format: (v) => (v > 0 ? `${money(v)} lost` : "No loss") },
          ]} />
          {plan && plan.all_qqq_prob_loss > plan.prob_loss + 0.05 && (
            <p className="small muted" style={{ margin: "10px 0 0" }}>
              Going 100% QQQ for this goal raises the chance of a loss from {pct(plan.prob_loss, 0)} to {pct(plan.all_qqq_prob_loss, 0)}
              {" "}and the 1-in-20 loss from {money(Math.max(badCase, 0))} to {money(plan.all_qqq_bad_case_loss)}.
            </p>
          )}
        </section>
      </div>
    </>
  );
}

const SCENARIOS = [
  { value: "base", label: "Full history (base)" },
  { value: "15y", label: "Last 15 years" },
  { value: "10y", label: "Last 10 years" },
  { value: "5y", label: "Last 5 years" },
  { value: "equal_sharpe", label: "Equal-Sharpe prior" },
  { value: "ml_vol", label: "Current vol regime (ML)" },
];

export function Allocator({ colors }: { colors: Colors }) {
  const [tolerance, setTolerance] = useState(20);
  const tol = useDebounced(tolerance);
  const rec = useApi(() => api.recommend(tol), [tol]);

  const [qqq, setQqq] = useState(50);
  const [equity, setEquity] = useState(100);
  const [years, setYears] = useState(5);
  const [scenario, setScenario] = useState("base");
  const sim = useDebounced({ qqq, equity, years, scenario });
  const what = useApi(
    () => api.simulate({ qqq_weight: sim.qqq / 100, equity_fraction: sim.equity / 100, years: sim.years, scenario: sim.scenario }),
    [sim.qqq, sim.equity, sim.years, sim.scenario],
  );
  const r: Row | null = rec.data;
  const s = what.data?.summary;

  const applyRecommendation = () => {
    if (!r) return;
    setQqq(Math.round(r.recommended_qqq_weight * 100));
    setEquity(Math.round(r.equity_fraction * 100));
    setYears(5);
    setScenario("base");
  };

  return (
    <div className="stack">
      <GoalPlanner colors={colors} />

      <div className="section-break">
        <h2 className="section-title">Untouched for 5 years: set your own bad-year limit</h2>
        <p className="section-sub">
          The headline plan. Tell us the biggest one-year loss you could live with in a bad year (a 1-in-20 event). We find the
          SPY/QQQ mix with the best Sharpe ratio inside that limit, adding T-bills only if no all-stock mix fits.
        </p>
      </div>

      <div className="filters">
        <label className="filter-group">
          <span className="filter-label">Max bad-year loss</span>
          <input type="range" min={5} max={40} step={1} value={tolerance} onChange={(e) => setTolerance(Number(e.target.value))} />
          <b>{tolerance}% · {money(tolerance * 500)}</b>
        </label>
      </div>

      <section className={`card ${rec.loading ? "loading" : ""}`}>
        {rec.error && <p className="down">{rec.error}</p>}
        {r && (
          <div className="grid grid-2" style={{ alignItems: "center" }}>
            <div className="stack" style={{ gap: 12 }}>
              <span className="badge">{r.within_tolerance ? "Within your limit" : "Over your limit"}</span>
              <AllocationBar qqq={r.qqq_weight} spy={r.spy_weight} tbill={r.tbill_weight} colors={colors} />
              <p className="callout" style={{ margin: 0 }}>{r.rationale}</p>
              <button className="link-btn" style={{ alignSelf: "flex-start" }} onClick={applyRecommendation}>Load this plan into the simulator ↓</button>
            </div>
            <div className="grid grid-2">
              <StatTile label="Median after 5 years" value={money(r.terminal_p50)} note={`Bad case ${money(r.terminal_p05)}`} />
              <StatTile label="Bad-year loss (VaR)" value={money(r.var95_1y)} note={`${num(r.var95_1y_pct, 1)}% of capital`} />
              <StatTile label="Worst drawdown, 95th pct." value={pct(r.mdd_p95, 0)} />
              <StatTile label="Median Sharpe" value={num(r.sharpe_median)} note={`Expected ${pct(r.exp_return_annual)} / yr`} />
            </div>
          </div>
        )}
      </section>

      <h3 className="section-title" style={{ fontSize: 17 }}>What-if simulator</h3>
      <div className="filters">
        <label className="filter-group">
          <span className="filter-label">QQQ share of stocks</span>
          <input type="range" min={0} max={100} step={5} value={qqq} onChange={(e) => setQqq(Number(e.target.value))} />
          <b style={{ minWidth: 40 }}>{qqq}%</b>
        </label>
        <label className="filter-group">
          <span className="filter-label">Invested in stocks</span>
          <input type="range" min={0} max={100} step={5} value={equity} onChange={(e) => setEquity(Number(e.target.value))} />
          <b style={{ minWidth: 40 }}>{equity}%</b>
        </label>
        <label className="filter-group">
          <span className="filter-label">Horizon</span>
          <select value={years} onChange={(e) => setYears(Number(e.target.value))}>
            {[1, 3, 5, 10, 20].map((y) => <option key={y} value={y}>{y} years</option>)}
          </select>
        </label>
        <label className="filter-group">
          <span className="filter-label">Assumptions</span>
          <select value={scenario} onChange={(e) => setScenario(e.target.value)}>
            {SCENARIOS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
          </select>
        </label>
      </div>

      <div className="grid grid-3">
        <ChartCard className="span-2" title={`$50,000 over ${sim.years} years`}
                   subtitle={`${sim.qqq}% QQQ / ${100 - sim.qqq}% SPY on ${sim.equity}% of the money · 5,000 fresh simulated paths`}
                   legend={fanLegend(colors)} loading={what.loading}
                   table={{ rows: what.data?.fan ?? [], columns: [
                     { key: "step", label: "Year", format: (v) => (v / 252).toFixed(1) },
                     { key: "p05", label: "5th", format: money }, { key: "p50", label: "Median", format: money }, { key: "p95", label: "95th", format: money }] }}>
          <FanChart data={what.data?.fan ?? []} colors={colors} />
        </ChartCard>
        <section className={`card stack ${what.loading ? "loading" : ""}`} style={{ gap: 14 }}>
          <StatTile label="Median outcome" value={money(s?.terminal_p50)} note={`CAGR ${pct(s?.cagr_median)}`} />
          <StatTile label="Bad case (5th pct.)" value={money(s?.terminal_p05)} note={`Chance of losing money ${pct(s?.prob_loss_horizon, 1)}`} />
          <StatTile label="Bad-year loss (1-yr VaR)" value={money(s?.var95_1y)} note={`${num(s?.var95_1y_pct, 1)}% of capital`} />
          <StatTile label="Worst drawdown, 95th pct." value={pct(s?.mdd_p95, 0)} note={`Median Sharpe ${num(s?.sharpe_median)}`} />
        </section>
      </div>
    </div>
  );
}
