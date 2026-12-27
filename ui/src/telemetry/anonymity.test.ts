/**
 * @vitest-environment jsdom
 */

import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createMemoryHistory, createRouter } from "vue-router";

const pulse = vi.hoisted(() => ({
  fetchBootConfig: vi.fn(),
  fetchPublicNames: vi.fn(),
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
  pulse.fetchPublicNames.mockReset().mockResolvedValue({
    apps: ["frappe", "suite"],
    doctypes: ["Customer", "ToDo"],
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

  it("sends custom for a route of an app that is not a public one", async () => {
    const router = createRouter({
      history: createMemoryHistory(),
      routes: ["/", "/:doctype/:name"].map((path) => ({ path, component: page })),
    });
    await router.push("/");
    await telemetryPlugin.install(undefined, { app_name: "acme_integrations", router });
    await router.isReady();
    await router.push("/Customer/ACME-SECRET-0001");

    const routes = capture.mock.calls.map(([, , props]) => props.route);
    expect(routes).toEqual(["custom", "custom"]);
    expect(capture.mock.calls.map(([, app]) => app)).toEqual(["custom", "custom"]);
    expect(JSON.stringify(capture.mock.calls)).not.toContain("acme_integrations");
  });
});

describe("what an app sends in an event", () => {
  it("sends a doctype only if a public app ships it", async () => {
    await telemetryPlugin.install(undefined, { app_name: "suite" });
    const { capture: send } = useTelemetry();

    send("email_sent", { doctype: "Customer" });
    send("email_sent", { doctype: "Tata Motors Vendor Visit" });
    send("setup_step_viewed", { step: "invite_team", apps: ["frappe", "acme_integrations"] });
    await vi.waitFor(() => expect(capture).toHaveBeenCalledTimes(3));

    expect(capture.mock.calls.map(([, , props]) => props)).toEqual([
      { doctype: "Customer" },
      { doctype: "custom" },
      { step: "invite_team", apps: ["frappe", "custom"] },
    ]);
  });

  it("sends only its pageviews for an app that is not a public one, as custom", async () => {
    await telemetryPlugin.install(undefined, { app_name: "acme_integrations" });
    const { capture: send } = useTelemetry();
    send("acme_invoice_sent", { doctype: "Customer" });
    send("pageview", { route: "acme/board", customer: "ACME Ltd" });
    await vi.waitFor(() => expect(capture).toHaveBeenCalledTimes(1));

    expect(capture.mock.calls).toEqual([["pageview", "custom", { route: "custom" }]]);
  });

  it("sends custom for everything when the backend cannot say what is public", async () => {
    pulse.fetchPublicNames.mockResolvedValue({});
    await telemetryPlugin.install(undefined, { app_name: "suite" });
    useTelemetry().capture("pageview", { doctype: "Customer", route: "a" });
    await vi.waitFor(() => expect(capture).toHaveBeenCalledTimes(1));

    expect(capture.mock.calls[0]).toEqual(["pageview", "custom", { route: "custom" }]);
  });

  it("leaves what an app sends with its own key as the app wrote it", async () => {
    await telemetryPlugin.install(undefined, {
      app_name: "acme_integrations",
      host: "https://p.example.com",
      apiKey: "k",
    });
    useTelemetry().capture("email_sent", { doctype: "Tata Motors Vendor Visit" });

    expect(capture.mock.calls[0][2]).toEqual({ doctype: "Tata Motors Vendor Visit" });
    expect(pulse.fetchPublicNames).not.toHaveBeenCalled();
  });
});
