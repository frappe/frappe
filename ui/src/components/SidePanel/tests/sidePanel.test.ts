import { afterEach, describe, expect, it } from "vitest";
import { createApp, h, nextTick, ref } from "vue";
import type { App, VNode } from "vue";
import SidePanelField from "../SidePanelField.vue";
import SidePanelSection from "../SidePanelSection.vue";

let app: App | undefined;
let host: HTMLElement | undefined;

afterEach(() => {
  app?.unmount();
  host?.remove();
  app = undefined;
  host = undefined;
});

function mount(render: () => VNode) {
  host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({ render });
  app.mount(host);
  return host;
}

function field(
  props: Record<string, unknown>,
  slots: Record<string, () => unknown> = {}
) {
  const opened: number[] = [];
  const root = mount(() =>
    h(
      SidePanelField,
      { label: "Website", ...props, onOpen: () => opened.push(1) },
      { default: () => h("input", { "data-slot": "control" }), ...slots }
    )
  );
  return { root, opened };
}

function click(target: Element, init: MouseEventInit = {}) {
  const event = new MouseEvent("click", {
    bubbles: true,
    cancelable: true,
    ...init,
  });
  target.dispatchEvent(event);
  return event;
}

describe("SidePanelField", () => {
  it("draws the label beside the app's control, in a 130px column", () => {
    const { root } = field({});
    const row = root.firstElementChild!;
    expect(row.className).toContain("grid-cols-[130px_minmax(0,1fr)]");
    expect(row.textContent).toContain("Website");
    expect(
      root.querySelector(".field-box input[data-slot=control]")
    ).not.toBeNull();
  });

  it("marks a required field with a star", () => {
    expect(field({}).root.querySelector('[role="img"]')).toBeNull();
    app?.unmount();
    const star = field({ required: true }).root.querySelector('[role="img"]');
    expect(star?.textContent).toBe("*");
    expect(star?.getAttribute("aria-label")).toBe("Required");
  });

  it("gives an editable row the hover fill and a read-only row none", () => {
    expect(field({}).root.querySelector(".field-box")!.className).toContain(
      "hover:bg-surface-gray-2"
    );
    app?.unmount();
    expect(
      field({ readOnly: true }).root.querySelector(".field-box")!.className
    ).not.toContain("hover:bg-surface-gray-2");
  });

  it("draws no open arrow without an href", () => {
    expect(field({}).root.querySelector("a")).toBeNull();
  });

  it("opens a record through the host on a plain click and leaves a modified click to the browser", () => {
    const { root, opened } = field({
      href: "/crm/organizations/Flash",
      label: "Organization",
    });
    const arrow = root.querySelector("a")!;
    expect(arrow.getAttribute("href")).toBe("/crm/organizations/Flash");
    expect(arrow.getAttribute("aria-label")).toBe("Open Organization");
    expect(arrow.className).toContain("group-hover/field:opacity-100");
    expect(arrow.className).toContain("[@media(hover:none)]:opacity-100");

    expect(click(arrow).defaultPrevented).toBe(true);
    expect(opened).toHaveLength(1);
    expect(click(arrow, { metaKey: true }).defaultPrevented).toBe(false);
    expect(opened).toHaveLength(1);
  });

  it("opens an external address in a new tab", () => {
    const { root, opened } = field({
      href: "https://flash.com",
      external: true,
    });
    const arrow = root.querySelector("a")!;
    expect(arrow.getAttribute("target")).toBe("_blank");
    expect(arrow.getAttribute("rel")).toBe("noopener noreferrer");
    expect(click(arrow).defaultPrevented).toBe(false);
    expect(opened).toHaveLength(0);
  });

  it("names the arrow with hrefLabel when given", () => {
    const { root } = field({
      href: "/x",
      hrefLabel: "Open Flash Technologies",
    });
    expect(root.querySelector("a")!.getAttribute("aria-label")).toBe(
      "Open Flash Technologies"
    );
  });

  it("draws the actions slot beside the arrow", () => {
    const { root } = field(
      {},
      { actions: () => h("button", { class: "edit" }) }
    );
    expect(root.querySelector(".field-box button.edit")).not.toBeNull();
  });
});

describe("SidePanelSection", () => {
  function section(label?: string) {
    const open = ref(true);
    const root = mount(() =>
      h(
        SidePanelSection,
        {
          label,
          open: open.value,
          "onUpdate:open": (value: boolean) => (open.value = value),
        },
        {
          default: () => h("div", { class: "row" }, "Industry"),
          actions: () => h("button", { class: "action" }),
        }
      )
    );
    return { root, open };
  }

  it("toggles its rows from the header and says so", async () => {
    const { root, open } = section("Organization Details");
    const header = root.querySelector("[data-slot=header]")!;
    const button = header.querySelector("button")!;
    expect(header.className).toContain("sticky");
    expect(button.textContent).toContain("Organization Details");
    expect(button.getAttribute("aria-expanded")).toBe("true");
    expect(root.querySelector(".lucide-chevron-up")).not.toBeNull();

    click(header);
    await nextTick();
    expect(open.value).toBe(false);
    // closed rows stay mounted, so a row's own state survives
    const content = root.querySelector<HTMLElement>("[data-slot=content]")!;
    const rows = root.querySelector<HTMLElement>("[data-slot=body]")!.parentElement!;
    expect(root.querySelector(".row")).not.toBeNull();
    expect(content.dataset.state).toBe("closed");
    expect(rows.inert).toBe(true);
    expect(button.getAttribute("aria-expanded")).toBe("false");
    expect(root.querySelector(".lucide-chevron-down")).not.toBeNull();

    click(button);
    await nextTick();
    expect(open.value).toBe(true);
    expect(content.dataset.state).toBe("open");
    expect(rows.inert).toBe(false);
  });

  it("leaves a click on an action to the action", async () => {
    const { root, open } = section("Contacts");
    click(root.querySelector("button.action")!);
    await nextTick();
    expect(open.value).toBe(true);
  });

  it("draws only its rows without a label", () => {
    const { root } = section();
    expect(root.querySelector("[data-slot=header]")).toBeNull();
    expect(root.querySelector(".row")).not.toBeNull();
  });
});
