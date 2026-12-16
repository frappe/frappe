// An email's iframe mounts once its row nears the visible part of the feed, and stays.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, type App } from "vue";
import EmailContent from "../EmailContent.vue";
import { NEAR_MARGIN } from "../nearScrollArea";

let apps: App[] = [];
let observers: FakeObserver[] = [];
let idle: IdleRequestCallback[] = [];

class FakeObserver {
  disconnected = false;
  targets: Element[] = [];
  constructor(
    public callback: IntersectionObserverCallback,
    public options: IntersectionObserverInit
  ) {
    observers.push(this);
  }
  observe(target: Element) {
    this.targets.push(target);
  }
  disconnect() {
    this.disconnected = true;
  }
  report(isIntersecting: boolean) {
    const entries = this.targets.map((target) => ({ target, isIntersecting }));
    this.callback(entries as IntersectionObserverEntry[], this as never);
  }
}

const original = globalThis.IntersectionObserver;

beforeEach(() => {
  observers = [];
  idle = [];
  globalThis.IntersectionObserver = FakeObserver as never;
  vi.stubGlobal("requestIdleCallback", (callback: IdleRequestCallback) => idle.push(callback));
});

afterEach(() => {
  apps.forEach((app) => app.unmount());
  apps = [];
  // let the queue settle so the next test starts with nothing scheduled
  idle.splice(0).forEach((callback) => callback({} as IdleDeadline));
  document.body.innerHTML = "";
  globalThis.IntersectionObserver = original;
  vi.unstubAllGlobals();
});

async function runIdle() {
  idle.shift()?.({} as IdleDeadline);
  await nextTick();
}

function placeAt(el: Element, top: number) {
  el.getBoundingClientRect = () => ({ top, bottom: top + 40 }) as DOMRect;
}

async function render() {
  const feed = document.createElement("div");
  feed.style.overflowY = "auto";
  const host = document.createElement("div");
  feed.appendChild(host);
  document.body.appendChild(feed);
  const app = createApp({ render: () => h(EmailContent, { content: "<p>Hello</p>" }) });
  app.mount(host);
  apps.push(app);
  await nextTick();
  return { feed, host };
}

describe("EmailContent", () => {
  it("draws a placeholder, not the iframe, while its row is far from view", async () => {
    const { host } = await render();
    observers[0].report(false);
    await nextTick();

    expect(host.querySelector("iframe")).toBeNull();
    expect(host.querySelector("[aria-hidden]")).not.toBeNull();
  });

  it("watches its row against the feed's scroll area, a screen ahead", async () => {
    const { feed } = await render();

    expect(observers[0].options.root).toBe(feed);
    expect(observers[0].options.rootMargin).toBe(NEAR_MARGIN);
  });

  it("mounts the iframe once its row nears view and the page is idle, and stops watching", async () => {
    const { host } = await render();
    observers[0].report(true);
    await nextTick();

    expect(host.querySelector("iframe")).toBeNull();
    expect(observers[0].disconnected).toBe(false);
    await runIdle();
    expect(host.querySelector("iframe")).not.toBeNull();
    expect(observers[0].disconnected).toBe(true);
  });

  it("mounts the row nearest the view first", async () => {
    const far = await render();
    const near = await render();
    placeAt(observers[0].targets[0], 3000);
    placeAt(observers[1].targets[0], 0);
    observers.forEach((observer) => observer.report(true));

    await runIdle();
    expect(near.host.querySelector("iframe")).not.toBeNull();
    expect(far.host.querySelector("iframe")).toBeNull();
  });

  it("drops a row scrolled away before its turn, and mounts it if it comes back", async () => {
    const { host } = await render();
    observers[0].report(true);
    observers[0].report(false);

    await runIdle();
    expect(host.querySelector("iframe")).toBeNull();
    observers[0].report(true);
    await runIdle();
    expect(host.querySelector("iframe")).not.toBeNull();
  });

  it("mounts rows that came near together one per idle moment", async () => {
    const first = await render();
    const second = await render();
    observers.forEach((observer) => observer.report(true));

    await runIdle();
    expect(first.host.querySelector("iframe")).not.toBeNull();
    expect(second.host.querySelector("iframe")).toBeNull();
    await runIdle();
    expect(second.host.querySelector("iframe")).not.toBeNull();
  });

  it("drops a row unmounted before its turn", async () => {
    const first = await render();
    await render();
    observers.forEach((observer) => observer.report(true));
    apps[0].unmount();
    apps.shift();

    await runIdle();
    expect(first.host.querySelector("iframe")).toBeNull();
    expect(document.querySelectorAll("iframe")).toHaveLength(1);
  });

  it("mounts the iframe at once where IntersectionObserver is missing", async () => {
    globalThis.IntersectionObserver = undefined as never;
    const { host } = await render();

    expect(host.querySelector("iframe")).not.toBeNull();
  });
});
