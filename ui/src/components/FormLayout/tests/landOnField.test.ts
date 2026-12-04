// `landOnField` shows the field's tab, waits for its cell, scrolls to it and puts the cursor in it.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, defineComponent, h, ref } from "vue";
import type { App } from "vue";
import FormLayout from "../FormLayout.vue";
import { landOnField } from "../landOnField";
import type { FormLayoutSchema } from "../types";

// reka-ui's Tabs paints nothing under happy-dom; this one draws only the active panel.
vi.mock("frappe-ui", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  Tabs: defineComponent({
    props: { tabs: { type: Array, required: true }, modelValue: [String, Number] },
    setup(props, { slots }) {
      return () => {
        const tabs = props.tabs as any[];
        const active = tabs.find((tab) => tab.value === props.modelValue) ?? tabs[0];
        return h("div", slots["tab-panel"]?.({ tab: active }));
      };
    },
  }),
}));

const LAYOUT: FormLayoutSchema = [
  {
    name: "details",
    label: "Details",
    sections: [{ columns: [{ fields: [{ fieldname: "title", fieldtype: "Data" }] }] }],
  },
  {
    name: "more",
    label: "More",
    sections: [{ columns: [{ fields: [{ fieldname: "notes", fieldtype: "Data" }] }] }],
  },
];

let app: App | undefined;
let host: HTMLElement | undefined;

afterEach(() => {
  app?.unmount();
  host?.remove();
  app = undefined;
  host = undefined;
});

function render() {
  const tab = ref("details");
  host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({
    render: () =>
      h(FormLayout, {
        layout: LAYOUT,
        doc: { title: "", notes: "" },
        tab: tab.value,
        "onUpdate:tab": (value: string) => (tab.value = value),
      }),
  });
  app.mount(host);
  return tab;
}

const scrolled = vi.fn();
Element.prototype.scrollIntoView = scrolled;

describe("landOnField", () => {
  it("shows the field's tab, scrolls to its cell and focuses its input", async () => {
    const tab = render();
    const landed = await landOnField(LAYOUT, "notes", {
      root: host,
      showTab: (identity) => (tab.value = identity),
    });
    expect(landed).toBe(true);
    expect(tab.value).toBe("more");
    const cell = host!.querySelector('.field[data-fieldname="notes"]')!;
    expect(scrolled.mock.contexts.at(-1)).toBe(cell);
    expect(document.activeElement).toBe(cell.querySelector("input"));
  });

  it("scrolls without the cursor when `cursor` is false", async () => {
    render();
    (document.activeElement as HTMLElement | null)?.blur();
    const landed = await landOnField(LAYOUT, "title", { root: host, cursor: false });
    expect(landed).toBe(true);
    expect(document.activeElement).toBe(document.body);
  });

  it("lands nowhere with a root that is not mounted yet", async () => {
    render();
    expect(await landOnField(LAYOUT, "title", { root: null })).toBe(false);
  });

  it("does not land in a closed section", async () => {
    render();
    host!.querySelector(".field")!.closest(".form-section-content")!.setAttribute("data-state", "closed");
    expect(await landOnField(LAYOUT, "title", { root: host })).toBe(false);
  });

  it("gives up on a field the form does not draw", async () => {
    render();
    const showTab = vi.fn();
    expect(await landOnField(LAYOUT, "missing", { root: host, showTab })).toBe(false);
    expect(showTab).not.toHaveBeenCalled();
  });
});
