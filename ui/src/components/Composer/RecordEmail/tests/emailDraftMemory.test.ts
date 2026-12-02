// Drafts kept in the browser: one key per user and record, a reload brings them back, a send or
// Discard drops them, other tabs stay in step, and a blocked or full storage leaves the writer
// working.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const ATTACHMENT = {
  name: "FILE-1",
  file_name: "deck.pdf",
  file_url: "/private/files/deck.pdf",
  file_type: "PDF",
};
const DAY = 24 * 60 * 60 * 1000;

const keyOf = (user: string, name: string) =>
  `framework-ui-email-draft:${JSON.stringify([user, "Lead", name])}`;
const stored = (user: string, name: string) =>
  localStorage.getItem(keyOf(user, name));

function signIn(user: string | null) {
  document.cookie = user
    ? `user_id=${user}`
    : "user_id=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
}

/** The page hides, as a reload does, and the store loads again. */
async function reload() {
  dispatchEvent(new Event("pagehide"));
  vi.resetModules();
  return import("../emailStore");
}

/** Puts `overrides` over the browser's storage, as a full or blocked one behaves. */
function stubStorage(overrides: Partial<Storage>) {
  const real = localStorage;
  vi.stubGlobal("localStorage", {
    get length() {
      return real.length;
    },
    key: (index: number) => real.key(index),
    getItem: (key: string) => real.getItem(key),
    setItem: (key: string, value: string) => real.setItem(key, value),
    removeItem: (key: string) => real.removeItem(key),
    ...overrides,
  });
}

function otherTab(key: string, newValue: string | null) {
  if (newValue === null) localStorage.removeItem(key);
  else localStorage.setItem(key, newValue);
  dispatchEvent(
    new StorageEvent("storage", { key, newValue, storageArea: localStorage })
  );
}

beforeEach(() => signIn("ada@example.com"));
afterEach(() => {
  vi.unstubAllGlobals();
  vi.useRealTimers();
  dispatchEvent(new Event("pagehide"));
  localStorage.clear();
  signIn(null);
});

describe("email drafts in the browser", () => {
  it("come back after a reload, attachments as their File records", async () => {
    const store = await reload();
    store.saveEmailDraft("Lead", "L-1", {
      to: ["ada@example.com"],
      content: "<p>Half written</p>",
      attachments: [ATTACHMENT],
    });

    const reloaded = await reload();
    expect(reloaded.hasEmailDraft("Lead", "L-1")).toBe(true);
    expect(reloaded.readEmailDraft("Lead", "L-1")).toMatchObject({
      to: ["ada@example.com"],
      content: "<p>Half written</p>",
      attachments: [ATTACHMENT],
    });
  });

  it("wait for the typing to pause, then write the record's key once", async () => {
    vi.useFakeTimers();
    const store = await reload();
    const real = localStorage;
    const setItem = vi.fn((key: string, value: string) =>
      real.setItem(key, value)
    );
    stubStorage({ setItem });
    store.saveEmailDraft("Lead", "L-1", { content: "<p>H</p>" });
    store.saveEmailDraft("Lead", "L-1", { content: "<p>Hi</p>" });
    expect(setItem).not.toHaveBeenCalled();
    vi.advanceTimersByTime(500);
    expect(setItem).toHaveBeenCalledOnce();
    expect(setItem.mock.calls[0][0]).toBe(keyOf("ada@example.com", "L-1"));
  });

  it("are dropped from the browser at once when the draft is cleared, as a send or Discard does", async () => {
    const store = await reload();
    store.saveEmailDraft("Lead", "L-1", { content: "<p>Hi</p>" });
    dispatchEvent(new Event("pagehide"));
    store.saveEmailDraft("Lead", "L-1", { content: "<p>Hi there</p>" });
    store.clearEmailDraft("Lead", "L-1");
    expect(stored("ada@example.com", "L-1")).toBeNull();
    expect((await reload()).hasEmailDraft("Lead", "L-1")).toBe(false);
  });

  it("drop the older copy when a write fails, so a reload brings back no stale draft", async () => {
    const store = await reload();
    store.saveEmailDraft("Lead", "L-1", { content: "<p>Hi</p>" });
    dispatchEvent(new Event("pagehide"));
    stubStorage({
      setItem: () => {
        throw new DOMException("full", "QuotaExceededError");
      },
    });
    store.saveEmailDraft("Lead", "L-1", { content: "<p>Hi there</p>" });
    dispatchEvent(new Event("pagehide"));
    expect(stored("ada@example.com", "L-1")).toBeNull();
    expect(store.readEmailDraft("Lead", "L-1").content).toBe("<p>Hi there</p>");
  });

  it("belong to the signed-in user, and none are kept without one", async () => {
    const store = await reload();
    store.saveEmailDraft("Lead", "L-1", { content: "<p>Ada's</p>" });
    dispatchEvent(new Event("pagehide"));

    signIn("bob@example.com");
    expect(store.hasEmailDraft("Lead", "L-1")).toBe(false);
    store.saveEmailDraft("Lead", "L-1", { content: "<p>Bob's</p>" });
    dispatchEvent(new Event("pagehide"));
    expect(stored("bob@example.com", "L-1")).toContain("Bob's");

    signIn("ada@example.com");
    expect(store.readEmailDraft("Lead", "L-1").content).toBe("<p>Ada's</p>");

    signIn(null);
    store.saveEmailDraft("Lead", "L-2", { content: "<p>Guest</p>" });
    dispatchEvent(new Event("pagehide"));
    expect(store.readEmailDraft("Lead", "L-2").content).toBe("<p>Guest</p>");
    expect(localStorage.length).toBe(2);
  });

  it("follow another tab's saves and removals, and write only the records this tab changed", async () => {
    const store = await reload();
    store.saveEmailDraft("Lead", "L-1", { content: "<p>Mine</p>" });
    dispatchEvent(new Event("pagehide"));
    const before = store.emailDraftRevision("Lead", "L-1");

    const theirs = JSON.stringify({
      savedAt: Date.now(),
      draft: { content: "<p>Theirs</p>" },
    });
    otherTab(keyOf("ada@example.com", "L-2"), theirs);
    otherTab(keyOf("ada@example.com", "L-1"), null);
    otherTab(keyOf("bob@example.com", "L-3"), theirs);
    expect(store.readEmailDraft("Lead", "L-2").content).toBe("<p>Theirs</p>");
    expect(store.hasEmailDraft("Lead", "L-1")).toBe(false);
    expect(store.emailDraftRevision("Lead", "L-1")).toBe(before + 1);
    expect(store.hasEmailDraft("Lead", "L-3")).toBe(false);

    store.saveEmailDraft("Lead", "L-4", { content: "<p>New</p>" });
    dispatchEvent(new Event("pagehide"));
    expect(stored("ada@example.com", "L-2")).toBe(theirs);
    expect(stored("ada@example.com", "L-1")).toBeNull();
  });

  it("keep the newest 50 from the last 30 days", async () => {
    const draft = { content: "<p>Hi</p>" };
    for (let i = 0; i < 52; i++)
      localStorage.setItem(
        keyOf("ada@example.com", `L-${i}`),
        JSON.stringify({ savedAt: Date.now() - i * 1000, draft })
      );
    localStorage.setItem(
      keyOf("ada@example.com", "OLD"),
      JSON.stringify({ savedAt: Date.now() - 31 * DAY, draft })
    );
    const store = await reload();
    expect(store.hasEmailDraft("Lead", "L-49")).toBe(true);
    expect(store.hasEmailDraft("Lead", "L-50")).toBe(false);
    expect(store.hasEmailDraft("Lead", "OLD")).toBe(false);
    expect(localStorage.length).toBe(50);
  });

  it("skip what the browser holds that is not a draft", async () => {
    localStorage.setItem(keyOf("ada@example.com", "L-1"), "not json");
    localStorage.setItem(
      keyOf("ada@example.com", "L-2"),
      JSON.stringify({ savedAt: Date.now(), draft: null })
    );
    localStorage.setItem("framework-ui-email-draft:[1]", "{}");
    localStorage.setItem(
      keyOf("ada@example.com", "L-3"),
      JSON.stringify({ savedAt: Date.now(), draft: { content: "<p>Hi</p>" } })
    );
    const store = await reload();
    expect(store.hasEmailDraft("Lead", "L-1")).toBe(false);
    expect(store.hasEmailDraft("Lead", "L-2")).toBe(false);
    expect(store.readEmailDraft("Lead", "L-3").content).toBe("<p>Hi</p>");
  });

  it("stay in the tab when the storage is blocked", async () => {
    const blocked = () => {
      throw new DOMException("blocked", "SecurityError");
    };
    stubStorage({
      key: blocked,
      getItem: blocked,
      setItem: blocked,
      removeItem: blocked,
    });
    const store = await reload();
    const memory = await import("../emailDraftMemory");
    store.saveEmailDraft("Lead", "L-1", { content: "<p>Hi</p>" });
    expect(() => memory.flushEmailDrafts()).not.toThrow();
    expect(store.readEmailDraft("Lead", "L-1").content).toBe("<p>Hi</p>");
    expect(() => store.clearEmailDraft("Lead", "L-1")).not.toThrow();
  });
});
