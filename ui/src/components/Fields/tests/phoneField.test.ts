// A Phone field draws a country picker, saves desk's "<dial code>-<number>", and writes only on an edit.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref, type App } from "vue";

const onPhone = ref(false);
vi.mock("../../../composables/usePhone", () => ({ usePhone: () => onPhone }));

import PhoneField from "../PhoneField.vue";
import SidePanelRowRest from "../../SidePanel/SidePanelRowRest.vue";
import { DocKey, FieldActionsKey } from "../types";

const systemZone = Intl.DateTimeFormat().resolvedOptions().timeZone;
let app: App | undefined;

beforeEach(() => {
  (window as any).sysdefaults = { country: "India" };
  // A zone in no country, so the site's country decides.
  const options = Intl.DateTimeFormat.prototype.resolvedOptions;
  vi.spyOn(Intl.DateTimeFormat.prototype, "resolvedOptions").mockImplementation(function (
    this: Intl.DateTimeFormat
  ) {
    const asked = options.call(this);
    return asked.timeZone === systemZone ? { ...asked, timeZone: "Etc/Unknown" } : asked;
  });
});

afterEach(() => {
  app?.unmount();
  app = undefined;
  onPhone.value = false;
  vi.restoreAllMocks();
  delete (window as any).sysdefaults;
  document.body.innerHTML = "";
});

async function settle() {
  for (let i = 0; i < 6; i++) await nextTick();
  await new Promise((resolve) => setTimeout(resolve, 0));
}

function render(start: unknown = "", props: Record<string, unknown> = {}, actions?: any, doc?: any) {
  const value = ref(start);
  const updates: unknown[] = [];
  const committed: unknown[] = [];
  const el = document.createElement("div");
  document.body.appendChild(el);
  app = createApp({
    render: () =>
      h(PhoneField, {
        field: { fieldname: "f", fieldtype: "Phone", label: "F", description: "Desc" },
        modelValue: value.value,
        "onUpdate:modelValue": (v: unknown) => {
          updates.push(v);
          value.value = v;
        },
        onChange: (v: unknown) => committed.push(v),
        ...props,
      }),
  });
  if (actions) app.provide(FieldActionsKey, actions);
  if (doc) app.provide(DocKey, doc);
  app.mount(el);
  const input = el.querySelector<HTMLInputElement>("input[type=tel]")!;
  const country = el.querySelector<HTMLButtonElement>("[data-slot=country]")!;
  return { el, value, updates, committed, input, country };
}

async function type(input: HTMLInputElement, text: string) {
  input.focus();
  input.value = text;
  input.dispatchEvent(new Event("input", { bubbles: true }));
  await nextTick();
}

async function leave(input: HTMLInputElement) {
  input.dispatchEvent(new Event("change", { bubbles: true }));
  input.blur();
  await nextTick();
}

async function pickInSheet(country: HTMLButtonElement, search: string) {
  country.click();
  await settle();
  const query = document.querySelector<HTMLInputElement>("[data-slot=search] input")!;
  query.value = search;
  query.dispatchEvent(new Event("input"));
  await nextTick();
  const rows = document.querySelectorAll<HTMLButtonElement>("button[data-slot=item]");
  expect(rows).toHaveLength(1);
  rows[0].click();
  await settle();
}

describe("an untouched Phone value", () => {
  it.each([null, undefined, "", "7666980887", "+917666980887", "+91 76669 80887", "+91-1"])(
    "%j is not rewritten by mount, focus or blur",
    async (start) => {
      const { input, updates, committed } = render(start);
      input.focus();
      await leave(input);
      expect(updates).toEqual([]);
      expect(committed).toEqual([]);
    }
  );

  it("still shows a number without a code, with no country", () => {
    const { input, country, el } = render("7666980887");
    expect(input.value).toBe("7666980887");
    expect(country.getAttribute("aria-label")).toBe("Select country");
    expect(el.querySelector("[data-slot=isd]")).toBeNull();
  });
});

describe("typing a number", () => {
  it("takes the country already chosen and commits once", async () => {
    const { input, value, committed } = render(null);
    await type(input, "7666980887");
    expect(value.value).toBe("+91-7666980887");
    expect(committed).toEqual([]);
    await leave(input);
    expect(committed).toEqual(["+91-7666980887"]);
    expect(input.value).toBe("7666980887");
  });

  it.each(["+91 76669 80887", " +9176669 80887", "+91-76669 80887"])(
    "sets the country and the number from a pasted %j",
    async (pasted) => {
      const { input, country, value, committed } = render("+44-2079460958");
      await type(input, pasted);
      expect(value.value).toBe("+91-76669 80887");
      expect(input.value).toBe("76669 80887");
      expect(country.getAttribute("aria-label")).toBe("Country: India");
      // No native `change` follows a number the control rewrote.
      input.blur();
      await settle();
      expect(committed).toEqual(["+91-76669 80887"]);
    }
  );

  it("saves an emptied number as empty, and the next number has a code again", async () => {
    const { input, value, committed } = render("7666980887");
    await type(input, "");
    await leave(input);
    expect(value.value).toBe("");
    expect(committed).toEqual([""]);
    await type(input, "7666980888");
    expect(value.value).toBe("+91-7666980888");
  });

  it("commits nothing when the edit ends where it began", async () => {
    const { input, committed } = render("+91-7666980887");
    await type(input, "76669808871");
    await type(input, "7666980887");
    await leave(input);
    expect(committed).toEqual([]);
  });

  it("holds the commit while focus goes to the country picker", async () => {
    const { input, country, committed } = render("");
    await type(input, "7666980887");
    country.dispatchEvent(new Event("pointerdown", { bubbles: true }));
    input.dispatchEvent(new Event("change", { bubbles: true }));
    country.focus();
    expect(committed).toEqual([]);
    country.blur();
    country.dispatchEvent(
      new FocusEvent("focusout", { bubbles: true, relatedTarget: document.body })
    );
    expect(committed).toEqual(["+91-7666980887"]);
  });

	it("commits an edit when its row closes before focus leaves", async () => {
		const doc = ref<Record<string, unknown>>({ f: "" });
		const { input, value, committed } = render("", { panel: true }, undefined, doc);
		await type(input, "+91 7666980887");
		doc.value.f = value.value;
		app!.unmount();
		expect(committed).toEqual(["+91-7666980887"]);
	});

	it("commits nothing when a panel row's Escape put the old value back", async () => {
		const doc = ref<Record<string, unknown>>({ f: "+91-1" });
		const { input, committed } = render("+91-1", { panel: true }, undefined, doc);
		await type(input, "7666980887");
		app!.unmount();
		expect(committed).toEqual([]);
	});

	it.each([
		["grid cell", { row: { f: "" } }],
		["row dialog", {}],
	])("commits nothing when its row is deleted in the middle of an edit in a %s", async (_, props) => {
		const doc = ref<Record<string, unknown>>({ f: "" });
		const { input, value, committed } = render("", props, undefined, doc);
		await type(input, "7666980887");
		doc.value.f = value.value;
		app!.unmount();
		expect(committed).toEqual([]);
	});
});

describe("picking a country", () => {
  beforeEach(() => (onPhone.value = true));

  it("opens a bottom sheet on a phone and commits a number with its new code once", async () => {
    const { country, value, committed } = render("7666980887");
    await pickInSheet(country, "germany");
    expect(value.value).toBe("+49-7666980887");
    expect(committed).toEqual(["+49-7666980887"]);
  });

  it("saves nothing while the number is empty", async () => {
    const { country, updates, committed } = render(null);
    await pickInSheet(country, "+49");
    expect(country.getAttribute("aria-label")).toBe("Country: Germany");
    expect(updates).toEqual([]);
    expect(committed).toEqual([]);
  });
});

describe("a Phone field's surfaces", () => {
  it("shows another record's value as it comes", async () => {
    const { value, input, country } = render("+91-1");
    value.value = "+49-2";
    await nextTick();
    expect(input.value).toBe("2");
    value.value = "3";
    await nextTick();
    expect(country.getAttribute("aria-label")).toBe("Select country");
  });

  it("puts the number before the picker in the DOM, so focus and the grid reach it first", () => {
    const { el, input } = render("");
    expect(el.querySelector("input, button")).toBe(input);
  });

  it("draws the host's action in a form, and none in a grid cell", () => {
    const actions = { for: () => [{ label: "Call", run: () => {} }] };
    expect(render("+91-1", {}, actions).el.querySelector("[data-slot=field-action]")).not.toBeNull();
    app!.unmount();
    const cell = render("+91-1", { row: {} }, actions).el;
    expect(cell.querySelector("[data-slot=field-action]")).toBeNull();
    expect(cell.querySelector("[data-slot=trigger]")!.className).toContain("border-0");
  });

  it.each([
    [true, "+91-1", "+911", true],
    [true, "1", "1", true],
    [true, "", "Add F...", false],
    [false, "+91-1", "+91-1", false],
  ])(
    "a panel row at rest, editable %s, draws %j as %j",
    (interactive, value, text, hasFlag) => {
      const el = document.createElement("div");
      const field = { fieldname: "f", fieldtype: "Phone" };
      app = createApp(SidePanelRowRest, {
        ...{ field, value, display: value, interactive },
        ...{ placeholder: "Add F...", pickable: true, imageUrl: "", focusable: true },
      });
      app.mount(el);
      expect(el.textContent!.replace(/\s+(?=\d|$)/g, "").trim()).toBe(text);
      expect(!!el.querySelector("img, .lucide-globe")).toBe(hasFlag);
    }
  );
});
