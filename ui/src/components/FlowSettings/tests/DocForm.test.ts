import { afterEach, expect, it, vi } from "vitest";
import { createApp, h, reactive } from "vue";
import type { App } from "vue";
import DocForm from "../DocForm.vue";
import { FLOW_SETTINGS_HOST, call, type FlowBoot, type FlowSettingsHost } from "../host";
import type { FlowDoc, Spec } from "../specs";

vi.mock("../host", async (original) => ({
  ...(await original<typeof import("../host")>()),
  call: vi.fn(),
}));

const spec: Spec = {
  key: "things",
  doctype: "Thing",
  label: "Things",
  singular: "thing",
  titleField: "title",
  fields: [
    { name: "title", label: "Title", type: "text" },
    { name: "notes", label: "Notes", type: "textarea" },
    { name: "enabled", label: "Enabled", type: "check" },
    { name: "public", label: "Public", type: "check" },
    { name: "kind", label: "Kind", type: "select", options: ["A", "B"] },
  ],
  actions: [{ label: "Test connection", method: "test", when: (doc) => doc.name }],
};

const settle = () => new Promise((resolve) => setTimeout(resolve));
let app: App | null = null;
let root: HTMLElement;

async function mount(
  name: string | null,
  { record = {}, rights = ["read", "write", "create", "delete"], back = "Back to things" } = {} as {
    record?: FlowDoc;
    rights?: string[];
    back?: string;
  },
) {
  vi.mocked(call).mockResolvedValue({ name, title: "Alpha", enabled: 1, kind: "A", ...record });
  root = document.createElement("div");
  document.body.append(root);
  app = createApp({
    render: () => h(DocForm, { spec, name, title: "New thing", back }),
  });
  const host: FlowSettingsHost = {
    can: (_, ptype) => rights.includes(ptype),
    state: reactive<{ boot: FlowBoot }>({ boot: {} }),
    changed: () => {},
    renamed: () => {},
    takeNewRecord: () => false,
  };
  app.provide(FLOW_SETTINGS_HOST, host);
  app.mount(root);
  await settle();
}

const button = (label: string) =>
  [...root.querySelectorAll("button")].find((b) => b.textContent?.trim() === label);

afterEach(() => {
  app?.unmount();
  app = null;
  root.remove();
});

it("heads a saved record with its name, its actions, Save and a menu", async () => {
  await mount("thing-1");
  expect(root.querySelector("h2")?.textContent).toContain("Alpha");
  expect(button("Test connection")).toBeTruthy();
  expect(button("Save")?.disabled).toBe(true);
  expect(root.querySelector("[aria-label='More actions']")).toBeTruthy();
});

it("shows no menu when it would be empty", async () => {
  await mount("thing-1", { rights: ["read", "write"] });
  expect(button("Save")).toBeTruthy();
  expect(root.querySelector("[aria-label='More actions']")).toBeNull();
});

it("heads a new record with the page title and offers Create, with no menu", async () => {
  await mount(null);
  expect(root.querySelector("h2")?.textContent).toContain("New thing");
  expect(button("Create")).toBeTruthy();
  expect(button("Test connection")).toBeUndefined();
  expect(root.querySelector("[aria-label='More actions']")).toBeNull();
});

it("disables an action until the edits are saved", async () => {
  await mount("thing-1");
  const input = root.querySelector("form input") as HTMLInputElement;
  input.value = "Beta";
  input.dispatchEvent(new Event("input"));
  await settle();
  expect(button("Test connection")?.disabled).toBe(true);
  expect(button("Test connection")?.title).toBe("Save first");
  expect(button("Save")?.disabled).toBe(false);
  expect(root.textContent).toContain("Unsaved");
  // the heading keeps the saved name while the title is edited
  expect(root.querySelector("h2")?.textContent).toContain("Alpha");
});

it("puts Enabled in the header before Save, and saves it with Save", async () => {
  await mount("thing-1");
  const form = root.querySelector("form")!;
  expect(form.textContent).not.toContain("Enabled");
  const enabled = [...root.querySelectorAll<HTMLElement>("[role=switch]")].find(
    (el) => !form.contains(el),
  )!;
  expect(enabled.closest("label, div")?.textContent).toContain("Enabled");
  expect(enabled.compareDocumentPosition(button("Save")!)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
  expect(enabled.getAttribute("aria-checked")).toBe("true");
  expect(button("Save")?.disabled).toBe(true);
  enabled.click();
  await settle();
  expect(enabled.getAttribute("aria-checked")).toBe("false");
  expect(button("Save")?.disabled).toBe(false);
  // the badge follows the heading, before the header's actions
  const badge = [...root.querySelectorAll("span, div")].find(
    (el) => el.textContent?.trim() === "Unsaved",
  )!;
  expect(root.querySelector("h2")!.compareDocumentPosition(badge)).toBe(
    Node.DOCUMENT_POSITION_FOLLOWING,
  );
  expect(badge.compareDocumentPosition(enabled)).toBe(Node.DOCUMENT_POSITION_FOLLOWING);
});

it("on a page with no way back, puts the Unsaved badge after the heading", async () => {
  await mount("thing-1", { back: "" });
  (root.querySelector("form textarea") as HTMLTextAreaElement).value = "x";
  root.querySelector("form textarea")!.dispatchEvent(new Event("input"));
  await settle();
  const heading = root.querySelector("h2")!;
  expect(heading.textContent).toContain("New thing");
  expect(heading.nextElementSibling?.textContent?.trim()).toBe("Unsaved");
});

it("disables the header's Enabled without write access", async () => {
  await mount("thing-1", { rights: ["read"] });
  const form = root.querySelector("form")!;
  const enabled = [...root.querySelectorAll<HTMLButtonElement>("[role=switch]")].find(
    (el) => !form.contains(el),
  )!;
  expect(enabled.disabled).toBe(true);
});

it("puts switches first and long fields across the form", async () => {
  await mount("thing-1");
  const form = root.querySelector("form")!;
  expect(form.firstElementChild?.querySelector("[role=switch]")).toBeTruthy();
  expect(form.firstElementChild?.textContent).toContain("Public");
  expect(form.querySelector("textarea")?.closest(".col-span-full")).toBeTruthy();
  expect(form.querySelector("select, button[role=combobox]")?.closest(".col-span-full")).toBeNull();
});

it("says in a banner when the record comes with an app", async () => {
  await mount("thing-1", { record: { is_system_generated: 1 } });
  expect(root.querySelector("form [role=status]")?.textContent).toContain(
    "Comes with an app, so greyed-out fields can't be changed.",
  );
});
