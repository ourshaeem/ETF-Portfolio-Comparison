import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { act, create, ReactTestRenderer } from "react-test-renderer";
import { useCachedApi } from "./useCachedApi";

let root: ReactTestRenderer;
let result: ReturnType<typeof useCachedApi<string>>;

function Probe({ query, load, delay = 0, debounceKey }: {
  query: string; load: (signal: AbortSignal) => Promise<string>; delay?: number; debounceKey?: unknown;
}) {
  result = useCachedApi(query, load, delay, debounceKey);
  return null;
}

async function tick(ms = 0) {
  await act(async () => { vi.advanceTimersByTime(ms); });
}

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => {
  act(() => root?.unmount());
  vi.useRealTimers();
});

describe("simulator requests", () => {
  it("shows a cached selection immediately, without another request or slider delay", async () => {
    const load = vi.fn(async () => "50% result");
    act(() => { root = create(<Probe query="cache:50" load={load} delay={120} />); });
    await tick(120);
    expect(result.data).toBe("50% result");
    act(() => { root.update(<Probe query="cache:75" load={load} delay={120} />); });
    expect(result.data).toBeNull();
    act(() => { root.update(<Probe query="cache:50" load={load} delay={120} />); });
    expect(result.data).toBe("50% result");
    expect(result.loading).toBe(false);
    expect(load).toHaveBeenCalledTimes(1);
  });

  it("coalesces rapid changes into a request for the final selection", async () => {
    const load = vi.fn(async () => "latest");
    act(() => { root = create(<Probe query="rapid:50" load={load} delay={120} />); });
    await tick();
    load.mockClear();
    act(() => { root.update(<Probe query="rapid:55" load={load} delay={120} />); });
    await tick(60);
    act(() => { root.update(<Probe query="rapid:60" load={load} delay={120} />); });
    await tick(119);
    expect(load).not.toHaveBeenCalled();
    await tick(1);
    expect(load).toHaveBeenCalledTimes(1);
    expect(result.data).toBe("latest");
  });

  it("delays only allocation changes, not initial loads, buttons, or retries", async () => {
    const load = vi.fn(async () => "result");
    act(() => { root = create(<Probe query="controls:50:6" load={load} delay={300} debounceKey={50} />); });
    await tick();
    expect(load).toHaveBeenCalledTimes(1);
    act(() => { root.update(<Probe query="controls:50:12" load={load} delay={300} debounceKey={50} />); });
    await tick();
    expect(load).toHaveBeenCalledTimes(2);
    act(() => { root.update(<Probe query="controls:75:12" load={load} delay={300} debounceKey={75} />); });
    await tick(299);
    expect(load).toHaveBeenCalledTimes(2);
    await tick(1);
    expect(load).toHaveBeenCalledTimes(3);
    act(() => result.retry());
    await tick();
    expect(load).toHaveBeenCalledTimes(4);
  });

  it("evicts the least recently used entry rather than a frequently revisited setting", async () => {
    const load = vi.fn(async () => "cached");
    act(() => { root = create(<Probe query="lru:hot" load={load} />); });
    await tick();
    for (let i = 0; i < 127; i++) {
      act(() => { root.update(<Probe query={`lru:${i}`} load={load} />); });
      await tick();
    }
    act(() => { root.update(<Probe query="lru:hot" load={load} />); });
    expect(load).toHaveBeenCalledTimes(128);
    act(() => { root.update(<Probe query="lru:127" load={load} />); });
    await tick();
    act(() => { root.update(<Probe query="lru:hot" load={load} />); });
    expect(load).toHaveBeenCalledTimes(129);
    act(() => { root.update(<Probe query="lru:0" load={load} />); });
    await tick();
    expect(load).toHaveBeenCalledTimes(130);
  });

  it("aborts obsolete requests and ignores late results even if the transport ignores abort", async () => {
    let oldSignal: AbortSignal;
    let finishOld: (value: string) => void = () => {};
    const old = (signal: AbortSignal) => {
      oldSignal = signal;
      return new Promise<string>((resolve) => { finishOld = resolve; });
    };
    act(() => { root = create(<Probe query="race:old" load={old} />); });
    await tick();
    act(() => { root.update(<Probe query="race:new" load={async () => "new"} />); });
    expect(oldSignal!.aborted).toBe(true);
    expect(result.data).toBeNull();
    await tick();
    await act(async () => { finishOld("old"); });
    expect(result.data).toBe("new");
    act(() => { root.update(<Probe query="race:old" load={old} />); });
    expect(result.data).toBeNull(); // the aborted result must not populate the cache
  });

  it("does not show previous data or errors under a different selection", async () => {
    act(() => { root = create(<Probe query="labels:good" load={async () => "good"} />); });
    await tick();
    act(() => { root.update(<Probe query="labels:bad" load={async () => { throw new Error("offline"); }} />); });
    expect(result.data).toBeNull();
    await tick();
    expect(result.error).toBe("offline");
    act(() => { root.update(<Probe query="labels:next" load={() => new Promise(() => {})} />); });
    expect(result.error).toBeNull();
    expect(result.loading).toBe(true);
  });

  it("refetches expired entries when revisiting a selection", async () => {
    const load = vi.fn(async () => "fresh");
    act(() => { root = create(<Probe query="expiry:a" load={load} />); });
    await tick();
    act(() => { root.update(<Probe query="expiry:b" load={load} />); });
    await tick(60_001);
    act(() => { root.update(<Probe query="expiry:a" load={load} />); });
    expect(result.data).toBeNull();
    await tick();
    expect(load).toHaveBeenCalledTimes(3);
  });

  it("allows retrying a failed request and clears the failure", async () => {
    const load = vi.fn<(_: AbortSignal) => Promise<string>>()
      .mockRejectedValueOnce(new Error("offline")).mockResolvedValueOnce("recovered");
    act(() => { root = create(<Probe query="retry" load={load} />); });
    await tick();
    expect(result.error).toBe("offline");
    act(() => result.retry());
    expect(result.error).toBeNull();
    await tick();
    expect(result.data).toBe("recovered");
    expect(load).toHaveBeenCalledTimes(2);
  });

  it("aborts requests when leaving the tab", async () => {
    let signal: AbortSignal;
    const load = (value: AbortSignal) => { signal = value; return new Promise<string>(() => {}); };
    act(() => { root = create(<Probe query="unmount" load={load} />); });
    await tick();
    act(() => root.unmount());
    expect(signal!.aborted).toBe(true);
  });
});
