// Drafts kept in the browser: a reload brings them back, a send or Discard drops them, and a
// blocked storage leaves the writer working.
import { afterEach, describe, expect, it, vi } from "vitest";
import { nextTick } from "vue";

const KEY = "framework-ui-email-drafts:";
const ATTACHMENT = {
  name: "FILE-1",
  file_name: "deck.pdf",
  file_url: "/private/files/deck.pdf",
  file_type: "PDF",
};

/** The store as a page loads it after a reload. */
async function reload() {
  vi.resetModules();
  return import("../emailStore");
}

afterEach(() => {
  vi.restoreAllMocks();
  localStorage.clear();
});

describe("email drafts in the browser", () => {
  it("come back after a reload, attachments as their File records", async () => {
    const store = await reload();
    store.saveEmailDraft("Lead", "L-1", {
      to: ["ada@example.com"],
      content: "<p>Half written</p>",
      attachments: [ATTACHMENT],
    });
    await nextTick();

    const reloaded = await reload();
    expect(reloaded.hasEmailDraft("Lead", "L-1")).toBe(true);
    expect(reloaded.readEmailDraft("Lead", "L-1")).toMatchObject({
      to: ["ada@example.com"],
      content: "<p>Half written</p>",
      attachments: [ATTACHMENT],
    });
  });

  it("are dropped from the browser when the draft is cleared, as a send or Discard does", async () => {
    const store = await reload();
    store.saveEmailDraft("Lead", "L-1", { content: "<p>Hi</p>" });
    await nextTick();
    store.clearEmailDraft("Lead", "L-1");
    await nextTick();
    expect(localStorage.getItem(KEY)).toBeNull();
    expect((await reload()).hasEmailDraft("Lead", "L-1")).toBe(false);
  });

  it("skip what the browser holds that is not a draft", async () => {
    localStorage.setItem(
      KEY,
      JSON.stringify([
        1,
        ["x", null],
        ['["Lead","L-1"]', { content: "<p>Hi</p>" }],
      ])
    );
    const store = await reload();
    expect(store.readEmailDraft("Lead", "L-1").content).toBe("<p>Hi</p>");

    localStorage.setItem(KEY, "not json");
    expect((await reload()).hasEmailDraft("Lead", "L-1")).toBe(false);
  });

  it("stay in the tab when the storage is blocked", async () => {
    vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });
    vi.spyOn(Storage.prototype, "setItem").mockImplementation(() => {
      throw new DOMException("blocked", "SecurityError");
    });
    const store = await reload();
    store.saveEmailDraft("Lead", "L-1", { content: "<p>Hi</p>" });
    await nextTick();
    expect(store.readEmailDraft("Lead", "L-1").content).toBe("<p>Hi</p>");
  });
});
