import { readFileSync } from "node:fs";
import { afterEach, expect, it, vi } from "vitest";
import { act, create, ReactTestRenderer } from "react-test-renderer";
import type { ReactNode } from "react";
import { Validation } from "./Validation";
import { ChartCard } from "../components/ChartCard";
import { parseValidationStudy, ValidationStudy } from "../validationStudy";
import type { Colors } from "../theme";
import { pct } from "../format";

// Exercise actual controls, requests, summary and chart/table switching. Replace
// browser-specific SVG sizing only; chart input values remain inspectable.
vi.mock("recharts", async () => {
  const { createElement } = await import("react");
  return Object.fromEntries(["Bar", "BarChart", "CartesianGrid", "Cell", "ResponsiveContainer", "Tooltip", "XAxis", "YAxis"]
    .map((name) => [name, ({ children, data }: { children?: ReactNode; data?: unknown }) =>
      createElement("div", { "data-chart": name, "data-values": data }, children)]));
});

const fixture = JSON.parse(readFileSync(new URL("../../public/data/simulator-validation.json", import.meta.url), "utf8")) as ValidationStudy;
const colors = new Proxy({}, { get: () => "#123456" }) as Colors;
let root: ReactTestRenderer;
afterEach(() => { if (root) act(() => root.unmount()); vi.unstubAllGlobals(); });

async function render(data: unknown = fixture) {
  const fetch = vi.fn(async (_path: string, _init?: RequestInit) => ({ ok: true, json: async () => data }));
  vi.stubGlobal("fetch", fetch);
  await act(async () => { root = create(<Validation colors={colors} />); });
  return fetch;
}

it("uses published study values and updates all results without another request", async () => {
  const fetch = await render();
  const initial = fixture.scenarios.find((r) => r.horizon_months === 12 && r.qqq_weight === 0.5)!;
  const chartRows = () => root.root.findAllByType(ChartCard).map((card) => card.props.table.rows);
  expect(chartRows()[0][1].rate).toBe(initial.coverage_90);
  expect(chartRows()[1][0].rate).toBe(initial.mean_predicted_loss);
  expect(chartRows()[1][1].rate).toBe(initial.observed_loss_rate);
  expect(JSON.stringify(root.toJSON())).toContain(pct(initial.mean_predicted_loss));
  act(() => root.root.findByProps({ "aria-label": "Tested portfolio" }).props.onChange({ target: { value: "0" } }));
  act(() => root.root.findByProps({ "aria-label": "Validation holding period" }).props.onChange({ target: { value: "60" } }));
  const selected = fixture.scenarios.find((r) => r.horizon_months === 60 && r.qqq_weight === 0)!;
  expect(chartRows()[0][1].rate).toBe(selected.coverage_90);
  expect(chartRows()[1][1].rate).toBe(selected.observed_loss_rate);
  expect(JSON.stringify(root.toJSON())).toContain("too few independent historical periods");
  expect(fetch).toHaveBeenCalledTimes(1);
  expect(fetch.mock.calls[0][0]).toBe("/data/simulator-validation.json");
  act(() => root.root.findByProps({ "aria-label": "Tested portfolio" }).props.onChange({ target: { value: "0.4" } }));
  const sixtyForty = fixture.scenarios.find((r) => r.horizon_months === 60 && r.qqq_weight === 0.4)!;
  expect(chartRows()[1][0].rate).toBe(sixtyForty.mean_predicted_loss);
  expect(chartRows()[1][1].rate).toBe(sixtyForty.observed_loss_rate);
  expect(JSON.stringify(root.toJSON())).toContain("60% SPY / 40% QQQ");
  expect(fetch).toHaveBeenCalledTimes(1);
});

it("provides a table twin with the same values as the displayed bars", async () => {
  await render();
  act(() => root.root.findAllByType("button").find((b) => b.children.includes("Table"))!.props.onClick());
  expect(root.root.findAllByType("table")).toHaveLength(2); // coverage table + advanced calibration table
  expect(JSON.stringify(root.toJSON())).toContain("Intended coverage");
  expect(JSON.stringify(root.toJSON())).toContain("90.0%");
});

it("shows loading, a server error, and a working retry", async () => {
  let reject!: (reason: Error) => void;
  const fetch = vi.fn().mockImplementationOnce(() => new Promise((_resolve, fail) => { reject = fail; }))
    .mockResolvedValueOnce({ ok: true, json: async () => fixture });
  vi.stubGlobal("fetch", fetch);
  act(() => { root = create(<Validation colors={colors} />); });
  expect(JSON.stringify(root.toJSON())).toContain("Loading the historical validation study");
  await act(async () => reject(new Error("503 Study temporarily unavailable")));
  expect(root.root.findByProps({ role: "alert" })).toBeTruthy();
  expect(JSON.stringify(root.toJSON())).toContain("503 Study temporarily unavailable");
  await act(async () => root.root.findAllByType("button").find((b) => b.children.includes("Try again"))!.props.onClick());
  expect(root.root.findByProps({ "aria-label": "Selected validation results" })).toBeTruthy();
});

it("shows an empty study and a missing combination without inventing results", async () => {
  await render({ ...fixture, scenarios: [], reliability: [] });
  expect(JSON.stringify(root.toJSON())).toContain("No historical validation results have been published");
  act(() => root.unmount());
  const scenarios = fixture.scenarios.filter((r) => !(r.horizon_months === 12 && r.qqq_weight === 0.5));
  const reliability = fixture.reliability.filter((r) => !(r.horizon_months === 12 && r.qqq_weight === 0.5));
  await render({ ...fixture, scenarios, reliability });
  expect(JSON.stringify(root.toJSON())).toContain("This combination was not part of the saved study");
  expect(root.root.findAllByType(ChartCard)).toHaveLength(0);
});

it("validates the shipped study and rejects corrupted probabilities or duplicate settings", () => {
  expect(parseValidationStudy(fixture).scenarios).toHaveLength(20);
  const bad = structuredClone(fixture);
  bad.scenarios[0].coverage_90 = 1.5;
  expect(() => parseValidationStudy(bad)).toThrow("invalid");
  const duplicate = structuredClone(fixture);
  duplicate.scenarios.push(duplicate.scenarios[0]);
  expect(() => parseValidationStudy(duplicate)).toThrow("duplicate");
});
