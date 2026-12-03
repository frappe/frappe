/**
 * @vitest-environment jsdom
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const pulse = vi.hoisted(() => ({
  fetchBootConfig: vi.fn(),
  loadPulseClient: vi.fn(),
}));

vi.mock("./pulse", () => pulse);

import { telemetryPlugin, useTelemetry } from "./telemetry";

const OFF = { enabled: false };
const ON = {
  enabled: true,
  host: "https://pulse.example.com",
  key: "key",
  site: "site.example.com",
};

beforeEach(() => {
  vi.useFakeTimers();
  pulse.fetchBootConfig.mockReset().mockResolvedValue(OFF);
  pulse.loadPulseClient.mockReset().mockImplementation(async (options) => ({
    init: async () => options.enabled,
    capture: vi.fn(),
    stop: vi.fn(),
    flush: vi.fn(),
    setEnabled: vi.fn(),
  }));
});

afterEach(() => {
  useTelemetry().disable();
  vi.useRealTimers();
});

describe("askAgainWhileOff", () => {
  it("turns telemetry on once the backend answers on", async () => {
    pulse.fetchBootConfig.mockResolvedValueOnce(OFF).mockResolvedValueOnce(ON);
    const telemetry = useTelemetry();
    await telemetryPlugin.install(undefined, { app_name: "suite" });
    expect(telemetry.isEnabled).toBe(false);

    telemetry.askAgainWhileOff();
    await vi.advanceTimersByTimeAsync(3_000);

    expect(telemetry.isEnabled).toBe(true);
    expect(pulse.fetchBootConfig).toHaveBeenCalledTimes(2);
  });

  it("asks three more times at most", async () => {
    await telemetryPlugin.install(undefined, { app_name: "suite" });
    useTelemetry().askAgainWhileOff();
    await vi.advanceTimersByTimeAsync(120_000);

    expect(useTelemetry().isEnabled).toBe(false);
    expect(pulse.fetchBootConfig).toHaveBeenCalledTimes(4);
  });

  it("stops asking once telemetry is turned off", async () => {
    await telemetryPlugin.install(undefined, { app_name: "suite" });
    const telemetry = useTelemetry();
    telemetry.askAgainWhileOff();
    telemetry.disable();
    await vi.advanceTimersByTimeAsync(120_000);

    expect(pulse.fetchBootConfig).toHaveBeenCalledTimes(1);
  });

  it("does not ask when the app turned telemetry off", async () => {
    await telemetryPlugin.install(undefined, { app_name: "suite", enabled: false });
    useTelemetry().askAgainWhileOff();
    await vi.advanceTimersByTimeAsync(120_000);

    expect(pulse.fetchBootConfig).toHaveBeenCalledTimes(1);
  });
});
