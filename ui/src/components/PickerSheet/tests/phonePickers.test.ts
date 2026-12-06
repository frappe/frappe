// Below 640px every kit picker opens a bottom sheet; above it, its popover. One media-query
// listener serves the page however many pickers are mounted.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, reactive, ref } from "vue";
import type { App, Component } from "vue";

const api = vi.hoisted(() => ({ searchLinks: vi.fn() }));
vi.mock("../../Link/searchLinks", () => api);

import AutocompleteField from "../../Fields/AutocompleteField.vue";
import DynamicLinkField from "../../Fields/DynamicLinkField.vue";
import LinkField from "../../Fields/LinkField.vue";
import SelectField from "../../Fields/SelectField.vue";
import TableMultiSelectField from "../../Fields/TableMultiSelectField.vue";
import {
  CommitKey,
  DocKey,
  LinkTitlesKey,
  UpdateKey,
} from "../../Fields/types";
import SidePanelFieldRow from "../../SidePanel/SidePanelFieldRow.vue";
import type { FieldMeta } from "../../Fields/types";

const media = { phone: true, asked: 0, listening: 0 };

function matchMedia(query: string) {
  media.asked++;
  return {
    matches: media.phone,
    media: query,
    addEventListener: () => media.listening++,
    removeEventListener: () => media.listening--,
  };
}

const USERS = [
  { value: "ann@x.com", label: "Ann", description: "Sales" },
  { value: "bob@x.com", label: "Bob", description: "Support" },
];

const apps: App[] = [];

beforeEach(() => {
  Object.assign(media, { phone: true, asked: 0, listening: 0 });
  vi.stubGlobal("matchMedia", matchMedia);
  api.searchLinks.mockReset();
  api.searchLinks.mockImplementation(
    async (_doctype: string, query: { filters?: Record<string, unknown> }) =>
      query.filters?.team === "Sales" ? USERS.slice(0, 1) : USERS
  );
});

afterEach(() => {
  vi.useRealTimers();
  for (const app of apps.splice(0)) app.unmount();
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

async function settle() {
  for (let i = 0; i < 5; i++) await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 0));
}

async function mount(render: () => ReturnType<typeof h>) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const app = createApp({ render });
  app.provide(DocKey, ref({ reference_doctype: "User" }));
  app.provide(LinkTitlesKey, ref({ "User::ann@x.com": "Ann" }));
  app.mount(host);
  apps.push(app);
  await settle();
  return host;
}

/** A field with its value held, as a form holds it; `changes` logs each commit. */
async function mountField(
  component: Component,
  field: FieldMeta,
  value: unknown,
  extra = {}
) {
  const state = reactive({ value, changes: [] as unknown[] });
  const host = await mount(() =>
    h(component, {
      field,
      modelValue: state.value,
      "onUpdate:modelValue": (next: unknown) => (state.value = next),
      onChange: (next: unknown) => state.changes.push(next),
      ...extra,
    })
  );
  return { host, state };
}

const sheet = () =>
  document.body.querySelector<HTMLElement>("[data-picker-sheet]");
const rows = () => [
  ...(sheet()?.querySelectorAll<HTMLElement>("button[aria-pressed]") ?? []),
];
const rowNamed = (text: string) =>
  rows().find((row) => row.textContent?.includes(text))!;

async function tapTrigger(host: HTMLElement) {
  host.querySelector<HTMLElement>("[data-slot=trigger] button")!.click();
  await settle();
}

const field = (
  fieldtype: string,
  extra: Partial<FieldMeta> = {}
): FieldMeta => ({
  fieldname: "f",
  fieldtype,
  label: "Label F",
  ...extra,
});

const tableMultiSelect = field("Table MultiSelect", {
  childFields: [{ fieldname: "user", fieldtype: "Link", options: "User" }],
});

const PICKERS: [string, Component, FieldMeta][] = [
  ["Link", LinkField, field("Link", { options: "User" })],
  [
    "Dynamic Link",
    DynamicLinkField,
    field("Dynamic Link", { options: "reference_doctype" }),
  ],
  ["Select", SelectField, field("Select", { options: "\nOpen\nClosed" })],
  [
    "Autocomplete",
    AutocompleteField,
    field("Autocomplete", { options: "Alpha\nBeta" }),
  ],
  ["Table MultiSelect", TableMultiSelectField, tableMultiSelect],
];

describe.each(PICKERS)("%s", (_name, component, meta) => {
  const value = meta.fieldtype === "Table MultiSelect" ? [] : null;

  it("opens a bottom sheet below 640px, not a popover", async () => {
    const { host } = await mountField(component, meta, value);
    await tapTrigger(host);
    expect(sheet()).not.toBeNull();
    expect(sheet()!.closest("[role=dialog]")?.textContent).toContain("Label F");
    expect(document.body.querySelector("[role=listbox]")).toBeNull();
  });

  it("opens its popover from 640px up, not a sheet", async () => {
    media.phone = false;
    const { host } = await mountField(component, meta, value, {
      openPicker: true,
    });
    if (meta.fieldtype === "Table MultiSelect")
      host.querySelector("button")!.click();
    await settle();
    expect(
      host.querySelector('[aria-expanded="true"], [data-state="open"]')
    ).not.toBeNull();
    expect(
      host.querySelector("[data-slot=trigger] button[aria-haspopup=dialog]")
    ).toBeNull();
    expect(sheet()).toBeNull();
  });
});

describe("usePhone", () => {
  it("keeps one media-query listener for several pickers, and drops it with the last", async () => {
    await mount(() =>
      h(
        "div",
        PICKERS.map(([, component, meta]) =>
          h(component, { field: meta, modelValue: null })
        )
      )
    );
    expect(media.asked).toBe(1);
    expect(media.listening).toBe(1);
    apps.splice(0).forEach((app) => app.unmount());
    expect(media.listening).toBe(0);
  });
});

describe("Link on a phone", () => {
  it("shows the value's title, lists titles with descriptions, and a pick commits", async () => {
    const { host, state } = await mountField(
      LinkField,
      PICKERS[0][2],
      "ann@x.com"
    );
    expect(host.textContent).toContain("Ann");
    await tapTrigger(host);
    expect(rowNamed("Bob").textContent).toContain("Support");
    expect(rowNamed("Ann").getAttribute("aria-pressed")).toBe("true");
    expect(rowNamed("Bob").getAttribute("aria-pressed")).toBe("false");

    rowNamed("Bob").click();
    await settle();
    expect(state.changes).toEqual(["bob@x.com"]);
    expect(sheet()).toBeNull();
  });

  it("lists its groups as sections, each record in the first that finds it", async () => {
    const groups = [
      { label: "Sales", filters: { team: "Sales" } },
      { label: "Everyone" },
    ];
    const { host } = await mountField(
      LinkField,
      field("Link", { options: "User", groups }),
      null
    );
    await tapTrigger(host);
    const headings = [...sheet()!.querySelectorAll("h3")].map(
      (heading) => heading.textContent
    );
    expect(headings).toEqual(["Sales", "Everyone"]);
    expect(rows().map((row) => row.textContent?.trim().slice(0, 3))).toEqual([
      "Ann",
      "Bob",
    ]);
  });

  it("searches the typed text", async () => {
    const { host } = await mountField(LinkField, PICKERS[0][2], null);
    await tapTrigger(host);
    vi.useFakeTimers();
    const input = sheet()!.querySelector("input")!;
    input.value = "bo";
    input.dispatchEvent(new Event("input"));
    await nextTick();
    vi.advanceTimersByTime(300);
    expect(api.searchLinks).toHaveBeenLastCalledWith(
      "User",
      expect.objectContaining({ txt: "bo" })
    );
  });

  it("drops the value's own row under a typed search", async () => {
    api.searchLinks.mockResolvedValue([]);
    const { host } = await mountField(LinkField, PICKERS[0][2], "zed@x.com");
    await tapTrigger(host);
    expect(rows()).toHaveLength(0);
    const input = sheet()!.querySelector("input")!;
    input.value = "zzz";
    input.dispatchEvent(new Event("input"));
    await settle();
    expect(sheet()!.textContent).toContain('No results for "zzz"');
  });

  it("clears its value from the sheet", async () => {
    const { host, state } = await mountField(
      LinkField,
      PICKERS[0][2],
      "ann@x.com"
    );
    await tapTrigger(host);
    sheet()!.querySelector<HTMLElement>("[data-slot=clear]")!.click();
    await settle();
    expect(state.changes).toEqual([null]);
  });

  it("draws the host's item prefix on each row", async () => {
    const host = await mount(() =>
      h(
        LinkField,
        { field: PICKERS[0][2], modelValue: null },
        {
          "item-prefix": ({ item }: { item: { value: string } }) =>
            h("i", { "data-avatar": item.value }),
        }
      )
    );
    await tapTrigger(host);
    expect(
      rowNamed("Bob")
        .querySelector("[data-avatar]")
        ?.getAttribute("data-avatar")
    ).toBe("bob@x.com");
  });
});

describe("Select on a phone", () => {
  const status = field("Select", { options: "\nOpen\nClosed" });

  it("offers Clear for an empty choice, and no empty row", async () => {
    const { host, state } = await mountField(SelectField, status, "Open");
    await tapTrigger(host);
    expect(rows().map((row) => row.textContent?.trim())).toEqual([
      "Open",
      "Closed",
    ]);
    sheet()!.querySelector<HTMLElement>("[data-slot=clear]")!.click();
    await settle();
    expect(state.changes).toEqual([""]);
  });

  it("offers no Clear on a required field", async () => {
    const { host } = await mountField(
      SelectField,
      { ...status, reqd: 1 },
      "Open"
    );
    await tapTrigger(host);
    expect(sheet()!.querySelector("[data-slot=clear]")).toBeNull();
  });

  it("searches its choices past 12 of them", async () => {
    const few = await mountField(SelectField, status, null);
    await tapTrigger(few.host);
    expect(sheet()!.querySelector("input")).toBeNull();
    apps.splice(0).forEach((app) => app.unmount());
    document.body.innerHTML = "";

    const options = Array.from(
      { length: 13 },
      (_, index) => `Choice ${index + 1}`
    ).join("\n");
    const many = await mountField(
      SelectField,
      field("Select", { options }),
      null
    );
    await tapTrigger(many.host);
    const input = sheet()!.querySelector("input")!;
    input.value = "13";
    input.dispatchEvent(new Event("input"));
    await settle();
    expect(rows().map((row) => row.textContent?.trim())).toEqual(["Choice 13"]);
  });

  it("opens the sheet from a panel row a pointer opened, with no label in the row", async () => {
    const { host } = await mountField(SelectField, status, "Open", {
      panel: true,
      openPicker: true,
    });
    expect(sheet()).not.toBeNull();
    expect(host.querySelector("label")).toBeNull();
  });
});

describe("Table MultiSelect on a phone", () => {
  it("adds and removes values with each tap, and takes them all on Done", async () => {
    const { host, state } = await mountField(
      TableMultiSelectField,
      tableMultiSelect,
      []
    );
    const users = () =>
      (state.value as { user: string }[]).map((row) => row.user);
    await tapTrigger(host);
    for (const name of ["Ann", "Bob", "Ann"]) {
      rowNamed(name).click();
      await settle();
    }
    expect(rowNamed("Bob").getAttribute("aria-pressed")).toBe("true");
    expect(rowNamed("Ann").getAttribute("aria-pressed")).toBe("false");
    expect(users()).toEqual([]);

    [...sheet()!.querySelectorAll("button")]
      .find((button) => button.textContent?.includes("Done"))!
      .click();
    await settle();
    expect(sheet()).toBeNull();
    expect(users()).toEqual(["bob@x.com"]);
    expect(host.textContent).toContain("Bob");
  });

  it("removes a chip without opening the sheet", async () => {
    const { host, state } = await mountField(
      TableMultiSelectField,
      tableMultiSelect,
      [{ user: "ann@x.com" }]
    );
    host.querySelector<HTMLElement>("[role=button]")!.click();
    await settle();
    expect(state.value).toEqual([]);
    expect(sheet()).toBeNull();
  });

  it("labels its chips from the first search, before the sheet opens", async () => {
    const { host } = await mountField(TableMultiSelectField, tableMultiSelect, [
      { user: "bob@x.com" },
    ]);
    expect(host.textContent).toContain("Bob");
  });
});

describe("Autocomplete on a phone", () => {
  it("picks a choice and clears to nothing", async () => {
    const meta = field("Autocomplete", { options: "Alpha\nBeta" });
    const { host, state } = await mountField(AutocompleteField, meta, null);
    await tapTrigger(host);
    rowNamed("Beta").click();
    await settle();
    await tapTrigger(host);
    sheet()!.querySelector<HTMLElement>("[data-slot=clear]")!.click();
    await settle();
    expect(state.changes).toEqual(["Beta", null]);
  });
});

describe("a side panel row on a phone", () => {
  const status: FieldMeta = {
    fieldname: "status",
    fieldtype: "Select",
    label: "Status",
    options: "\nOpen\nClosed",
  };
  const users: FieldMeta = {
    ...tableMultiSelect,
    fieldname: "users",
    label: "Users",
  };

  async function mountRow(meta: FieldMeta, doc: Record<string, unknown>) {
    const record = ref(doc);
    const commit = vi.fn();
    const host = document.createElement("div");
    document.body.appendChild(host);
    const app = createApp({
      render: () => h(SidePanelFieldRow, { field: meta }),
    });
    app.provide(DocKey, record);
    app.provide(
      UpdateKey,
      (fieldname: string, value: unknown) => (record.value[fieldname] = value)
    );
    app.provide(CommitKey, {
      pending: () => {},
      commit,
      discard: () => {},
      rowChanged: () => {},
    });
    app.mount(host);
    apps.push(app);
    await settle();
    host
      .querySelector<HTMLElement>(`[data-fieldname="${meta.fieldname}"]`)!
      .click();
    await settle();
    return { host, commit };
  }

  const editing = (host: HTMLElement) =>
    !!host.querySelector("[aria-haspopup=dialog]");

  it("opens a sheet titled by the row's label; a pick commits and closes the row", async () => {
    const { host, commit } = await mountRow(status, { status: "Open" });
    expect(sheet()!.closest("[role=dialog]")!.textContent).toContain("Status");
    expect(
      host.querySelector("[aria-haspopup=dialog]")!.getAttribute("aria-label")
    ).toBe("Status");
    rowNamed("Closed").click();
    await settle();
    expect(commit).toHaveBeenCalledWith("status", "Closed");
    expect(editing(host)).toBe(false);
  });

  it("closes the row when the sheet closes with nothing picked", async () => {
    const { host, commit } = await mountRow(status, { status: "Open" });
    expect(editing(host)).toBe(true);
    rowNamed("Open").click();
    await settle();
    expect(commit).not.toHaveBeenCalled();
    expect(editing(host)).toBe(false);
  });

  it("keeps a Table MultiSelect row open while values are picked, and commits them on Done", async () => {
    const { host, commit } = await mountRow(users, { users: [] });
    rowNamed("Ann").click();
    await settle();
    rowNamed("Bob").click();
    await settle();
    expect(commit).not.toHaveBeenCalled();
    expect(sheet()).not.toBeNull();
    [...sheet()!.querySelectorAll("button")]
      .find((button) => button.textContent?.includes("Done"))!
      .click();
    await settle();
    expect(commit).toHaveBeenCalledOnce();
    expect(
      commit.mock.calls[0][1].map((row: { user: string }) => row.user)
    ).toEqual(["ann@x.com", "bob@x.com"]);
    expect(editing(host)).toBe(false);
  });
});
