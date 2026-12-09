import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { act, create } from "react-test-renderer";
import { Simulator } from "./Simulator";
import type { Colors } from "../theme";
import type { Row } from "../api";

// Keep the actual controls, data hooks, API client, and summary. Inspect the
// chart inputs directly so these tests don't depend on browser SVG dimensions.
vi.mock("../components/ChartCard", () => ({
  ChartCard: ({ title, table, loading }: { title: string; table?: { rows: Row[] }; loading?: boolean }) =>
    <section data-title={title} data-rows={table?.rows} aria-busy={loading} />,
}));

let scenario = 0;
beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(Date.UTC(2040, 0, 1) + ++scenario * 120_000);
  vi.stubGlobal("location", { hash: "#simulator" });
});

it.each([false, true])("distinguishes missing selections from an empty pipeline (empty=%s)", async (empty) => {
  vi.stubGlobal("fetch", vi.fn(async (path: string) => ({
    ok: true,
    json: async () => path.includes("/windows") ? { stats: [], head_to_head: [] }
      : path.includes("/horizons") && !empty ? [{ qqq_weight: 0.75, monthly_withdrawal: 0, horizon_months: 6 }] : [],
  })));
  let root!: ReturnType<typeof create>;
  act(() => { root = create(<Simulator colors={new Proxy({}, { get: () => "#123456" }) as Colors} />); });
  try {
    await act(async () => { vi.advanceTimersByTime(0); });
    const text = JSON.stringify(root.toJSON());
    expect(text).toContain(empty ? "Simulation results are not available yet" : "No results for this combination");
    expect(text.includes("Check again")).toBe(empty);
  } finally { act(() => root.unmount()); }
});

it("preserves server error details and announces only settled states", async () => {
  vi.stubGlobal("fetch", vi.fn(async (path: string) => path.includes("/horizons")
    ? { ok: false, status: 503, statusText: "Service Unavailable", text: async () => "Waiting for market data" }
    : { ok: true, json: async () => path.includes("/windows") ? { stats: [], head_to_head: [] } : [] }));
  let root!: ReturnType<typeof create>;
  act(() => { root = create(<Simulator colors={new Proxy({}, { get: () => "#123456" }) as Colors} />); });
  try {
    expect(root.root.findByProps({ role: "status" }).children).toEqual([]);
    await act(async () => { vi.advanceTimersByTime(0); });
    expect(JSON.stringify(root.toJSON())).toContain("Horizon summary: 503 Service Unavailable Waiting for market data");
    expect(root.root.findByProps({ role: "status" }).children).toEqual([]);
    await act(async () => { vi.advanceTimersByTime(300); });
    expect(root.root.findByProps({ role: "status" }).children.join("")).toContain("503");
    expect(root.root.findByProps({ role: "status" }).children.join("")).not.toContain("Updating");
  } finally { act(() => root.unmount()); }
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

it("updates controls and charts consistently and reuses settings across tab visits", async () => {
  const fetchMock = vi.fn(async (path: string, options?: RequestInit) => {
    expect(options?.signal).toBeInstanceOf(AbortSignal);
    const url = new URL(path, "http://localhost");
    const w = Number(url.searchParams.get("qqq_weight"));
    const h = Number(url.searchParams.get("horizon_months"));
    const wd = Number(url.searchParams.get("monthly_withdrawal"));
    const rows = url.pathname.endsWith("/horizons")
      ? [0.5, 0.75].flatMap((qqq_weight) => [6, 12].map((horizon_months) => ({
          qqq_weight, horizon_months, monthly_withdrawal: 0, prob_loss: qqq_weight / 10,
          median_gain_vs_tbills: 500, bad_case_loss: 1000, tbill_wealth: 51000,
          net_cash_in: 50000, wealth_p50: 51500, wealth_p05: 49000,
        })))
      : url.pathname.endsWith("/windows") ? { stats: [], head_to_head: [] }
      : url.pathname.endsWith("/fan") ? [{ step: 126, months_ahead: 6, p05: 45000, p25: 48000, p50: 50000 + w, p75: 53000, p95: 55000, tbill: 51000 }]
      : url.pathname.endsWith("/histogram") ? [{ bin_lo: 45000, bin_hi: 55000, bin_mid: 50000, n_paths: 10000, share_of_paths: 1, zone: "Under initial", selection: `${w}:${h}`, withdrawal: wd }]
      : [{ qqq_weight: 0.5, month: 6, prob_loss: 0.1, prob_below_floor: 0.01, prob_depleted: 0 }];
    return { ok: true, json: async () => rows };
  });
  vi.stubGlobal("fetch", fetchMock);
  const colors = new Proxy({}, { get: () => "#123456" }) as Colors;
  let root!: ReturnType<typeof create>;
  const settle = async (ms = 0) => { await act(async () => { vi.advanceTimersByTime(ms); }); };
  act(() => { root = create(<Simulator colors={colors} />); });
  try {
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(5);
    const histogram = () => root.root.findAllByType("section").find((s) => String(s.props["data-title"]).startsWith("Where the"))!;
    const slider = () => root.root.findByType("input");
    expect(histogram().props["data-rows"][0].selection).toBe("0.5:6");

    act(() => slider().props.onChange({ target: { value: "55" } }));
    await settle(200);
    act(() => slider().props.onChange({ target: { value: "60" } }));
    await settle(200);
    expect(fetchMock).toHaveBeenCalledTimes(5); // slow drag doesn't launch intermediate queries
    act(() => slider().props.onChange({ target: { value: "75" } }));
    expect(histogram().props["data-rows"]).toEqual([]);
    expect(histogram().props["aria-busy"]).toBe(true);
    await settle(299);
    expect(fetchMock).toHaveBeenCalledTimes(5);
    expect(root.root.findByProps({ role: "status" }).children).toEqual([]);
    await settle(1);
    expect(fetchMock).toHaveBeenCalledTimes(8);
    expect(histogram().props["data-rows"][0].selection).toBe("0.75:6");
    await settle(300);
    expect(root.root.findByProps({ role: "status" }).children.join("")).toContain("75%");

    act(() => slider().props.onChange({ target: { value: "50" } }));
    expect(histogram().props["data-rows"][0].selection).toBe("0.5:6");
    expect(histogram().props["aria-busy"]).toBe(false);
    expect(root.root.findByProps({ role: "status" }).children).toEqual([]);
    await settle(150);
    act(() => slider().props.onChange({ target: { value: "75" } }));
    await settle(299);
    expect(root.root.findByProps({ role: "status" }).children).toEqual([]);
    await settle(1);
    expect(root.root.findByProps({ role: "status" }).children.join("")).toContain("75%");
    act(() => slider().props.onChange({ target: { value: "50" } }));
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(8); // returning to a mix makes zero requests

    const horizon = root.root.findByProps({ role: "group", "aria-label": "Horizon" });
    act(() => horizon.findAllByType("button").find((b) => b.children.includes("1Y"))!.props.onClick());
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(9); // only the histogram depends on horizon
    expect(histogram().props["data-rows"][0].selection).toBe("0.5:12");

    act(() => root.unmount());
    act(() => { root = create(<Simulator colors={colors} />); });
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(9); // leaving and reopening the tab also reuses data
    expect(histogram().props["data-rows"][0].selection).toBe("0.5:6");

    const flow = root.root.findByProps({ role: "group", "aria-label": "Monthly cash flow" });
    act(() => flow.findAllByType("button")[1].props.onClick());
    expect(histogram().props["data-rows"]).toEqual([]);
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(12);
    expect(histogram().props["data-rows"][0].withdrawal).toBe(500);
    act(() => flow.findAllByType("button")[0].props.onClick());
    expect(histogram().props["data-rows"][0].withdrawal).toBe(0);
    await settle();
    expect(fetchMock).toHaveBeenCalledTimes(12);
  } finally {
    act(() => root.unmount());
  }
});
