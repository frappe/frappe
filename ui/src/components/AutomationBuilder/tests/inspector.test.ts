// @vitest-environment happy-dom
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, defineComponent, h, ref } from "vue";

const links = vi.hoisted(() => []);
const stub = vi.hoisted(() => (tag = "div") => ({ render: () => h(tag) }));
vi.mock("frappe-ui", () => ({
  call: vi.fn(),
  Button: stub("button"),
  ItemListRow: stub(),
  LoadingIndicator: stub(),
  FormControl: defineComponent({
    props: ["label"],
    setup: (props) => () => h("label", props.label),
  }),
}));
vi.mock("../../Link", () => ({
  Link: defineComponent({
    props: ["label", "doctype", "filters", "query"],
    setup: (props) => {
      links.push(props);
      return () => h("label", props.label);
    },
  }),
}));
vi.mock("../AutomationConditionEditor.vue", () => ({ default: stub() }));
vi.mock("../AutomationStepEditor.vue", () => ({ default: stub() }));
vi.mock("../AutomationTriggerDetails.vue", () => ({ default: stub() }));
vi.mock("../AutomationTriggerList.vue", () => ({ default: stub() }));
vi.mock("../AutomationFilters.vue", () => ({ default: stub() }));
vi.mock("../triggers", () => ({
  triggerDefinition: () => null,
  triggerFromValue: () => ({}),
  triggerGroups: () => [],
  triggerValue: () => "",
}));
import Inspector from "../AutomationInspector.vue";

const cleanup = [];
afterEach(() => {
  cleanup.splice(0).forEach((stop) => stop());
  links.splice(0);
});

function mountInspector({ runAsUser = "", doctypeQuery = "" } = {}) {
  const element = document.createElement("div");
  const doc = { document_type: "ToDo", run_as: "Automation User", filters: "[]" };
  const app = createApp({
    setup() {
      return () => h(Inspector, { doc, runAsUser });
    },
  });
  app.provide("automationDoctypeQuery", ref(doctypeQuery));
  app.mount(element);
  cleanup.push(() => app.unmount());
  return element;
}

describe("automation inspector", () => {
  it("offers run-as fields when the host doesn't fix the user", () => {
    expect(mountInspector().textContent).toContain("Run As");
  });

  it("hides run-as fields when the host fixes the user", () => {
    const text = mountInspector({ runAsUser: "me@example.com" }).textContent;
    expect(text).not.toContain("Run As");
    expect(text).not.toContain("Automation User");
  });

  it("searches DocTypes with the host query, keeping its own filters", () => {
    mountInspector({ doctypeQuery: "app.api.doctypes" });
    const picker = links.find((props) => props.doctype === "DocType");
    expect(picker.query).toBe("app.api.doctypes");
    expect(picker.filters).toEqual({ istable: 0, ptype: "read" });
  });
});
