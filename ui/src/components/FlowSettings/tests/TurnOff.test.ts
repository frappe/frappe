import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createApp, defineComponent, reactive, ref, type App } from "vue";
import {
  FLOW_SETTINGS_HOST,
  type FlowBoot,
  type FlowSettingsHost,
} from "../host";
import { useRecordList } from "../records";
import type { FlowDoc, Spec } from "../specs";

const { call, danger } = vi.hoisted(() => ({ call: vi.fn(), danger: vi.fn() }));
vi.mock("frappe-ui", async (original) => {
  const ui = await original<typeof import("frappe-ui")>();
  return { ...ui, frappeRequest: ({ url, params }: { url: string; params: object }) => call(url, params), dialog: { ...ui.dialog, danger } };
});

const spec: Spec = {
  key: "agents",
  doctype: "Flow Agent",
  label: "Agents",
  singular: "agent",
  titleField: "title",
  listFields: ["name", "title"],
  offMessage: "This agent stops answering until you turn it on again.",
  fields: [{ name: "enabled", label: "Enabled", type: "check" }],
};

const settle = () => new Promise((resolve) => setTimeout(resolve));
let app: App | null = null;
let list: ReturnType<typeof useRecordList>;
const saves = () =>
  call.mock.calls.filter(([method]) => method === "frappe.client.set_value");

beforeEach(async () => {
  call
    .mockReset()
    .mockImplementation(async (method: string) =>
      method === "frappe.client.get_list"
        ? [{ name: "a1", title: "Support bot", enabled: 1 }]
        : {},
    );
  danger.mockReset();
  app = createApp(
    defineComponent({
      setup() {
        list = useRecordList(spec, { query: ref("") });
        return () => null;
      },
    }),
  );
  app.provide(FLOW_SETTINGS_HOST, {
    can: () => true,
    state: reactive<{ boot: FlowBoot }>({ boot: {} }),
    changed: () => {},
    renamed: () => {},
    takeNewRecord: () => false,
  } satisfies FlowSettingsHost);
  app.mount(document.createElement("div"));
  await new Promise((resolve) => setTimeout(resolve, 350)); // the list's search waits 300 ms
});
afterEach(() => app?.unmount());

const row = () => list.rows.value[0] as FlowDoc;

it("asks before it turns a record off, and saves only on confirm", async () => {
  const done = list.setEnabled(row(), false);
  await settle();
  expect(danger).toHaveBeenCalledOnce();
  expect(danger.mock.calls[0][0]).toMatchObject({
    title: "Turn off Support bot",
    message: spec.offMessage,
    confirmLabel: "Turn off",
  });
  expect(row().enabled).toBe(1);
  expect(saves()).toHaveLength(0);

  danger.mock.calls[0][0].onConfirm();
  await done;
  expect(row().enabled).toBe(0);
  expect(saves()[0][1]).toMatchObject({
    name: "a1",
    fieldname: "enabled",
    value: 0,
  });
});

it("keeps the record on when the confirm is cancelled", async () => {
  const done = list.setEnabled(row(), false);
  await settle();
  danger.mock.calls[0][0].onCancel();
  await done;
  expect(row().enabled).toBe(1);
  expect(saves()).toHaveLength(0);
});

it("turns a record on with no confirm", async () => {
  row().enabled = 0;
  await list.setEnabled(row(), true);
  expect(danger).not.toHaveBeenCalled();
  expect(row().enabled).toBe(1);
  expect(saves()[0][1]).toMatchObject({ value: 1 });
});
