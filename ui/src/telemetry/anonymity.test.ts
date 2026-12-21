/**
 * @vitest-environment jsdom
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createMemoryHistory, createRouter } from "vue-router";

const pulse = vi.hoisted(() => ({
  fetchBootConfig: vi.fn(),
  loadPulseClient: vi.fn(),
}));

vi.mock("./pulse", () => pulse);

import { telemetryPlugin, useTelemetry } from "./telemetry";

const page = { template: "<div />" };
const capture = vi.fn();

beforeEach(() => {
  capture.mockReset();
  pulse.fetchBootConfig.mockReset().mockResolvedValue({
    enabled: true,
    site: "site_0123456789abcdef",
    user: "user_0123456789abcdef",
  });
  pulse.loadPulseClient.mockReset().mockImplementation(async () => ({
    init: async () => true,
    capture,
    stop: vi.fn(),
    flush: vi.fn(),
    setEnabled: vi.fn(),
  }));
});

afterEach(() => useTelemetry().disable());

describe("what an app sends about its pages", () => {
  it("sends route patterns, never the names in the address", async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: ["/", "/:doctype", "/:doctype/:name", "/print/:doctype/:name", "/reports/:report"]
        .map((path) => ({ path, component: page })),
    });
    await router.push("/");
    await telemetryPlugin.install(undefined, { app_name: "suite", router });
    await router.isReady();

    await router.push("/Customer/ACME-SECRET-0001");
    await router.push("/print/Customer/ACME-SECRET-0001");
    await router.push("/reports/ACME%20SECRET%20revenue");
    await router.push("/Customer?customer_name=ACME-SECRET#ACME-SECRET");
    await router.push("/no/such/page/ACME-SECRET-0001");

    const routes = capture.mock.calls.map(([, , props]) => props.route);
    expect(routes).toEqual([
      "/",
      "/:doctype/:name",
      "/print/:doctype/:name",
      "/reports/:report",
      "/:doctype",
      "",
    ]);
    expect(JSON.stringify(capture.mock.calls)).not.toContain("SECRET");
  });

  it("lets an app name its own site and user only when it sends with its own key", async () => {
    const mine = {
      app_name: "suite",
      site: "acme.example.com",
      getContext: () => ({ user: "priya@example.com", team: "TEAM-00001" }),
    };

    await telemetryPlugin.install(undefined, mine);
    const [viaBackend] = pulse.loadPulseClient.mock.calls[0];
    expect(viaBackend.site).toBe("site_0123456789abcdef");
    expect(viaBackend.getContext()).toEqual({ user: "user_0123456789abcdef" });

    await telemetryPlugin.install(undefined, { ...mine, host: "https://p.example.com", apiKey: "k" });
    const [own] = pulse.loadPulseClient.mock.calls[1];
    expect(own.site).toBe("acme.example.com");
    expect(own.getContext()).toEqual(mine.getContext());
  });
});
