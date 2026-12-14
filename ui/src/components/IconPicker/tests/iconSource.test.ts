import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { nextTick } from "vue";
import {
  customAnswer,
  customIcon,
  fakeCreateResource,
  settle,
  stubSpriteFetch,
  LUCIDE_NAMES,
} from "./iconTestServer";

const { createResource } = vi.hoisted(() => ({ createResource: vi.fn() }));
vi.mock("frappe-ui", async (original) => ({
  ...(await original<object>()),
  createResource,
}));

import {
  CUSTOM_ICONS_URL,
  LUCIDE_SPRITE_URL,
  iconSets,
  loadIcons,
  resetIcons,
} from "../iconSource";

beforeEach(() => {
  createResource.mockImplementation(fakeCreateResource);
  customAnswer.value = undefined;
});

afterEach(() => {
  resetIcons();
  vi.unstubAllGlobals();
  vi.clearAllMocks();
});

describe("loadIcons", () => {
  it("fetches the Lucide sprite once per page and indexes its names", async () => {
    const fetch = stubSpriteFetch();
    await Promise.all([loadIcons(), loadIcons()]);
    await loadIcons();
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch.mock.calls[0][0]).toBe(LUCIDE_SPRITE_URL);
    expect(iconSets.lucide).toEqual(LUCIDE_NAMES);
    expect(
      document.querySelector("#framework-ui-icon-sprite symbol#icon-mail")
    ).not.toBeNull();
  });

  it("reads the Custom Icons through one cached GET resource", async () => {
    stubSpriteFetch();
    await loadIcons();
    await loadIcons();
    expect(createResource).toHaveBeenCalledTimes(1);
    expect(createResource.mock.calls[0][0]).toMatchObject({
      url: CUSTOM_ICONS_URL,
      method: "GET",
      cache: "Custom Icons",
    });
  });

  it("adds the Custom Icons to the sprite after Lucide, so a bundled name wins as on desk", async () => {
    stubSpriteFetch();
    customAnswer.value = {
      icons: [customIcon("acme-logo"), customIcon("mail")],
      has_more: false,
    };
    await loadIcons();
    await nextTick();
    expect(iconSets.custom).toEqual(["acme-logo", "mail"]);
    const ids = [
      ...document.querySelectorAll("#framework-ui-icon-sprite symbol"),
    ].map((symbol) => symbol.id);
    expect(ids.indexOf("icon-mail")).toBeLessThan(ids.lastIndexOf("icon-mail"));
    expect(ids).toContain("icon-acme-logo");
  });

  it("draws icons that arrive later, such as a refreshed answer", async () => {
    stubSpriteFetch();
    await loadIcons();
    const before = iconSets.version;
    customAnswer.value = { icons: [customIcon("acme-logo")], has_more: false };
    await settle();
    expect(iconSets.custom).toEqual(["acme-logo"]);
    expect(iconSets.version).toBeGreaterThan(before);
  });

  it("asks again after a failed sprite request", async () => {
    const fetch = vi.fn(
      async () => new Response("", { status: 500, statusText: "Server Error" })
    );
    vi.stubGlobal("fetch", fetch);
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    await loadIcons();
    await loadIcons();
    expect(fetch).toHaveBeenCalledTimes(2);
    error.mockRestore();
  });
});
