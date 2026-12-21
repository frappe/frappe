import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  LUCIDE_NAMES,
  customAnswer,
  customIcon,
  fakeCreateResource,
  settle,
  stubSpriteFetch,
} from "./iconTestServer";

const { createResource, frappeRequest } = vi.hoisted(() => ({
  createResource: vi.fn(),
  frappeRequest: vi.fn(),
}));
vi.mock("frappe-ui", () => ({ createResource, frappeRequest }));

// The source keeps one sprite per page, so each test loads a fresh copy of it.
async function freshSource() {
  vi.resetModules();
  return await import("../iconSource");
}

beforeEach(() => {
  createResource.mockImplementation(fakeCreateResource);
  customAnswer.value = undefined;
});

afterEach(() => {
  for (const id of ["framework-ui-icon-sprite", "all-symbols", "lucide-sprite"])
    document.getElementById(id)?.remove();
  delete (window as { frappe?: unknown }).frappe;
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

// Desk's page: `#all-symbols` holds the bundled files and boot's Custom Icons, as `icon-<name>`.
function deskPage(customNames: string[]) {
  const sprite = document.createElement("div");
  sprite.id = "all-symbols";
  sprite.innerHTML = `<svg id="frappe-symbols"><symbol id="icon-mail"></symbol><symbol id="icon-star"></symbol></svg>`;
  sprite.insertAdjacentHTML(
    "beforeend",
    `<svg>${customNames.map((name) => customIcon(name).symbol).join("")}</svg>`
  );
  document.body.append(sprite);
  (window as { frappe?: unknown }).frappe = {
    boot: {
      custom_icons: customNames.map((name) => ({
        name,
        symbol: customIcon(name).symbol,
      })),
    },
  };
  return sprite;
}

// frappe-ui's spritePlugin: lucide-static's symbols under bare ids in `#lucide-sprite`.
function frappeUIPage() {
  const sprite = document.createElement("div");
  sprite.id = "lucide-sprite";
  sprite.innerHTML = `<svg><symbol id="mail"></symbol><symbol id="map-pin"></symbol></svg>`;
  document.body.prepend(sprite);
}

describe("a page with no sprite", () => {
  it("fetches the Lucide sprite once and indexes its names", async () => {
    const fetch = stubSpriteFetch();
    const { LUCIDE_SPRITE_URL, iconSets, loadIcons, symbolId } =
      await freshSource();
    await Promise.all([loadIcons(), loadIcons()]);
    await loadIcons();
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch.mock.calls[0][0]).toBe(LUCIDE_SPRITE_URL);
    expect(iconSets.lucide).toEqual(LUCIDE_NAMES);
    expect(symbolId("mail")).toBe("icon-mail");
    expect(
      document.querySelector("#framework-ui-icon-sprite symbol#icon-mail")
    ).not.toBeNull();
  });

  it("asks again after a failed sprite request", async () => {
    const fetch = vi.fn(
      async () => new Response("", { status: 500, statusText: "Server Error" })
    );
    vi.stubGlobal("fetch", fetch);
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    const { loadIcons } = await freshSource();
    await loadIcons();
    await loadIcons();
    expect(fetch).toHaveBeenCalledTimes(2);
    error.mockRestore();
  });
});

describe("Custom Icons outside desk", () => {
  it("reads them through one cached GET resource", async () => {
    stubSpriteFetch();
    const { CUSTOM_ICONS_URL, loadIcons } = await freshSource();
    await loadIcons();
    await loadIcons();
    expect(createResource).toHaveBeenCalledTimes(1);
    expect(createResource.mock.calls[0][0]).toMatchObject({
      url: CUSTOM_ICONS_URL,
      method: "GET",
      cache: "Custom Icons",
    });
  });

  it("adds them to the sprite after Lucide, so a bundled name wins as on desk", async () => {
    stubSpriteFetch();
    customAnswer.value = {
      icons: [customIcon("acme-logo"), customIcon("mail")],
      has_more: false,
    };
    const { iconSets, loadIcons } = await freshSource();
    await loadIcons();
    await settle();
    expect(iconSets.custom).toEqual(["acme-logo", "mail"]);
    expect(iconSets.lucide).not.toContain("mail");
    const ids = [
      ...document.querySelectorAll("#framework-ui-icon-sprite symbol"),
    ].map((symbol) => symbol.id);
    expect(ids.indexOf("icon-mail")).toBeLessThan(ids.lastIndexOf("icon-mail"));
    expect(ids).toContain("icon-acme-logo");
  });

  it("draws icons that arrive later, such as a refreshed answer", async () => {
    stubSpriteFetch();
    const { iconSets, loadIcons } = await freshSource();
    await loadIcons();
    const before = iconSets.version;
    customAnswer.value = { icons: [customIcon("acme-logo")], has_more: false };
    await settle();
    expect(iconSets.custom).toEqual(["acme-logo"]);
    expect(iconSets.version).toBeGreaterThan(before);
  });

  it("pages through every icon, at most five pages", async () => {
    stubSpriteFetch();
    const { loadIcons } = await freshSource();
    await loadIcons();
    const fetchPages = createResource.mock.calls[0][0].resourceFetcher;
    const page = (start: number, more: boolean) => ({
      icons: [customIcon(`acme-${start}`)],
      has_more: more,
    });

    frappeRequest.mockImplementation(async ({ params }) =>
      page(params.start, params.start < 2)
    );
    expect(
      (await fetchPages({ url: "x", params: {} })).icons.map(
        (i: any) => i.icon_name
      )
    ).toEqual(["acme-0", "acme-1", "acme-2"]);
    expect(
      frappeRequest.mock.calls.map(([options]) => options.params.start)
    ).toEqual([0, 1, 2]);

    frappeRequest.mockClear();
    frappeRequest.mockImplementation(async ({ params }) =>
      page(params.start, true)
    );
    const capped = await fetchPages({ url: "x", params: {} });
    expect(frappeRequest).toHaveBeenCalledTimes(5);
    expect(capped.has_more).toBe(true);
  });
});

describe("a sprite already on the page", () => {
  it("uses desk's sprite and boot's Custom Icons: no request", async () => {
    const fetch = stubSpriteFetch();
    deskPage(["acme-logo"]);
    const { iconSets, loadIcons, symbolId } = await freshSource();
    await loadIcons();
    expect(fetch).not.toHaveBeenCalled();
    expect(createResource).not.toHaveBeenCalled();
    expect(iconSets.lucide).toEqual(["mail", "star"]);
    expect(iconSets.custom).toEqual(["acme-logo"]);
    expect(symbolId("mail")).toBe("icon-mail");
    expect(symbolId("acme-logo")).toBe("icon-acme-logo");
    expect(document.getElementById("framework-ui-icon-sprite")).toBeNull();
  });

  it("follows desk's sprite while its icon files arrive", async () => {
    stubSpriteFetch();
    const sprite = deskPage([]);
    sprite.innerHTML = "";
    const { iconSets, loadIcons } = await freshSource();
    await loadIcons();
    expect(iconSets.lucide).toEqual([]);
    sprite.insertAdjacentHTML(
      "beforeend",
      `<svg><symbol id="icon-folder"></symbol></svg>`
    );
    await settle();
    expect(iconSets.lucide).toEqual(["folder"]);
  });

  it("uses frappe-ui's sprite under its bare ids, and reads Custom Icons with one GET", async () => {
    const fetch = stubSpriteFetch();
    frappeUIPage();
    customAnswer.value = { icons: [customIcon("acme-logo")], has_more: false };
    const { iconSets, loadIcons, symbolId } = await freshSource();
    await loadIcons();
    await settle();
    expect(fetch).not.toHaveBeenCalled();
    expect(createResource).toHaveBeenCalledTimes(1);
    expect(iconSets.lucide).toEqual(["mail", "map-pin"]);
    expect(symbolId("mail")).toBe("mail");
    expect(symbolId("acme-logo")).toBe("icon-acme-logo");
    expect(
      document.querySelector("#framework-ui-icon-sprite symbol#icon-acme-logo")
    ).not.toBeNull();
    expect(
      document.querySelector("#framework-ui-icon-sprite [data-part=lucide]")!
        .innerHTML
    ).toBe("");
  });

  it("draws each name from the sprite that holds it", async () => {
    stubSpriteFetch();
    frappeUIPage();
    customAnswer.value = { icons: [customIcon("acme-logo")], has_more: false };
    await freshSource();
    // The same fresh module graph as the source, so the icon reads the same sprite state.
    const { createApp, h } = await import("vue");
    const SpriteIcon = (await import("../SpriteIcon.vue")).default;
    const host = document.createElement("div");
    document.body.append(host);
    const app = createApp({
      render: () => [
        h(SpriteIcon, { name: "mail" }),
        h(SpriteIcon, { name: "acme-logo" }),
      ],
    });
    app.mount(host);
    await settle();
    const hrefs = [...host.querySelectorAll("use")].map((use) =>
      use.getAttribute("href")
    );
    expect(hrefs).toEqual(["#mail", "#icon-acme-logo"]);
    app.unmount();
    host.remove();
  });
});
