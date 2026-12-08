// Goal settings shared by the simulator and the allocator. Values match the pipeline's
// cf_horizon / cf_mode reference tables (months; $ per month, negative = contribution).
export const HORIZONS = [
  { value: 3, label: "3M", long: "3 months" },
  { value: 6, label: "6M", long: "6 months" },
  { value: 12, label: "1Y", long: "1 year" },
  { value: 36, label: "3Y", long: "3 years" },
  { value: 60, label: "5Y", long: "5 years" },
] as const;

export const FLOWS = [
  { value: 0, label: "Untouched" },
  { value: 500, label: "Take $500/mo" },
  { value: 1000, label: "Take $1,000/mo" },
  { value: -500, label: "Add $500/mo" },
] as const;

export const horizonLong = (h: number) => HORIZONS.find((x) => x.value === h)?.long ?? `${h} months`;
export const horizonShort = (h: number) => HORIZONS.find((x) => x.value === h)?.label ?? `${h}M`;
export const flowLabel = (wd: number) => FLOWS.find((x) => x.value === wd)?.label ?? `$${wd}/mo`;
export const FLOOR = 25_000;
