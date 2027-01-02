// A Link value whose caller passes no title reads its own, once per page, so the title shows
// before the picker opens. A caller's title, or an ID-labelled Link, reads nothing.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref } from "vue";
import type { App } from "vue";

const api = vi.hoisted(() => ({ readLinkTitle: vi.fn(), searchLinks: vi.fn() }));
vi.mock("../readLinkTitle", () => ({ readLinkTitle: api.readLinkTitle }));
vi.mock("../searchLinks", () => ({ searchLinks: api.searchLinks }));

import Link from "../Link.vue";
import { getLinkTitle, resetLinkTitles, setLinkTitles, useLinkTitle } from "../useLinkTitle";
import { useLinkSearches } from "../../../composables/useLinkSearch";

const apps: App[] = [];

beforeEach(() => {
  resetLinkTitles();
  api.readLinkTitle.mockReset().mockImplementation(async (doctype: string, name: string) =>
    doctype === "HD Customer" ? `Title of ${name}` : name
  );
  api.searchLinks.mockReset().mockResolvedValue([]);
});

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount();
  document.body.innerHTML = "";
});

const settle = async () => {
  for (let tick = 0; tick < 3; tick++) await nextTick();
  await new Promise((resolve) => setTimeout(resolve));
};

async function mountLink(props: Record<string, unknown>) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const app = createApp({ render: () => h(Link, props) });
  app.mount(host);
  apps.push(app);
  await settle();
  return host.querySelector<HTMLInputElement>("input")!;
}

describe("a Link's own title", () => {
  it("shows the value's title before the picker opens, without a search", async () => {
    const input = await mountLink({ doctype: "HD Customer", modelValue: "CUST-1" });
    expect(input.value).toBe("Title of CUST-1");
    expect(api.readLinkTitle).toHaveBeenCalledWith("HD Customer", "CUST-1");
    expect(api.searchLinks).not.toHaveBeenCalled();
  });

  it("reads nothing when the caller passes a title or labels by ID", async () => {
    await mountLink({ doctype: "HD Customer", modelValue: "CUST-1", title: "Acme" });
    await mountLink({ doctype: "HD Customer", modelValue: "CUST-1", idLabels: true });
    expect(api.readLinkTitle).not.toHaveBeenCalled();
  });

  it("shows the name when the doctype has no title in links", async () => {
    const input = await mountLink({ doctype: "HD Team", modelValue: "Billing" });
    expect(input.value).toBe("Billing");
  });

  it("reads each value once for the page, however many fields show it", async () => {
    const value = ref("CUST-1");
    const first = useLinkTitle("HD Customer", value, true);
    const second = useLinkTitle("HD Customer", value, true);
    await settle();
    expect(first.value).toBe("Title of CUST-1");
    expect(second.value).toBe("Title of CUST-1");
    value.value = "CUST-2";
    await settle();
    value.value = "CUST-1";
    await settle();
    expect(api.readLinkTitle.mock.calls).toEqual([
      ["HD Customer", "CUST-1"],
      ["HD Customer", "CUST-2"],
    ]);
  });

  it("stays on the name when the read fails, and does not ask again", async () => {
    api.readLinkTitle.mockRejectedValue(new Error("No permission"));
    const failed = useLinkTitle("HD Customer", "CUST-9", true);
    await settle();
    useLinkTitle("HD Customer", "CUST-9", true);
    await settle();
    expect(failed.value).toBeUndefined();
    expect(api.readLinkTitle).toHaveBeenCalledTimes(1);
  });
});

describe("titles the page already holds", () => {
  it("shows a set title in a Link without a request", async () => {
    setLinkTitles("User", { "ab12cd34": "Jane Doe" });
    const input = await mountLink({ doctype: "User", modelValue: "ab12cd34" });
    expect(input.value).toBe("Jane Doe");
    expect(api.readLinkTitle).not.toHaveBeenCalled();
  });

  it("treats an empty title or the name itself as none, and asks for neither", async () => {
    setLinkTitles("User", { "jane@example.com": "jane@example.com", "ab12cd34": "" });
    expect(getLinkTitle("User", "jane@example.com")).toBeUndefined();
    expect(getLinkTitle("User", "ab12cd34")).toBeUndefined();
    await settle();
    expect(api.readLinkTitle).not.toHaveBeenCalled();
  });

  it("updates a Link that already shows the value", async () => {
    api.readLinkTitle.mockReturnValue(new Promise(() => {}));
    const title = useLinkTitle("User", "ab12cd34", true);
    await settle();
    expect(title.value).toBeUndefined();
    setLinkTitles("User", { "ab12cd34": "Jane Doe" });
    expect(title.value).toBe("Jane Doe");
  });

  it("wins over a read that was still on its way", async () => {
    let answer!: (title: string) => void;
    api.readLinkTitle.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    const title = useLinkTitle("User", "ab12cd34", true);
    setLinkTitles("User", { "ab12cd34": "Jane Doe" });
    answer("Old Name");
    await settle();
    expect(title.value).toBe("Jane Doe");
  });

  it("is dropped by a reset, so the next test reads again", async () => {
    setLinkTitles("User", { "ab12cd34": "Jane Doe" });
    resetLinkTitles();
    expect(getLinkTitle("User", "ab12cd34")).toBeUndefined();
    expect(api.readLinkTitle).toHaveBeenCalledWith("User", "ab12cd34");
  });
});

describe("getLinkTitle", () => {
  it("reads a missing title once and answers it when it arrives", async () => {
    expect(getLinkTitle("HD Customer", "CUST-1")).toBeUndefined();
    expect(getLinkTitle("HD Customer", "CUST-1")).toBeUndefined();
    await settle();
    expect(getLinkTitle("HD Customer", "CUST-1")).toBe("Title of CUST-1");
    expect(api.readLinkTitle).toHaveBeenCalledTimes(1);
  });

  it("shares its reads with useLinkTitle", async () => {
    useLinkTitle("HD Customer", "CUST-1", true);
    await settle();
    expect(getLinkTitle("HD Customer", "CUST-1")).toBe("Title of CUST-1");
    expect(api.readLinkTitle).toHaveBeenCalledTimes(1);
  });
});

describe("titles a Link's own search answers", () => {
  it("shows a picked row's title without a title request", async () => {
    api.searchLinks.mockResolvedValue([{ value: "CUST-1", label: "Acme" }]);
    const input = await mountLink({ doctype: "HD Customer", modelValue: null });
    input.focus();
    input.click();
    await settle();
    const other = useLinkTitle("HD Customer", "CUST-1", true);
    expect(other.value).toBe("Acme");
    expect(api.readLinkTitle).not.toHaveBeenCalled();
  });

  it("takes nothing from a custom link query, whose labels can be anything", async () => {
    api.searchLinks.mockResolvedValue([{ value: "CUST-1", label: "Something else" }]);
    const input = await mountLink({
      doctype: "HD Customer",
      modelValue: null,
      query: "helpdesk.api.customers",
    });
    input.focus();
    input.click();
    await settle();
    expect(getLinkTitle("HD Customer", "CUST-1")).toBeUndefined();
    await settle();
    expect(getLinkTitle("HD Customer", "CUST-1")).toBe("Title of CUST-1");
  });

  it("takes nothing from a custom query's answer that lands after the query is cleared", async () => {
    let answer!: (rows: unknown[]) => void;
    api.searchLinks.mockReturnValue(new Promise((resolve) => (answer = resolve)));
    const query = ref<string | undefined>("helpdesk.api.customers");
    const search = useLinkSearches("HD Customer", [{}], query);
    const pending = search.search("");
    query.value = undefined;
    answer([{ value: "CUST-1", label: "Something else" }]);
    await pending;
    expect(getLinkTitle("HD Customer", "CUST-1")).toBeUndefined();
  });
});
