// A Dynamic Link whose type field is empty: a press or a key does nothing in it, and it names the field to set.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, reactive, ref } from "vue";
import type { App, Component } from "vue";

vi.mock("../../../composables/usePhone", async () => {
  const phone = (await import("vue")).ref(false);
  return { usePhone: () => phone };
});
vi.mock("../../Link/searchLinks", () => ({ searchLinks: vi.fn(async () => []) }));

import FormLayout from "../../FormLayout/FormLayout.vue";
import { fieldsToLayout } from "../../FormLayout/fieldsToLayout";
import SidePanelFieldRow from "../../SidePanel/SidePanelFieldRow.vue";
import { CommitKey, DocKey, FieldLabelKey, NO_COMMIT, ParentDocKey, UpdateKey } from "../types";
import type { FieldMeta } from "../types";
import { usePhone } from "../../../composables/usePhone";
import DynamicLinkField from "../DynamicLinkField.vue";

const REASON = "Set Reference Type first";
const type: FieldMeta = {
  fieldname: "reference_doctype",
  fieldtype: "Link",
  options: "DocType",
  label: "Reference Type",
};
const name: FieldMeta = {
  fieldname: "reference_name",
  fieldtype: "Dynamic Link",
  options: "reference_doctype",
  label: "Reference",
};

const phone = usePhone();
const apps: App[] = [];

beforeEach(() => {
  phone.value = false;
});

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount();
  document.body.innerHTML = "";
});

async function mount(
  component: Component,
  props: Record<string, unknown>,
  { doc = {}, parentDoc, labelOf }: Record<string, any> = {}
) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  const app = createApp({ render: () => h(component, props) });
  app.provide(DocKey, ref(doc));
  app.provide(CommitKey, NO_COMMIT);
  app.provide(UpdateKey, () => {});
  if (parentDoc) app.provide(ParentDocKey, ref(parentDoc));
  if (labelOf) app.provide(FieldLabelKey, labelOf);
  app.mount(host);
  apps.push(app);
  await nextTick();
  return host;
}

const labelOf = (fieldname: string) =>
  fieldname === "reference_doctype" ? "Reference Type" : undefined;
const box = (host: Element) => host.querySelector<HTMLElement>("[aria-description]");

function press(target: Element) {
  const event = new MouseEvent("mousedown", { bubbles: true, cancelable: true });
  target.dispatchEvent(event);
  return event;
}

describe("a Dynamic Link with no type", () => {
  it("takes no press, and its input neither focus nor typing", async () => {
    const host = await mount(DynamicLinkField, { field: name, modelValue: null }, { labelOf });
    const input = host.querySelector("input")!;
    expect(input.disabled).toBe(true);
    expect(input.hasAttribute("inert") || (input as any).inert).toBe(true);
    expect(press(host.querySelector('[data-slot="trigger"] [data-slot="trigger"]')!).defaultPrevented).toBe(true);
  });

  it("is one tab stop that names itself and the field to set", async () => {
    const host = await mount(DynamicLinkField, { field: name, modelValue: null }, { labelOf });
    const stop = box(host)!;
    expect(stop.tabIndex).toBe(0);
    expect(stop.getAttribute("aria-label")).toBe("Reference");
    expect(stop.getAttribute("aria-disabled")).toBe("true");
    expect(stop.getAttribute("aria-description")).toBe(REASON);
  });

  it("shows the reason as a tooltip on keyboard focus", async () => {
    const host = await mount(DynamicLinkField, { field: name, modelValue: null }, { labelOf });
    box(host)!.focus();
    await vi.waitFor(() =>
      expect(document.querySelector('[data-slot="bubble"]')?.textContent).toContain(REASON)
    );
  });

  it("never shows a raw fieldname when no provider knows the label", async () => {
    const host = await mount(DynamicLinkField, { field: name, modelValue: null });
    expect(box(host)!.getAttribute("aria-description")).toBe("Set the type first");
  });

  it("keeps the field's placeholder on a desktop", async () => {
    const field = { ...name, placeholder: "Pick one" };
    const host = await mount(DynamicLinkField, { field, modelValue: null }, { labelOf });
    expect(host.querySelector("input")!.placeholder).toBe("Pick one");
  });

  it("says it in the placeholder on a phone, which has no hover", async () => {
    phone.value = true;
    const host = await mount(DynamicLinkField, { field: name, modelValue: null }, { labelOf });
    expect(host.querySelector("input")!.placeholder).toBe(REASON);
  });

  it("reads the type from the row, then the parent", async () => {
    const parent = { parentDoc: { reference_doctype: "User" }, labelOf };
    const typed = await mount(DynamicLinkField, { field: name, modelValue: null, row: {} }, parent);
    expect(box(typed)).toBeNull();
  });

  it("stays plain text when read-only", async () => {
    const field = { ...name, readOnly: true };
    const host = await mount(DynamicLinkField, { field, modelValue: null }, { labelOf });
    expect(box(host)).toBeNull();
  });
});

describe("in a form", () => {
  it("takes the type field's label from the layout, and follows the type", async () => {
    const doc = reactive<Record<string, any>>({});
    const layout = fieldsToLayout([type, name]);
    const host = await mount(FormLayout, { doc, layout });
    const field = host.querySelector('[data-fieldname="reference_name"]')!;
    expect(box(field)!.getAttribute("aria-description")).toBe(REASON);

    doc.reference_doctype = "User";
    await nextTick();
    expect(box(field)).toBeNull();
    expect(field.querySelector("input")!.disabled).toBe(false);

    doc.reference_doctype = "";
    await nextTick();
    expect(box(field)!.getAttribute("aria-description")).toBe(REASON);
  });

  it("names a grid cell's type by the table's column", async () => {
    const table: FieldMeta = {
      fieldname: "links",
      fieldtype: "Table",
      options: "Row",
      childFields: [type, name],
    };
    const doc = reactive({ links: [{ name: "r1" }] });
    const host = await mount(FormLayout, { doc, layout: fieldsToLayout([table]) });
    const cell = host.querySelector('.grid-cell[data-fieldname="reference_name"]')!;
    expect(box(cell)!.getAttribute("aria-description")).toBe(REASON);
    expect(box(cell)!.getAttribute("aria-label")).toBe("Reference");
  });
});

describe("in a side panel row", () => {
  it("stays shut and keeps its place in the tab order", async () => {
    const host = await mount(SidePanelFieldRow, { field: name }, { labelOf });
    const rest = box(host)!;
    expect(rest.getAttribute("aria-description")).toBe(REASON);
    expect(rest.tabIndex).toBe(0);
    expect(press(rest).defaultPrevented).toBe(true);
    rest.click();
    rest.focus();
    await nextTick();
    expect(host.querySelector("input")).toBeNull();
  });

  it("opens once the type is set", async () => {
    const doc = { reference_doctype: "User" };
    const host = await mount(SidePanelFieldRow, { field: name }, { doc, labelOf });
    expect(box(host)).toBeNull();
    host.querySelector<HTMLElement>('[tabindex="0"]')!.click();
    await nextTick();
    expect(host.querySelector("input")!.disabled).toBe(false);
  });
});
