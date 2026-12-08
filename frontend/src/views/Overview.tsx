import { useState } from "react";
import { api, Row } from "../api";
import { useApi, LiveState } from "../hooks";
import { Colors } from "../theme";
import { money, months, num, pct, pValue, shortDate, signedPct } from "../format";
import { AllocationBar } from "../components/AllocationBar";
import { Segmented } from "../components/Segmented";
import { StatTile } from "../components/StatTile";
import { DataQualityReport } from "../components/DataQualityReport";

const PROFILES = ["Conservative", "Moderate", "Aggressive"] as const;

export function Overview({ colors, live, meta }: { colors: Colors; live: LiveState; meta: Row | null }) {
  const [profile, setProfile] = useState<(typeof PROFILES)[number]>("Moderate");
  const recs = useApi(api.recommendations);
  const ab = useApi(api.ab);
  const sc3 = useApi(() => api.scorecard("3Y"));
  const scMax = useApi(() => api.scorecard("MAX"));
  const scen = useApi(api.scenarios);
  const ml = useApi(api.mlVol);

  const rec = recs.data?.find((r) => r.risk_profile === profile);
  const sim = useApi(api.simHorizons);
  const windows = useApi(api.windows);
  const recovery = useApi(api.recovery);
  const drain = useApi(() => api.simMonths(500, [0, 1]));
  const livePnl = live.portfolios.find((p) => p.risk_profile === profile);
  const findings = buildFindings(sc3.data, scMax.data, ab.data, scen.data, ml.data);
  const mc = meta?.monte_carlo_config;

  return (
    <div className="stack">
      <div>
        <h2 className="section-title">How should $50,000 be split between SPY and QQQ?</h2>
        <p className="section-sub">
          A price chart shows where SPY and QQQ have been. It can't show the odds of losing money on your timeline, how fast
          monthly withdrawals drain each one, or how long a crash could leave you underwater. We answer those questions with
          every holding window since 1999 and 10,000 simulated futures per mix, then turn the answers into a plan for your goal.
          {mc && <> Model calibrated on {mc.calibration_start.slice(0, 4)}–{mc.calibration_end.slice(0, 4)} prices; T-bills pay {pct(mc.risk_free_annual, 2)} a year.</>}
        </p>
      </div>

      <FourQuestions sim={sim.data} windows={windows.data} recovery={recovery.data} drain={drain.data} />
      <DataQualityReport />

      <div className="section-break">
        <h2 className="section-title">The 5-year plan, money left untouched</h2>
        <p className="section-sub">
          Our headline recommendation: the best risk-adjusted mix whose 1-in-20 bad year stays inside your profile's limit.
          Need the money sooner, or taking some out each month? <a href="#allocator">Plan by goal</a> changes the mix.
        </p>
      </div>

      <div className="filters">
        <div className="filter-group">
          <span className="filter-label">Risk profile</span>
          <Segmented label="Risk profile" value={profile} onChange={setProfile}
                     options={PROFILES.map((p) => ({ value: p, label: p }))} />
        </div>
        {rec && <span className="muted small">{rec.description}</span>}
      </div>

      {rec && (
        <section className={`card ${recs.loading ? "loading" : ""}`}>
          <div className="grid grid-2" style={{ alignItems: "center" }}>
            <div className="stack" style={{ gap: 12 }}>
              <StatTile hero label="Median value after 5 years" value={money(rec.terminal_p50)}
                        note={`1-in-20 bad case ${money(rec.terminal_p05)} · 1-in-20 good case ${money(rec.terminal_p95)}`} />
              <AllocationBar qqq={rec.qqq_weight} spy={rec.spy_weight} tbill={rec.tbill_weight} colors={colors} />
              <p className="callout" style={{ margin: 0 }}>{rec.rationale}</p>
            </div>
            <div className="grid grid-2">
              <StatTile label="Bad-year loss (1-yr 95% VaR)" value={money(rec.var95_1y)} note={`${num(rec.var95_1y_pct, 1)}% of $50,000`} />
              <StatTile label="Worst drawdown (95th pct.)" value={pct(rec.mdd_p95, 0)} note="Peak-to-trough fall over 5 yrs" />
              <StatTile label="Median 5-yr Sharpe" value={num(rec.sharpe_median)} note={`Expected return ${pct(rec.exp_return_annual)} / yr`} />
              <StatTile
                label="Today on this plan (live)"
                value={livePnl ? <span className={livePnl.day_pnl >= 0 ? "up" : "down"}>{livePnl.day_pnl >= 0 ? "▲" : "▼"} {money(Math.abs(livePnl.day_pnl))}</span> : "—"}
                note={livePnl ? signedPct(livePnl.day_pnl_pct) + " · streamed" : "Waiting for quotes"}
              />
            </div>
          </div>
        </section>
      )}

      <div className="grid grid-2">
        <section className="card">
          <div className="card-head"><h3 className="card-title">What the data says</h3></div>
          {findings.length ? <ul className="findings">{findings.map((f, i) => <li key={i}>{f}</li>)}</ul> : <p className="muted">Loading…</p>}
        </section>
        <section className="card">
          <div className="card-head">
            <div>
              <h3 className="card-title">Recommended split by risk profile</h3>
              <p className="card-sub">Max-Sharpe mix within each profile's 1-year VaR limit; T-bills fill the gap when no all-equity mix fits.</p>
            </div>
          </div>
          <div className="stack" style={{ gap: 18 }}>
            {recs.data?.map((r) => (
              <div key={r.risk_profile}>
                <div style={{ display: "flex", justifyContent: "space-between", marginBottom: 6 }}>
                  <b>{r.risk_profile}</b>
                  <span className="muted small">VaR ≤ {r.max_var95_1y_pct}% · median {money(r.terminal_p50)}</span>
                </div>
                <AllocationBar qqq={r.qqq_weight} spy={r.spy_weight} tbill={r.tbill_weight} colors={colors} />
              </div>
            ))}
          </div>
        </section>
      </div>
    </div>
  );
}

/** The four investor questions from the brief, each answered with one number and a link. */
function FourQuestions({ sim, windows, recovery, drain }: { sim: Row[] | null; windows: any; recovery: any; drain: Row[] | null }) {
  const at = (w: number, h: number, wd: number) =>
    sim?.find((r) => Math.abs(r.qqq_weight - w) < 1e-6 && r.horizon_months === h && r.monthly_withdrawal === wd);
  const q3 = at(1, 3, 0), s3 = at(0, 3, 0);
  const past3 = windows?.head_to_head?.find((r: Row) => r.window_label === "3M");
  const badMonth = (w: number) => drain?.find((r) => Math.abs(r.qqq_weight - w) < 1e-6 && r.month > 0 && r.prob_below_floor >= 0.05)?.month;
  const mq = badMonth(1), ms = badMonth(0);
  const q1k = at(1, 60, 1000), s1k = at(0, 60, 1000);
  const kq = recovery?.kpi?.find((k: Row) => k.symbol === "QQQ"), ks = recovery?.kpi?.find((k: Row) => k.symbol === "SPY");
  const longest = kq && recovery?.episodes?.find((e: Row) => e.symbol === "QQQ" && Math.abs(e.months_underwater - kq.max_months_underwater) < 0.05);
  const qd = at(1, 60, -500), sd = at(0, 60, -500);

  return (
    <div className="questions">
      <section className="card question">
        <h3>1 · Parking it for 3 to 6 months?</h3>
        <div className="answer">{q3 ? pct(q3.prob_loss, 0) : "…"}</div>
        {q3 && s3 && (
          <p>
            chance all-QQQ is below $50,000 after 3 months (all-SPY {pct(s3.prob_loss, 0)}).
            {past3 && <> In real 3-month holds since 1999 QQQ lost money {pct(past3.pct_qqq_loses, 0)} of the time.</>}
            {" "}T-bills pay a certain {money(q3.tbill_wealth - q3.net_cash_in)}; QQQ's typical extra {money(q3.median_gain_vs_tbills)} comes
            with a 1-in-20 loss of {money(q3.bad_case_loss)}.
          </p>
        )}
        <a href="#simulator?h=3&wd=0&w=100">Simulate a 3-month hold →</a>
      </section>
      <section className="card question">
        <h3>2 · Taking $500 or $1,000 a month?</h3>
        <div className="answer">{mq && ms ? (ms > mq ? `${ms - mq} months sooner` : "No faster") : "…"}</div>
        {mq && ms && (
          <p>
            In a 1-in-20 bad market, taking $500 a month pushes all-QQQ under $25,000 by month {mq}, against month {ms} for all-SPY.
            {q1k && s1k && <> At $1,000 a month even T-bills run dry; all-QQQ runs out within 5 years in {pct(q1k.prob_depleted, 0)} of
              paths (all-SPY {pct(s1k.prob_depleted, 0)}): it lasts longer on average, but its bad cases hit sooner.</>}
          </p>
        )}
        <a href="#simulator?h=60&wd=500&w=100">Simulate monthly withdrawals →</a>
      </section>
      <section className="card question">
        <h3>3 · Bought at the top?</h3>
        <div className="answer">{kq ? months(kq.max_months_underwater) : "…"}</div>
        {kq && ks && (
          <p>
            QQQ's longest wait to break even{longest && <>: the {shortDate(longest.peak_date)} high wasn't regained until {shortDate(longest.recovery_date)}</>}.
            SPY's longest was {months(ks.max_months_underwater)}. A typical 10%+ fall took {months(kq.median_months_underwater_10pct)} to
            recover for QQQ and {months(ks.median_months_underwater_10pct)} for SPY, but QQQ had {kq.n_drawdowns_10pct} of them to SPY's {ks.n_drawdowns_10pct}.
          </p>
        )}
        <a href="#performance">See every fall since 1999 →</a>
      </section>
      <section className="card question">
        <h3>4 · Adding $500 a month instead?</h3>
        <div className="answer">{qd ? money(qd.wealth_p50) : "…"}</div>
        {qd && sd && (
          <p>
            typical result after 5 years of adding $500 a month to all-QQQ ({money(qd.net_cash_in)} put in; T-bills would give {money(qd.tbill_wealth)}).
            Chance of ending below what you put in: {pct(qd.prob_loss, 0)} (all-SPY {pct(sd.prob_loss, 0)}).
          </p>
        )}
        <a href="#simulator?h=60&wd=-500&w=100">Simulate monthly contributions →</a>
      </section>
    </div>
  );
}

function buildFindings(sc3: any, scMax: any, ab: any, scen: any, ml: any): string[] {
  const out: string[] = [];
  const get = (sc: any, s: string) => sc?.assets?.find((a: Row) => a.symbol === s);
  const q3 = get(sc3, "QQQ"), s3 = get(sc3, "SPY");
  if (q3 && s3) {
    const beatsReturn = q3.cagr > s3.cagr, beatsSharpe = q3.sharpe > s3.sharpe;
    out.push(
      `Over the last 3 years QQQ ${beatsReturn ? "beat" : "trailed"} SPY on return (${pct(q3.cagr)} vs ${pct(s3.cagr)} a year) ` +
      `but ${beatsSharpe === beatsReturn ? "also " : ""}${beatsSharpe ? "won" : "lost"} on risk-adjusted return (Sharpe ${num(q3.sharpe)} vs ${num(s3.sharpe)}).`,
    );
  }
  const qm = get(scMax, "QQQ"), sm = get(scMax, "SPY");
  if (qm && sm) {
    out.push(`Since 1999 QQQ returned ${pct(qm.cagr)} a year vs ${pct(sm.cagr)} for SPY, with deeper worst drawdowns (${pct(qm.max_drawdown, 0)} vs ${pct(sm.max_drawdown, 0)}).`);
  }
  const boot = ab?.tests?.find((t: Row) => t.test_name === "bootstrap_sharpe_diff");
  const hac = ab?.tests?.find((t: Row) => t.test_name === "hac_t_rolling_sharpe");
  if (boot && hac) {
    const sig = boot.significant || hac.significant;
    out.push(`60/40 vs 50/50 SPY/QQQ: ${sig ? "a statistically significant" : "no statistically significant"} difference in Sharpe ratio (bootstrap p = ${pValue(boot.p_value)}, overlap-corrected t-test p = ${pValue(hac.p_value)}).`);
  }
  if (scen?.scenarios?.length) {
    const ws = scen.scenarios.filter((s: Row) => s.scenario_code !== "ml_vol").map((s: Row) => s.max_sharpe_weight);
    const mm = scen.regret?.find((r: Row) => r.is_minimax_regret);
    out.push(`The best QQQ share depends on which history you trust: ${pct(Math.min(...ws), 0)}–${pct(Math.max(...ws), 0)} across calibration windows. ${mm ? `${pct(mm.qqq_weight, 0)} QQQ is never more than ${num(mm.max_regret, 3)} Sharpe from the best.` : ""}`);
  }
  const fc = ml?.forecast?.filter((f: Row) => f.model_name === "har_gbm_hybrid");
  const base = scen?.scenarios?.find((s: Row) => s.scenario_code === "base");
  if (fc?.length && base) {
    const longRun = (s: string) => (s === "SPY" ? base.spy_sigma : base.qqq_sigma);
    const calmer = fc.every((f: Row) => f.forecast_vol < longRun(f.symbol));
    const louder = fc.every((f: Row) => f.forecast_vol > longRun(f.symbol));
    out.push(
      `ML forecast of next-month volatility: ${fc.map((f: Row) => `${f.symbol} ${pct(f.forecast_vol, 0)} (long-run ${pct(longRun(f.symbol), 0)})`).join(", ")} — ` +
      `${calmer ? "a calmer market than usual" : louder ? "a more turbulent market than usual" : "mixed versus history"}.`,
    );
  }
  return out;
}
