// A panel row's `rest` slot draws the value while the field is not being edited; the editor replaces it.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, defineComponent, h, nextTick, ref } from "vue";

vi.mock("frappe-ui", async (importOriginal) => ({
  ...((await importOriginal()) as Record<string, unknown>),
  call: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn() },
  createResource: () => ({ data: null, loading: false, fetch() {}, reload() {} }),
  frappeRequest: vi.fn(),
}));

import { CommitKey, DocKey, NO_COMMIT, ResolveFieldKey, UpdateKey } from "../../FormLayout/types";
import type { FieldNode } from "../../FormLayout/types";
import SidePanelFieldRow from "../SidePanelFieldRow.vue";

const Control = defineComponent({
  setup: () => () => h("input", { "data-testid": "editor" }),
});

const FIELD: FieldNode = { fieldname: "owner_user", fieldtype: "Data", label: "Owner" };

const mounted: ReturnType<typeof createApp>[] = [];

afterEach(() => {
  for (const app of mounted.splice(0)) app.unmount();
  document.body.innerHTML = "";
});

function mount(rest?: (props: Record<string, any>) => any) {
  const root = document.createElement("div");
  document.body.appendChild(root);
  const app = createApp(
    defineComponent({
      render: () => h(SidePanelFieldRow, { field: FIELD }, rest ? { rest } : undefined),
    })
  );
  app.provide(DocKey, ref({ owner_user: "ann@example.com" }));
  app.provide(UpdateKey, vi.fn());
  app.provide(CommitKey, NO_COMMIT);
  app.provide(ResolveFieldKey, () => Control);
  app.mount(root);
  mounted.push(app);
  return root;
}

const restSlot = ({ field, value }: Record<string, any>) =>
  h("span", { "data-testid": "rest" }, `${field.label}: ${value}`);

async function startEditing(root: HTMLElement) {
  root.querySelector<HTMLElement>(`[data-fieldname="${FIELD.fieldname}"]`)!.click();
  await nextTick();
}

describe("a panel row's rest slot", () => {
  it("draws the value at rest with the field and its value", () => {
    const root = mount(restSlot);
    const rest = root.querySelector<HTMLElement>("[data-testid=rest]")!;
    expect(rest.textContent).toBe("Owner: ann@example.com");
    expect(rest.closest("[tabindex='0']")).not.toBeNull();
    expect(root.querySelector("[data-testid=editor]")).toBeNull();
  });

  it("gives way to the editor while the field is being edited", async () => {
    const root = mount(restSlot);
    await startEditing(root);
    expect(root.querySelector("[data-testid=editor]")).not.toBeNull();
    expect(root.querySelector("[data-testid=rest]")).toBeNull();
  });

  it("leaves the kit's read view as it is without the slot", async () => {
    const root = mount();
    const rest = root.querySelector<HTMLElement>(`[data-fieldname="${FIELD.fieldname}"]`)!;
    expect(rest.textContent?.trim()).toBe("ann@example.com");
    expect(rest.getAttribute("tabindex")).toBe("0");
    await startEditing(root);
    expect(root.querySelector("[data-testid=editor]")).not.toBeNull();
  });
});
