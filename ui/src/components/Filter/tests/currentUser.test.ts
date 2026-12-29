// With `currentUserOption`, a filter on a User link offers `@me`, the current user, ahead of the
// searched users; without it, nothing extra.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick } from "vue";
import type { App } from "vue";

const api = vi.hoisted(() => ({ meta: null as any, readLinkTitle: vi.fn(), searchLinks: vi.fn() }));
vi.mock("../../../composables/useDoctypeMeta", async () => {
  const { ref } = await import("vue");
  api.meta = ref({
    name: "ToDo",
    fields: [{ fieldname: "allocated_to", fieldtype: "Link", label: "Owner", options: "User" }],
  });
  return { useDoctypeMeta: () => ({ meta: api.meta }) };
});
vi.mock("../../Link/readLinkTitle", () => ({ readLinkTitle: api.readLinkTitle }));
vi.mock("../../Link/searchLinks", () => ({ searchLinks: api.searchLinks }));

import Filter from "../Filter.vue";
import MultiLinkInput from "../MultiLinkInput.vue";
import { currentUserOptions, valueControl } from "../valueControl";
import type { FilterField, FilterOperator } from "../types";

const OWNER: FilterField = {
  label: "Owner",
  value: "owner",
  fieldname: "owner",
  fieldtype: "Link",
  options: "User",
};
const CUSTOMER: FilterField = {
  label: "Customer",
  value: "customer",
  fieldname: "customer",
  fieldtype: "Link",
  options: "Customer",
};
const ME = [{ label: "@me", value: "@me" }];
const OPERATORS = ["equals", "not equals", "in", "not in"] as const;

const control = (field: FilterField, operator: FilterOperator, currentUserOption?: boolean) =>
  valueControl({ fieldname: field.fieldname, operator, value: "", field }, { currentUserOption });

const shownOptions = () =>
  [...document.querySelectorAll("[role=option]")].map((o) => o.textContent?.trim());

describe("currentUserOptions", () => {
  it("offers @me on a User link only", () => {
    expect(currentUserOptions(OWNER)).toEqual(ME);
    expect(currentUserOptions(CUSTOMER)).toEqual([]);
  });

  it("reaches the Link picker and the multi-pick of a User link when asked", () => {
    for (const operator of OPERATORS) {
      expect(control(OWNER, operator, true).props.extraOptions).toEqual(ME);
      expect(control(CUSTOMER, operator, true).props.extraOptions).toEqual([]);
    }
  });

  it("offers nothing extra unless asked", () => {
    for (const operator of OPERATORS) {
      expect(control(OWNER, operator).props.extraOptions).toEqual([]);
    }
  });
});

describe("Filter on a User link", () => {
  let app: App | undefined;

  beforeEach(() => {
    api.readLinkTitle.mockReset().mockResolvedValue(null);
    api.searchLinks.mockReset().mockResolvedValue([{ value: "ann@example.com", label: "Ann" }]);
  });

  afterEach(() => {
    app?.unmount();
    document.body.innerHTML = "";
  });

  async function openValuePicker(props: Record<string, unknown>) {
    const host = document.createElement("div");
    document.body.appendChild(host);
    const field = { ...OWNER, fieldname: "allocated_to", value: "allocated_to" };
    app = createApp({
      render: () =>
        h(Filter, {
          doctype: "ToDo",
          modelValue: [{ fieldname: "allocated_to", operator: "equals", value: "", field }],
          ...props,
        }),
    });
    app.mount(host);
    await nextTick();
    host.querySelector<HTMLElement>("button")!.click();
    await vi.waitFor(() => expect(document.querySelector("input[placeholder]")).not.toBeNull());
    const input = document.querySelector<HTMLInputElement>('input[placeholder="Select a Value"]')!;
    input.focus();
    input.click();
  }

  it("lists @me first with currentUserOption", async () => {
    await openValuePicker({ currentUserOption: true });
    await vi.waitFor(() => expect(shownOptions()).toEqual(["@me", "Ann"]));
  });

  it("lists only the users without it", async () => {
    await openValuePicker({});
    await vi.waitFor(() => expect(shownOptions()).toEqual(["Ann"]));
  });
});

describe("MultiLinkInput on a User link", () => {
  let app: App | undefined;

  beforeEach(() => {
    vi.stubGlobal(
      "fetch",
      vi.fn(
        async () =>
          new Response(JSON.stringify({ message: [{ value: "ann@example.com", label: "Ann" }] }), {
            status: 200,
            headers: { "Content-Type": "application/json" },
          })
      )
    );
  });

  afterEach(() => {
    app?.unmount();
    document.body.innerHTML = "";
    vi.unstubAllGlobals();
  });

  async function mount(modelValue: string[]) {
    const host = document.createElement("div");
    document.body.appendChild(host);
    app = createApp({
      render: () => h(MultiLinkInput, { field: OWNER, modelValue, extraOptions: ME }),
    });
    app.mount(host);
    await nextTick();
    return host;
  }

  it("lists @me first", async () => {
    const host = await mount([]);
    host.querySelector<HTMLElement>("button")!.click();
    await vi.waitFor(() => expect(shownOptions()).toEqual(["@me", "Ann"]));
  });

  it("shows a chosen @me as @me", async () => {
    const host = await mount(["@me"]);
    expect(host.textContent).toContain("@me");
  });
});
