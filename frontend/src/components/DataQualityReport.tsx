import { useState } from "react";
import { api, Row } from "../api";
import { useApi } from "../hooks";

const label = (status: string) => status === "failed" ? "Failed" : status === "warning" ? "Review" : "Passed";
const scopeLabel = (scope: string) => scope === "download" ? "Download" : "Database";

export function DataQualityReport() {
  const [refresh, setRefresh] = useState(0);
  const report = useApi(api.dataQuality, [refresh]);
  const run = report.data?.run;
  const checks = report.data?.checks ?? [];
  const issues = checks.filter((c) => c.status !== "passed");
  const count = (asset: Row, names: string[]) => checks
    .filter((c) => c.symbol === asset.symbol && c.scope === asset.scope && names.includes(c.check_name))
    .reduce((total, check) => total + check.issue_count, 0);

  return (
    <section className="card" aria-busy={report.loading} aria-label="Data quality report">
      <div className="card-head">
        <div>
          <h3 className="card-title">Can we trust the input data?</h3>
          <p className="card-sub">Daily ETF and VIX price checks, before the models use them.</p>
        </div>
        <div className="spacer" />
        <button className="link-btn" disabled={report.loading} onClick={() => setRefresh((n) => n + 1)}>Refresh report</button>
      </div>
      {report.loading ? <p role="status">Loading data quality report…</p>
        : report.error ? <p role="alert" className="down">The data quality report could not be loaded. Try Refresh report.</p>
        : !run ? <p className="muted">No quality checks have run yet. The next pipeline check will create this report.</p>
        : <>
          <p>
            <b className={run.status === "failed" ? "down" : ""}>{label(run.status)}</b>
            {" · "}{run.phase === "download" ? "Download checks" : "Model input checks"}
            {" · "}Last checked {new Date(run.checked_at).toLocaleString()}
            {" · "}Expected completed session: {run.expected_date}
          </p>
          <div className="table-wrap">
            <table>
              <thead><tr><th>Asset</th><th>Input</th><th>Latest date</th><th>Missing sessions</th><th>Duplicates</th><th>Invalid prices</th><th>Status</th></tr></thead>
              <tbody>{report.data!.assets.map((asset) => (
                <tr key={`${asset.symbol}:${asset.scope}`}>
                  <td>{asset.symbol}</td><td>{scopeLabel(asset.scope)}</td><td>{asset.latest_date ?? "—"}</td>
                  <td>{count(asset, ["missing_sessions"])}</td><td>{count(asset, ["duplicate_dates"])}</td>
                  <td>{count(asset, ["invalid_prices", "inconsistent_ohlc"])}</td>
                  <td className={asset.status === "failed" ? "down" : ""}>{label(asset.status)}</td>
                </tr>
              ))}</tbody>
            </table>
          </div>
          {issues.length > 0 && <details style={{ marginTop: 12 }}>
            <summary>Review {issues.length} findings</summary>
            <ul className="findings">{issues.map((check) => (
              <li key={`${check.symbol}:${check.scope}:${check.check_name}`}>
                <b>{check.symbol} · {scopeLabel(check.scope)} · {label(check.status)}</b>
                {" — "}{check.message} ({check.issue_count})
              </li>
            ))}</ul>
          </details>}
          <p className="small muted">
            Unusable core data and invalid recent stored rows block new runs. Recoverable download defects and older invalid bars are reported and excluded from model inputs. Optional outages, missing or stale sessions, and large ETF moves are warnings for review.
            Holidays and incomplete sessions are excluded; the latest session is expected one hour after its actual close.
            Saved model results can predate this report. Refresh reloads the saved report; it does not run new checks.
          </p>
        </>}
    </section>
  );
}
