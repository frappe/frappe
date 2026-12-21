// A Link with `groups` lists its records under section headers, one search per section.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, reactive } from "vue";
import type { App } from "vue";

const api = vi.hoisted(() => ({ searchLinks: vi.fn() }));

vi.mock("../searchLinks", () => ({ searchLinks: api.searchLinks }));

import Link from "../Link.vue";

type Row = { value: string; label?: string };

// Two contacts at Acme and one at Globex; a search answers by its text and `company_name` filter.
const CONTACTS: Array<Row & { company: string }> = [
  { value: "C-1", label: "Ann", company: "Acme" },
  { value: "C-2", label: "Bob", company: "Acme" },
  { value: "C-3", label: "Cid", company: "Globex" },
];

// As the server does: the matches in order, at most `limit` of them (10 without one).
function answer(
  _doctype: string,
  query: { txt: string; filters?: Record<string, unknown>; limit?: number },
  contacts = CONTACTS
) {
  const company = query.filters?.company_name;
  const rows = contacts.filter(
    (row) => (!company || row.company === company) && row.label!.toLowerCase().includes(query.txt)
  );
  return Promise.resolve(
    rows.slice(0, query.limit ?? 10).map(({ value, label }) => ({ value, label }))
  );
}

const ACME = { label: "Contacts at Acme", filters: { company_name: "Acme" } };
const GLOBEX = { label: "Contacts at Globex", filters: { company_name: "Globex" } };
const OTHERS = { label: "Other contacts" };

const apps: App[] = [];

beforeEach(() => {
  api.searchLinks.mockReset();
  api.searchLinks.mockImplementation(answer);
});

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount();
  document.body.innerHTML = "";
});

const pastDebounce = () => new Promise((resolve) => setTimeout(resolve, 350));

async function mountLink(props: Record<string, unknown> = {}) {
  const state = reactive({
    doctype: "Contact",
    filters: {} as unknown,
    modelValue: null as string | null,
    open: false,
    ...props,
  });
  const host = document.createElement("div");
  document.body.appendChild(host);
  const app = createApp({
    render: () =>
      h(Link, {
        ...state,
        "onUpdate:modelValue": (value: string | null) => (state.modelValue = value),
        "onUpdate:open": (value: boolean) => (state.open = value),
      }),
  });
  app.mount(host);
  apps.push(app);
  await nextTick();
  return { state, input: host.querySelector<HTMLInputElement>("input")! };
}

async function openList(state: { open: boolean }) {
  state.open = true;
  await nextTick();
  await vi.waitFor(() => expect(document.querySelector("[role=option]")).not.toBeNull());
}

/** Each section header with the option labels beneath it; `""` heads rows outside any section. */
function shownList(): Array<[string, string[]]> {
  return [...document.querySelectorAll<HTMLElement>("[data-slot=group]")].map((group) => [
    group.querySelector("[data-slot=group-label]")?.textContent?.trim() ?? "",
    [...group.querySelectorAll<HTMLElement>("[role=option]")].map(
      (option) => option.textContent?.trim() ?? ""
    ),
  ]);
}

describe("Link groups", () => {
  it("lists the sections in order, each record in the first that matches it", async () => {
    const { state } = await mountLink({ groups: [ACME, OTHERS] });
    await openList(state);
    expect(shownList()).toEqual([
      ["Contacts at Acme", ["Ann", "Bob"]],
      ["Other contacts", ["Cid"]],
    ]);
  });

  it("runs one search per section with the field's filters merged in", async () => {
    const { state } = await mountLink({
      filters: { status: "Open" },
      groups: [ACME, GLOBEX, OTHERS],
    });
    await openList(state);
    expect(api.searchLinks.mock.calls.map(([, query]) => query.filters)).toEqual([
      { status: "Open", company_name: "Acme" },
      { status: "Open", company_name: "Globex" },
      { status: "Open" },
    ]);
    expect(api.searchLinks.mock.calls.map(([, query]) => query.limit)).toEqual([10, 20, 30]);
  });

  it("still fills the everything-else section when the first section has 10 or more rows", async () => {
    const many = Array.from({ length: 12 }, (_, index) => ({
      value: `A-${index + 1}`,
      label: `Acme ${index + 1}`,
      company: index < 11 ? "Acme" : "Globex",
    }));
    api.searchLinks.mockImplementation((doctype, query) => answer(doctype, query, many));
    const { state } = await mountLink({ groups: [ACME, OTHERS] });
    await openList(state);
    const [first, rest] = shownList();
    expect(first[1]).toHaveLength(10);
    expect(rest).toEqual(["Other contacts", ["Acme 11", "Acme 12"]]);
  });

  it("shows no record outside the sections without an everything-else section", async () => {
    const { state } = await mountLink({ groups: [GLOBEX] });
    await openList(state);
    expect(shownList()).toEqual([["Contacts at Globex", ["Cid"]]]);
  });

  it("hides a section that finds nothing", async () => {
    const empty = { label: "Contacts at Initech", filters: { company_name: "Initech" } };
    const { state } = await mountLink({ groups: [empty, ACME] });
    await openList(state);
    expect(shownList().map(([label]) => label)).toEqual(["Contacts at Acme"]);
  });

  it("falls back to one flat search when the field's filters are not an object", async () => {
    const { state } = await mountLink({
      filters: [["status", "=", "Open"]],
      groups: [ACME, OTHERS],
    });
    await openList(state);
    expect(api.searchLinks).toHaveBeenCalledTimes(1);
    expect(api.searchLinks.mock.calls[0][1].filters).toEqual([["status", "=", "Open"]]);
    expect(document.querySelector("[data-slot=group-label]")).toBeNull();
  });

  it("sends one search and draws a flat list without groups", async () => {
    const { state } = await mountLink();
    await openList(state);
    expect(api.searchLinks).toHaveBeenCalledTimes(1);
    expect(api.searchLinks.mock.calls[0][1].limit).toBeUndefined();
    expect(document.querySelector("[data-slot=group-label]")).toBeNull();
    expect(shownList()).toEqual([["", ["Ann", "Bob", "Cid"]]]);
  });

  it("keeps the value's title above the sections and Create below them", async () => {
    const { state } = await mountLink({
      groups: [GLOBEX],
      modelValue: "C-1",
      title: "Ann",
      creatable: true,
    });
    await openList(state);
    const list = shownList();
    expect(list[0]).toEqual(["", ["Ann"]]);
    expect(list[1]).toEqual(["Contacts at Globex", ["Cid"]]);
    expect(list.at(-1)?.[1].at(-1)).toMatch(/^Create/);
  });

  it("keeps the other sections when one section's search fails", async () => {
    api.searchLinks.mockImplementation((doctype, query) =>
      query.filters?.company_name === "Acme"
        ? Promise.reject(new Error("bad filter"))
        : answer(doctype, query)
    );
    const { state } = await mountLink({ groups: [ACME, OTHERS] });
    await openList(state);
    expect(shownList()).toEqual([["Other contacts", ["Ann", "Bob", "Cid"]]]);
  });

  it("ignores a slower earlier search once a later one has answered", async () => {
    const held: Array<() => void> = [];
    api.searchLinks.mockImplementation((doctype, query) =>
      query.txt === ""
        ? new Promise((resolve) => held.push(() => resolve(answer(doctype, query))))
        : answer(doctype, query)
    );
    const { state, input } = await mountLink({ groups: [ACME, OTHERS] });
    state.open = true;
    await nextTick();
    input.value = "c";
    input.dispatchEvent(new Event("input"));
    await pastDebounce();
    await vi.waitFor(() => expect(shownList()).toEqual([["Other contacts", ["Cid"]]]));
    held.forEach((release) => release());
    await pastDebounce();
    expect(shownList()).toEqual([["Other contacts", ["Cid"]]]);
  });
});
