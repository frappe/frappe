import { reactive, readonly, ref, type App } from "vue";
import type { Router, RouteLocationNormalized } from "vue-router";

import {
  fetchBootConfig,
  fetchPublicNames,
  loadPulseClient,
  type BootConfig,
  type PulseAnonymousMode,
  type PulseClient,
  type PublicNames,
  type PulseContext,
} from "./pulse";

let client: PulseClient | null = null;
let removePageviewHook: (() => void) | null = null;
let lastOptions: TelemetryPluginOptions | null = null;
let lastFullPath = "";
let installing: Promise<void> = Promise.resolve();
let askAgainTimer: ReturnType<typeof setTimeout> | null = null;
let askAgainRun = 0;

// A host can answer "off" for a moment while it finishes setting up a new site, and a page
// asks only once. The first page a new site's owner opens (setup) asks again a few times.
const ASK_AGAIN_AFTER_MS = [3_000, 10_000, 30_000];

// What the site's public apps ship, asked for once and only when an event is sent.
let publicNames: Promise<PublicNames> | null = null;
const CUSTOM = "custom";
// Names the app's own code chose: they go only if the app is a public one.
const APP_NAMED = ["route", "step", "from_step", "to_step"];
// The events the plugin sends for any app. Another event of an app that is not public is not
// sent: its name says what the app is.
const OWN_EVENTS = ["pageview"];
const OWN_PROPERTIES = ["route"];

const appName = ref<string>();
const isEnabled = ref(false);

export function useTelemetry() {
  return reactive({
    isEnabled: readonly(isEnabled),
    disable: () => {
      stopAskingAgain();
      isEnabled.value = false;
      client?.stop();
    },
    // Installs again with what the app passed, enabled: the user just said yes, and an
    // install with its own host and key never asks the backend.
    enable: (options: TelemetryPluginOptions) => {
      stopAskingAgain();
      return telemetryPlugin.install(undefined, {
        ...(lastOptions ?? {}),
        ...options,
        enabled: true,
      });
    },
    askAgainWhileOff: () => askAgainWhileOff(0),
    capture: (event_name: string, data: Record<string, any> = {}) => {
      if (!isEnabled.value || !appName.value) return;
      send(event_name, data);
    },
    getDistinctId: () => client?.getDistinctId?.() ?? "",
  });
}

export interface TelemetryPluginOptions {
  app_name: string;
  host?: string;
  apiKey?: string;
  // `site` and `getContext` apply only with your own `host` and `apiKey`; otherwise
  // the backend's anonymous IDs are sent.
  site?: string;
  enabled?: boolean;
  getContext?: () => PulseContext;
  anonymousMode?: PulseAnonymousMode;
  clientUrl?: string;
  // Pass your vue-router to auto-capture a "pageview" per navigation (new sites only,
  // site_age <= 15 days, like desk).
  router?: Router;
  // Route → PII-safe string. Defaults to the matched path pattern (e.g. "/orders/:id").
  scrubRoute?: (to: RouteLocationNormalized) => string;
}

// A name goes out only if a public app ships it, else as "custom". An install with its own host
// and key sends what it says.
function send(event: string, data: Record<string, any>) {
  const app = appName.value;
  if (!app) return;
  if (lastOptions && hasOwnConfig(lastOptions)) return client?.capture(event, app, data);

  // in the order the events happened: the names are one promise
  publicNames ??= fetchPublicNames();
  publicNames.then((names) => {
    const isPublic = names.apps?.includes(app);
    if (!isPublic && !OWN_EVENTS.includes(event)) return;
    client?.capture(event, isPublic ? app : CUSTOM, withPublicNames(data, names, isPublic));
  });
}

function withPublicNames(data: Record<string, any>, names: PublicNames, isPublic: boolean) {
  const pick = (kind: string, name: unknown) =>
    typeof name === "string" && names[kind]?.includes(name) ? name : CUSTOM;

  // an app that is not public sends only the properties the plugin's own event has
  const scrubbed = isPublic
    ? { ...data }
    : Object.fromEntries(Object.entries(data).filter(([key]) => OWN_PROPERTIES.includes(key)));
  if ("doctype" in scrubbed) scrubbed.doctype = pick("doctypes", scrubbed.doctype);
  if ("app" in scrubbed) scrubbed.app = pick("apps", scrubbed.app);
  if (Array.isArray(scrubbed.apps)) scrubbed.apps = scrubbed.apps.map((a) => pick("apps", a));
  for (const key of APP_NAMED) {
    if (key in scrubbed && !isPublic) scrubbed[key] = CUSTOM;
  }
  return scrubbed;
}

function defaultScrubRoute(to: RouteLocationNormalized): string {
  const matched = to.matched[to.matched.length - 1];
  // no `to.path` fallback: an unmatched path still has its names in it
  return matched?.path || "";
}

export const telemetryPlugin = {
  install(_app: App | undefined, options: TelemetryPluginOptions) {
    installing = installTelemetry(options);
    return installing;
  },
};

async function installTelemetry(options: TelemetryPluginOptions) {
  lastOptions = options;
  appName.value = options.app_name;

  if (!appName.value) {
    console.warn(
      `Telemetry plugin installed without app_name. \n` +
        `To enable telemetry, please provide the app_name while installing the plugin: \n` +
        `app.use(telemetryPlugin, { app_name: 'your_app_name' })`,
    );
    return;
  }

  // An install with its own host and key says who it sends as. Otherwise the backend
  // does, and `site` and `getContext` are ignored so no app can send either by name.
  const ownConfig = hasOwnConfig(options);
  const fetched: BootConfig = ownConfig ? {} : await fetchBootConfig();
  publicNames = null;

  const getContext =
    (ownConfig && options.getContext) || (() => ({ user: fetched.user }));

  // Reinstalls (tests, HMR, SSR-per-request) reuse the module singletons, so tear
  // down the previous client's flush timer and router hook before replacing them.
  client?.stop();
  removePageviewHook?.();
  removePageviewHook = null;

  client = await loadPulseClient({
    host: options.host ?? fetched.host,
    apiKey: options.apiKey ?? fetched.key,
    site: ownConfig ? options.site : fetched.site,
    enabled: options.enabled ?? fetched.enabled ?? false,
    getContext,
    anonymousMode: options.anonymousMode,
    clientUrl: options.clientUrl ?? fetched.client_url,
  });
  if (!client) return;

  isEnabled.value = await client.init();
  if (isEnabled.value) {
    removePageviewHook = setupPageviewTracking(options, fetched.site_age);
  }
}

function hasOwnConfig(options: TelemetryPluginOptions) {
  return options.host != null && options.apiKey != null;
}

function askAgainWhileOff(attempt: number) {
  stopAskingAgain();
  const run = askAgainRun;
  const options = lastOptions;
  if (isEnabled.value || !options || options.enabled === false || hasOwnConfig(options)) return;
  if (attempt >= ASK_AGAIN_AFTER_MS.length) return;

  askAgainTimer = setTimeout(async () => {
    askAgainTimer = null;
    await installing;
    if (run !== askAgainRun || isEnabled.value) return;
    await telemetryPlugin.install(undefined, options);
    if (run === askAgainRun) askAgainWhileOff(attempt + 1);
  }, ASK_AGAIN_AFTER_MS[attempt]);
}

function stopAskingAgain() {
  askAgainRun++;
  if (askAgainTimer) clearTimeout(askAgainTimer);
  askAgainTimer = null;
}

// Older backends omit site_age → track anyway (permissive, matching desk's
// `site_age && site_age > 15` skip check).
function setupPageviewTracking(
  options: TelemetryPluginOptions,
  site_age: number | undefined,
): (() => void) | null {
  if (!options.router || (site_age && site_age > 15)) return null;

  const scrub = options.scrubRoute || defaultScrubRoute;
  const capturePageview = (to: RouteLocationNormalized) => {
    // Dedupe so the initial capture and afterEach can't double-count the same route.
    if (!isEnabled.value || !appName.value || to.fullPath === lastFullPath)
      return;
    lastFullPath = to.fullPath;
    send("pageview", { route: scrub(to) });
  };

  // afterEach missed the initial navigation if it resolved during install's awaits,
  // so capture the landing route once the router is ready.
  options.router.isReady().then(() => {
    if (options.router) capturePageview(options.router.currentRoute.value);
  });
  return options.router.afterEach((to) => capturePageview(to));
}
