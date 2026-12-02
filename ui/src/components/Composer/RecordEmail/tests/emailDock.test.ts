// A record page's dock: openEmail docks the writer in it, the writer pops out and back as the same
// writer with the same draft, and the page closing closes a docked writer.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, ref, type App } from "vue";

const { call, phone } = vi.hoisted(() => ({
  call: vi.fn(),
  phone: { value: false },
}));
vi.mock("frappe-ui", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  call,
}));
vi.mock("../../../../composables/usePhone", async () => {
  const { ref } = await import("vue");
  const isPhone = ref(false);
  return {
    usePhone: () => {
      isPhone.value = phone.value;
      return isPhone;
    },
  };
});
vi.mock("../../../../composables/useDoctypeMeta", async () => {
  const { computed } = await import("vue");
  return {
    useDoctypeMeta: () => ({
      meta: computed(() => ({ name: "Lead", title_field: "lead_name" })),
      error: computed(() => null),
    }),
  };
});

import EmailComposerHost from "../EmailComposerHost.vue";
import RecordEmailDock from "../RecordEmailDock.vue";
import {
  clearEmailDraft,
  closeEmail,
  emailWriterState,
  hasEmailDraft,
  openEmail,
  openEmailAway,
  saveEmailDraft,
} from "../emailStore";

const DOCS: Record<string, Record<string, any>> = {
  "L-1": { doctype: "Lead", name: "L-1", lead_name: "Ada Lovelace" },
  "L-2": { doctype: "Lead", name: "L-2", lead_name: "Grace Hopper" },
};

let app: App | undefined;
/** The record whose page is on screen, or "" for none. */
const page = ref("L-1");

beforeEach(() => {
  call.mockImplementation(async (method: string, args: Record<string, any>) =>
    method === "frappe.client.get" ? DOCS[args.name] : []
  );
});
afterEach(() => {
  app?.unmount();
  app = undefined;
  closeEmail();
  phone.value = false;
  page.value = "L-1";
  for (const name of ["L-1", "L-2"]) clearEmailDraft("Lead", name);
  document.body.innerHTML = "";
});

async function mount(props: Record<string, unknown> = {}) {
  const root = document.createElement("div");
  document.body.appendChild(root);
  app = createApp({
    render: () => [
      page.value
        ? h("main", { "data-page": page.value }, [
            h(RecordEmailDock, { doctype: "Lead", name: page.value }),
          ])
        : null,
      h(EmailComposerHost, props),
    ],
  });
  app.mount(root);
  await settle();
}

async function settle() {
  for (let i = 0; i < 6; i++) {
    await Promise.resolve();
    await nextTick();
  }
  await new Promise((resolve) => setTimeout(resolve, 0));
  await nextTick();
}

const find = (selector: string) =>
  document.body.querySelector<HTMLElement>(selector);
const inDock = (selector: string) => find(`[data-email-dock] ${selector}`);
const windowState = () => find("[data-email-window]")?.dataset.state;

describe("RecordEmailDock", () => {
  it("docks openEmail's writer in the record's page, with Pop out and no Open record", async () => {
    await mount({ openRecord: vi.fn() });
    openEmail("Lead", "L-1");
    await settle();
    expect(inDock("[data-email-window]")).not.toBeNull();
    expect(windowState()).toBe("docked");
    expect(document.querySelectorAll("[data-email-window]")).toHaveLength(1);
    expect(find("[data-email-pop-out]")).not.toBeNull();
    expect(find("[data-email-dock-button]")).toBeNull();
    expect(find("[data-email-open-record]")).toBeNull();
  });

  it("floats openEmailAway's writer, with Dock while the record's page is on screen", async () => {
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(inDock("[data-email-window]")).toBeNull();
    expect(windowState()).toBe("floating");
    expect(find("[data-email-dock-button]")).not.toBeNull();
    expect(find("[data-email-pop-out]")).toBeNull();
  });

  it("floats on a record whose page is not on screen, with no Dock but Open record", async () => {
    await mount({ openRecord: vi.fn() });
    openEmail("Lead", "L-2");
    await settle();
    expect(windowState()).toBe("floating");
    expect(find("[data-email-dock-button]")).toBeNull();
    expect(find("[data-email-open-record]")).not.toBeNull();
  });

  it("pops out and docks back as the same writer, so the draft and the cursor stay", async () => {
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    const writer = find("[data-email-writer]");
    const subject = find("[data-email-subject]") as HTMLInputElement;
    subject.value = "Still typing";
    subject.dispatchEvent(new Event("input"));

    find("[data-email-pop-out]")!.click();
    await settle();
    expect(windowState()).toBe("floating");
    expect(inDock("[data-email-window]")).toBeNull();
    expect(find("[data-email-writer]")).toBe(writer);

    find("[data-email-dock-button]")!.click();
    await settle();
    expect(windowState()).toBe("docked");
    expect(inDock("[data-email-writer]")).toBe(writer);
    expect((find("[data-email-subject]") as HTMLInputElement).value).toBe(
      "Still typing"
    );
  });

  it("keeps the keyboard on the button that moves the writer back", async () => {
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    find("[data-email-pop-out]")!.focus();
    find("[data-email-pop-out]")!.click();
    await settle();
    expect(document.activeElement).toBe(find("[data-email-dock-button]"));

    find("[data-email-dock-button]")!.click();
    await settle();
    expect(document.activeElement).toBe(find("[data-email-pop-out]"));
  });

  it("keeps a popped-out writer floating on another openEmail of its record", async () => {
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    find("[data-email-pop-out]")!.click();
    await settle();
    openEmail("Lead", "L-1", { to: "ada@example.com" });
    await settle();
    expect(windowState()).toBe("floating");
  });

  it("minimizes a docked writer to a pill in the dock", async () => {
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    find("[data-email-minimize]")!.click();
    await settle();
    expect(find("[data-email-window]")?.classList.contains("hidden")).toBe(
      true
    );
    const pill = inDock("[data-email-pill]");
    expect(pill?.textContent).toContain("Reply to Ada Lovelace");
    expect(pill?.className).not.toContain("fixed");
  });

  it("closes a docked writer with its page and keeps the draft", async () => {
    saveEmailDraft("Lead", "L-1", { content: "<p>Half written</p>" });
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    page.value = "";
    await settle();
    expect(emailWriterState.open).toBe(false);
    expect(find("[data-email-window]")).toBeNull();
    expect(hasEmailDraft("Lead", "L-1")).toBe(true);
  });

  it("keeps a popped-out writer open when its page closes", async () => {
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    find("[data-email-pop-out]")!.click();
    await settle();
    page.value = "";
    await settle();
    expect(windowState()).toBe("floating");
    expect(find("[data-email-dock-button]")).toBeNull();
  });

  it("leaves the dock alone on a phone, where the writer is a BottomSheet", async () => {
    phone.value = true;
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    expect(inDock("[data-email-window]")).toBeNull();
    expect(find("[data-email-window]")).not.toBeNull();
    expect(find("[data-email-dock-button]")).toBeNull();
  });
});

describe("the docked writer's grip", () => {
  const body = () => find("[data-email-body]")!;
  const grip = () => find("[data-email-resize]")!;
  const pointer = (type: string, clientY: number) =>
    grip().dispatchEvent(new MouseEvent(type, { clientY, bubbles: true }));

  beforeEach(() => (document.cookie = "user_id=ada@example.com"));
  afterEach(() => {
    document.cookie = "user_id=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
    localStorage.clear();
  });

  it("shows only while docked, with a label for assistive tech", async () => {
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    expect(grip().getAttribute("aria-label")).toBe("Resize editor");
    expect(body().style.height).toBe("");

    find("[data-email-pop-out]")!.click();
    await settle();
    expect(find("[data-email-resize]")).toBeNull();
  });

  it("makes the body taller dragged up and shorter dragged down, within 112px and 60% of the window", async () => {
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    pointer("pointerdown", 500);
    pointer("pointermove", 300);
    await settle();
    expect(body().style.height).toBe("200px");

    pointer("pointermove", 700);
    await settle();
    expect(body().style.height).toBe("112px");

    pointer("pointermove", -2000);
    pointer("pointerup", -2000);
    await settle();
    expect(body().style.height).toBe(
      `${Math.round(window.innerHeight * 0.6)}px`
    );
  });

  it("steps the height with the up and down arrows", async () => {
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    pointer("pointerdown", 500);
    pointer("pointermove", 300);
    pointer("pointerup", 300);
    await settle();
    grip().dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowUp" }));
    await settle();
    expect(body().style.height).toBe("216px");
    grip().dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown" }));
    await settle();
    grip().dispatchEvent(new KeyboardEvent("keydown", { key: "ArrowDown" }));
    await settle();
    expect(body().style.height).toBe("184px");
  });

  it("keeps the height for the user's next open, and leaves a floating writer alone", async () => {
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    pointer("pointerdown", 500);
    pointer("pointermove", 260);
    pointer("pointerup", 260);
    await settle();
    closeEmail();
    await settle();

    openEmail("Lead", "L-1");
    await settle();
    expect(body().style.height).toBe("240px");
    find("[data-email-pop-out]")!.click();
    await settle();
    expect(body().style.height).toBe("");
  });

  it("stores nothing in the browser without a signed-in user", async () => {
    document.cookie = "user_id=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    pointer("pointerdown", 500);
    pointer("pointermove", 260);
    pointer("pointerup", 260);
    await settle();
    expect(body().style.height).toBe("240px");
    expect(localStorage.length).toBe(0);
  });
});

describe("hasEmailDraft", () => {
  it("is true only while the record holds an unsent email with a body of its own", () => {
    expect(hasEmailDraft("Lead", "L-1")).toBe(false);
    saveEmailDraft("Lead", "L-1", { content: "<p>Hi</p>" });
    expect(hasEmailDraft("Lead", "L-1")).toBe(true);
    clearEmailDraft("Lead", "L-1");
    expect(hasEmailDraft("Lead", "L-1")).toBe(false);
  });

  it("leaves out To, the subject and a .signature, and counts an attachment", () => {
    saveEmailDraft("Lead", "L-1", {
      to: ["ada@example.com"],
      subject: "Hi",
      content: '<p></p><p class="signature">-- Ann</p>',
    });
    expect(hasEmailDraft("Lead", "L-1")).toBe(false);
    saveEmailDraft("Lead", "L-1", {
      attachments: [
        {
          name: "F-1",
          file_name: "a.pdf",
          file_url: "/f/a.pdf",
          file_type: "PDF",
        },
      ],
    });
    expect(hasEmailDraft("Lead", "L-1")).toBe(true);
  });
});

describe("the minimized pill", () => {
  it("sits over the page's bottom bar by the --email-pill-bottom CSS variable", async () => {
    page.value = "";
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    find("[data-email-minimize]")!.click();
    await settle();
    expect(find("[data-email-pill]")?.className).toContain(
      "bottom-[var(--email-pill-bottom,1.5rem)]"
    );
  });
});
