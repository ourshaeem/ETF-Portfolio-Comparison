// Small chart helpers shared by the views: clean axis ticks and a category tick that
// marks the reader's current selection.
import { Colors } from "./theme";

export const axis = (c: Colors) => ({ tick: { fill: c.muted, fontSize: 12 }, tickLine: false });

/** Evenly spaced share ticks from 0 up past `max` (e.g. 0, 10%, 20% ... 50%). */
export function pctTicks(max: number, floor = 0.1): number[] {
  const m = Math.max(max, floor);
  const step = m <= 0.1 ? 0.02 : m <= 0.25 ? 0.05 : m <= 0.6 ? 0.1 : m <= 1 ? 0.25 : 0.5;
  const n = Math.ceil(m / step - 1e-9);
  return Array.from({ length: n + 1 }, (_, i) => Number((i * step).toFixed(4)));
}

/** Round-dollar ticks inside [lo, hi] (about five of them). */
export function moneyTicks(lo: number, hi: number): number[] {
  const steps = [1e3, 2e3, 2.5e3, 5e3, 1e4, 2e4, 2.5e4, 5e4, 1e5, 2e5, 2.5e5, 5e5, 1e6];
  const step = steps.find((s) => (hi - lo) / s <= 6) ?? 1e6;
  const out: number[] = [];
  for (let t = Math.ceil(lo / step) * step; t <= hi + 1e-6; t += step) out.push(t);
  return out;
}

/** X tick for a category axis: the selected category in ink and semibold, the rest muted. */
export function categoryTick(selected: string, colors: Colors) {
  return (p: any) => {
    const on = p.payload?.value === selected;
    return (
      <text x={p.x} y={p.y + 14} textAnchor="middle" fontSize={12} fontWeight={on ? 650 : 400} fill={on ? colors.ink : colors.muted}>
        {p.payload?.value}
      </text>
    );
  };
}
