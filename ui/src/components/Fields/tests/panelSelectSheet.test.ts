// Below 640px a side panel row's Select opens a bottom sheet titled by the row's label; on a form,
// and from 640px up, it keeps its list. One media-query listener serves the page.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, reactive, ref } from "vue";
import type { App } from "vue";

import SelectField from "../SelectField.vue";
import SidePanelFieldRow from "../../SidePanel/SidePanelFieldRow.vue";
import { CommitKey, DocKey, UpdateKey } from "../types";
import type { FieldMeta } from "../types";

const media = {
  phone: true,
  asked: 0,
  listening: 0,
  change: (_event: { matches: boolean }) => {},
};

function matchMedia(query: string) {
  media.asked++;
  return {
    matches: media.phone,
    media: query,
    addEventListener: (
      _type: string,
      listener: (event: { matches: boolean }) => void
    ) => {
      media.listening++;
      media.change = listener;
    },
    removeEventListener: () => media.listening--,
  };
}

const status: FieldMeta = {
  fieldname: "status",
  fieldtype: "Select",
  label: "Status",
  options: "\nOpen\nClosed",
};

const apps: App[] = [];

beforeEach(() => {
  Object.assign(media, { phone: true, asked: 0, listening: 0 });
  vi.stubGlobal("matchMedia", matchMedia);
});

afterEach(() => {
  for (const app of apps.splice(0)) app.unmount();
  vi.unstubAllGlobals();
  document.body.innerHTML = "";
});

async function settle() {
  for (let i = 0; i < 5; i++) await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 0));
}

async function mount(
  render: () => ReturnType<typeof h>,
  doc: Record<string, unknown> = {}
) {
  const record = ref(doc);
  const commit = vi.fn();
  const host = document.createElement("div");
  document.body.appendChild(host);
  const app = createApp({ render });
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
  return { host, commit };
}

/** A side panel row a pointer opened, as a tap does. */
async function mountRow(
  field: FieldMeta = status,
  value: string | null = "Open"
) {
  const mounted = await mount(() => h(SidePanelFieldRow, { field }), {
    [field.fieldname]: value,
  });
  mounted.host
    .querySelector<HTMLElement>(`[data-fieldname="${field.fieldname}"]`)!
    .click();
  await settle();
  return mounted;
}

const sheet = () =>
  document.body.querySelector<HTMLElement>("[data-panel-select-sheet]");
const rows = () => [
  ...(sheet()?.querySelectorAll<HTMLElement>("button[aria-pressed]") ?? []),
];
const rowNamed = (text: string) =>
  rows().find((row) => row.textContent?.trim() === text)!;
const editing = (host: HTMLElement) =>
  !!host.querySelector("[data-slot=trigger]");

describe("a side panel Select on a phone", () => {
  it("opens a sheet titled by the row's label, with no list over the row", async () => {
    const { host } = await mountRow();
    expect(sheet()!.closest("[role=dialog]")!.textContent).toContain("Status");
    expect(document.body.querySelector("[role=listbox]")).toBeNull();
    expect(
      host.querySelector("[data-slot=trigger]")!.getAttribute("aria-label")
    ).toBe("Status");
    expect(rows().map((row) => row.textContent?.trim())).toEqual([
      "Open",
      "Closed",
    ]);
    expect(rowNamed("Open").getAttribute("aria-pressed")).toBe("true");
  });

  it("commits a pick and closes the row", async () => {
    const { host, commit } = await mountRow();
    rowNamed("Closed").click();
    await settle();
    expect(commit).toHaveBeenCalledWith("status", "Closed");
    expect(sheet()).toBeNull();
    expect(editing(host)).toBe(false);
  });

  it("closes the row when the sheet closes with nothing picked", async () => {
    const { host, commit } = await mountRow();
    rowNamed("Open").click();
    await settle();
    expect(commit).not.toHaveBeenCalled();
    expect(editing(host)).toBe(false);
  });

  it("sends the row its Esc on a dismiss, cancelled and not bubbling past the row", async () => {
    const { host } = await mountRow();
    const cell = host
      .querySelector<HTMLElement>("[data-slot=trigger]")!
      .closest("[data-fieldname]")!;
    const seen: boolean[] = [];
    cell.addEventListener("keydown", (event) =>
      seen.push(event.defaultPrevented)
    );
    const outside = vi.fn();
    document.addEventListener("keydown", outside);
    rowNamed("Open").click();
    await settle();
    document.removeEventListener("keydown", outside);
    expect(seen).toEqual([true]);
    expect(outside).not.toHaveBeenCalled();
    expect(editing(host)).toBe(false);
  });

  it("closes the row when Esc closes the sheet", async () => {
    const { host, commit } = await mountRow();
    sheet()!.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Escape", bubbles: true })
    );
    await settle();
    expect(sheet()).toBeNull();
    expect(commit).not.toHaveBeenCalled();
    expect(editing(host)).toBe(false);
  });

  it("closes the sheet, and opens no list, when the window grows past 640px", async () => {
    const { host } = await mount(() =>
      h(SelectField, {
        field: status,
        modelValue: "Open",
        panel: true,
        openPicker: true,
      })
    );
    expect(sheet()).not.toBeNull();
    media.change({ matches: false });
    await settle();
    expect(sheet()).toBeNull();
    expect(host.querySelector('[aria-expanded="true"]')).toBeNull();
  });

  it("clears to the empty choice, unless the field is required", async () => {
    const { commit } = await mountRow();
    sheet()!.querySelector<HTMLElement>("[data-slot=clear]")!.click();
    await settle();
    expect(commit).toHaveBeenCalledWith("status", "");

    apps.splice(0).forEach((app) => app.unmount());
    document.body.innerHTML = "";
    await mountRow({ ...status, reqd: 1 });
    expect(sheet()!.querySelector("[data-slot=clear]")).toBeNull();
  });

  it("opens the sheet again from the box", async () => {
    const { host } = await mount(() =>
      h(SelectField, { field: status, modelValue: "Open", panel: true })
    );
    expect(sheet()).toBeNull();
    host.querySelector<HTMLElement>("[data-slot=trigger]")!.dispatchEvent(
      new PointerEvent("pointerdown", {
        bubbles: true,
        button: 0,
        pointerType: "mouse",
      })
    );
    await settle();
    expect(sheet()).not.toBeNull();
  });
});

describe("a Select that keeps its list", () => {
  it("on a form, below 640px", async () => {
    const { host } = await mount(() =>
      h(SelectField, { field: status, modelValue: "Open", openPicker: true })
    );
    expect(host.querySelector('[aria-expanded="true"]')).not.toBeNull();
    expect(sheet()).toBeNull();
  });

  it("in a panel row, from 640px up", async () => {
    media.phone = false;
    await mountRow();
    expect(document.body.querySelector("[role=listbox]")).not.toBeNull();
    expect(sheet()).toBeNull();
  });
});

describe("a Select's attributes", () => {
  it("reach its box, merged with the panel frame's classes", async () => {
    media.phone = false;
    const { host } = await mount(() =>
      h(SelectField, {
        field: status,
        modelValue: "Open",
        panel: true,
        class: "x-host",
      })
    );
    const trigger = host.querySelector("[data-slot=trigger]")!;
    expect(trigger.classList.contains("x-host")).toBe(true);
    expect(trigger.classList.contains("w-full")).toBe(true);
  });
});

describe("usePhone", () => {
  it("keeps one media-query listener for several fields, and drops it with the last", async () => {
    const fields = reactive([1, 2, 3]);
    await mount(() =>
      h(
        "div",
        fields.map((n) =>
          h(SelectField, {
            key: n,
            field: status,
            modelValue: null,
            panel: true,
          })
        )
      )
    );
    expect(media.asked).toBe(1);
    expect(media.listening).toBe(1);
    apps.splice(0).forEach((app) => app.unmount());
    expect(media.listening).toBe(0);
  });
});
