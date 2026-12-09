// Thin typed client for the FastAPI service. Rows are loosely typed records: the
// server owns the schema (see etf_pipeline/queries.py) and every view reads by name.
export type Row = Record<string, any>;

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, init);
  if (!res.ok) {
    const detail = await res.text().catch(() => "");
    throw new Error(`${res.status} ${res.statusText} ${detail}`.trim());
  }
  return res.json() as Promise<T>;
}

export const api = {
  dataQuality: () => request<{ run: Row | null; assets: Row[]; checks: Row[] }>("/api/data-quality"),
  meta: () => request<Row>("/api/meta"),
  growth: (symbols: string[], start?: string) =>
    request<Row[]>(`/api/history/growth?symbols=${symbols.join(",")}${start ? `&start=${start}` : ""}`),
  risk: (symbols: string[], start?: string) =>
    request<Row[]>(`/api/history/risk?symbols=${symbols.join(",")}${start ? `&start=${start}` : ""}`),
  scorecard: (period: string) => request<{ assets: Row[]; portfolios: Row[] }>(`/api/history/scorecard?period=${period}`),
  windows: (signal?: AbortSignal) => request<{ stats: Row[]; head_to_head: Row[] }>("/api/history/windows", { signal }),
  windowSeries: (window: string, symbols: string[]) =>
    request<Row[]>(`/api/history/window-series?window=${window}&symbols=${symbols.join(",")}`),
  recovery: () => request<{ kpi: Row[]; episodes: Row[] }>("/api/history/recovery"),
  frontier: () => request<Row[]>("/api/mc/frontier"),
  fan: (w: number) => request<Row[]>(`/api/mc/fan?qqq_weight=${w}`),
  terminal: (w: number) => request<{ bins: Row[]; drawdown_bins: Row[] }>(`/api/mc/terminal?qqq_weight=${w}`),
  recommendations: () => request<Row[]>("/api/mc/recommendations"),
  recommend: (maxVar: number) => request<Row>(`/api/mc/recommend?max_var_pct=${maxVar}`),
  scenarios: () => request<{ scenarios: Row[]; frontiers: Row[]; regret: Row[] }>("/api/mc/scenarios"),
  simulate: (body: Row) =>
    request<{ inputs: Row; summary: Row; fan: Row[] }>("/api/mc/simulate", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify(body),
    }),
  simHorizons: (signal?: AbortSignal) => request<Row[]>("/api/sim/horizons", { signal }),
  simFan: (w: number, wd: number, signal?: AbortSignal) => request<Row[]>(`/api/sim/fan?qqq_weight=${w}&monthly_withdrawal=${wd}`, { signal }),
  simHistogram: (w: number, wd: number, h: number, signal?: AbortSignal) =>
    request<Row[]>(`/api/sim/histogram?qqq_weight=${w}&monthly_withdrawal=${wd}&horizon_months=${h}`, { signal }),
  simMonths: (wd: number, weights: number[], signal?: AbortSignal) =>
    request<Row[]>(`/api/sim/months?monthly_withdrawal=${wd}&weights=${weights.join(",")}`, { signal }),
  goalRecs: () => request<Row[]>("/api/sim/recommendations"),
  ab: () => request<{ tests: Row[]; rolling: Row[]; bootstrap: Row[] }>("/api/ab"),
  mlVol: () => request<{ metrics: Row[]; forecast: Row[]; predictions: Row[] }>("/api/ml/volatility"),
  ask: (question: string, history: { role: string; content: string }[]) =>
    request<{ answer: string; model: string | null; tools_used: string[] }>("/api/ai/ask", {
      method: "POST",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ question, history }),
    }),
};
