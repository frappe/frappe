// @vitest-environment happy-dom
import { EditorView } from "@codemirror/view";
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref, type App } from "vue";

vi.mock("../AutomationFilters.vue", () => ({
  default: { render: () => h("div", { "data-testid": "filters" }) },
}));
vi.mock("../../../composables/useDoctypeMeta", () => ({
  useDoctypeMeta: () => ({ meta: ref(null) }),
}));
import ConditionEditor from "../AutomationConditionEditor.vue";

const EXPRESSION = 'doc.message.strip().lower() in ("hi", "hello")';

let app: App | null = null;
let host: HTMLElement;

afterEach(() => {
  app?.unmount();
  app = null;
  host.remove();
});

function mount(condition: string, props = {}) {
  const value = ref(condition);
  host = document.body.appendChild(document.createElement("div"));
  app = createApp({
    render: () =>
      h(ConditionEditor, {
        modelValue: value.value,
        "onUpdate:modelValue": (next: string) => (value.value = next),
        ...props,
      }),
  });
  app.mount(host);
  return value;
}

async function codeView() {
  const element = await vi.waitFor(() => {
    const found = host.querySelector<HTMLElement>(".cm-editor");
    if (!found) throw new Error("The code editor did not mount");
    return found;
  });
  return EditorView.findFromDOM(element)!;
}

function switchToExpression() {
  [...host.querySelectorAll<HTMLElement>("button, [role=radio]")]
    .find((element) => element.textContent?.trim() === "Expression")!
    .click();
}

describe("automation condition editor", () => {
  it("shows an expression that filters cannot represent", async () => {
    mount(EXPRESSION);
    expect((await codeView()).state.doc.toString()).toBe(EXPRESSION);
    expect(host.querySelector("[data-testid=filters]")).toBeNull();
  });

  it("opens the code editor when switching from filters to expression", async () => {
    mount('doc.status == "Open"');
    expect(host.querySelector("[data-testid=filters]")).not.toBeNull();
    switchToExpression();
    expect((await codeView()).state.doc.toString()).toBe(
      'doc.status == "Open"'
    );
  });

  it("emits edits", async () => {
    const value = mount(EXPRESSION);
    const view = await codeView();
    view.dispatch({
      changes: { from: 0, to: view.state.doc.length, insert: "doc.docstatus" },
    });
    await nextTick();
    expect(value.value).toBe("doc.docstatus");
  });

  it("shows the placeholder while there is no expression", async () => {
    mount("", { placeholder: "doc.status == 'Open'" });
    switchToExpression();
    expect((await codeView()).dom.textContent).toContain(
      "doc.status == 'Open'"
    );
  });
});
