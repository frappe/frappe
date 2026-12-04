// A record page's dock: openEmail docks the writer in it, the writer pops out and back as the same
// writer with the same draft, and the page closing closes a docked writer.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  createApp,
  defineComponent,
  h,
  nextTick,
  onMounted,
  ref,
  type App,
} from "vue";

const { call, upload, phone } = vi.hoisted(() => ({
  call: vi.fn(),
  upload: vi.fn(),
  phone: { value: false },
}));
vi.mock("frappe-ui", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  call,
  upload,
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

import { FloatingWindow } from "frappe-ui/experimental";
import EmailComposerHost from "../EmailComposerHost.vue";
import RecordEmailDock from "../RecordEmailDock.vue";
import {
  clearEmailDraft,
  closeEmail,
  emailWriterState,
  hasEmailDraft,
  loadEmailSignature,
  openEmail,
  openEmailAway,
  readEmailDraft,
  saveEmailDraft,
} from "../emailStore";
import { flushEmailDrafts } from "../emailDraftMemory";

const DOCS: Record<string, Record<string, any>> = {
  "L-1": { doctype: "Lead", name: "L-1", lead_name: "Ada Lovelace" },
  "L-2": { doctype: "Lead", name: "L-2", lead_name: "Grace Hopper" },
};

let app: App | undefined;
/** The record whose page is on screen, or "" for none. */
const page = ref("L-1");
/** Bumped to draw the page again, as a router view keyed by the path does. */
const pageKey = ref(0);
/** How many docks the page has. */
const dockCount = ref(1);
/** Called by the page's own button in the docked pill. */
const addComment = vi.fn();

/** A record page with its docks, which may open the writer as it mounts. */
const RecordPage = defineComponent({
  props: { name: { type: String, required: true }, openOnMount: Boolean },
  setup(props) {
    onMounted(() => props.openOnMount && openEmail("Lead", props.name));
    return () =>
      h(
        "main",
        { "data-page": props.name },
        Array.from({ length: dockCount.value }, () =>
          h(
            RecordEmailDock,
            { doctype: "Lead", name: props.name },
            {
              "pill-actions": () =>
                h(
                  "button",
                  { "data-page-action": "", onClick: addComment },
                  "Add a comment"
                ),
            }
          )
        )
      );
  },
});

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
  pageKey.value = 0;
  dockCount.value = 1;
  addComment.mockReset();
  for (const name of ["L-1", "L-2"]) clearEmailDraft("Lead", name);
  // A save waits 500ms to write; write it now, so it cannot land in a later test's storage.
  flushEmailDrafts();
  localStorage.clear();
  document.cookie = "user_id=; expires=Thu, 01 Jan 1970 00:00:00 GMT";
  void loadEmailSignature();
  document.body.innerHTML = "";
});

async function mount(props: Record<string, unknown> = {}, openOnMount = false) {
  const root = document.createElement("div");
  document.body.appendChild(root);
  app = createApp({
    render: () => [
      page.value
        ? h(RecordPage, { key: pageKey.value, name: page.value, openOnMount })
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

  it("pops out and docks back as the same writer, so the draft, the selection and undo stay", async () => {
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    const writer = find("[data-email-writer]");
    const editor = (find(".ProseMirror") as any).editor;
    editor.commands.insertContent("Still typing");
    editor.commands.setTextSelection({ from: 2, to: 6 });
    const subject = find("[data-email-subject]") as HTMLInputElement;
    subject.value = "Still here";
    subject.dispatchEvent(new Event("input"));

    const expectKept = () => {
      expect((find(".ProseMirror") as any).editor).toBe(editor);
      expect(editor.isDestroyed).toBe(false);
      expect(editor.getText()).toBe("Still typing");
      expect(editor.state.selection).toMatchObject({ from: 2, to: 6 });
      expect(editor.can().undo()).toBe(true);
      expect((find("[data-email-subject]") as HTMLInputElement).value).toBe(
        "Still here"
      );
    };
    find("[data-email-pop-out]")!.click();
    await settle();
    expect(windowState()).toBe("floating");
    expect(inDock("[data-email-window]")).toBeNull();
    expect(find("[data-email-writer]")).toBe(writer);
    expectKept();

    find("[data-email-dock-button]")!.click();
    await settle();
    expect(windowState()).toBe("docked");
    expect(inDock("[data-email-writer]")).toBe(writer);
    expectKept();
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

  it("docks a writer the page opens as it mounts", async () => {
    await mount({}, true);
    expect(inDock("[data-email-window]")).not.toBeNull();
    expect(windowState()).toBe("docked");
  });

  it("stays docked when the page draws again for the same record", async () => {
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    const writer = find("[data-email-writer]");
    pageKey.value++;
    await settle();
    expect(emailWriterState.open).toBe(true);
    expect(inDock("[data-email-writer]")).toBe(writer);
  });

  it("moves to the record's other dock when one of two closes", async () => {
    dockCount.value = 2;
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    const [first, second] = document.querySelectorAll("[data-email-dock]");
    expect(second.querySelector("[data-email-window]")).not.toBeNull();
    dockCount.value = 1;
    await settle();
    expect(emailWriterState.open).toBe(true);
    expect(first.querySelector("[data-email-window]")).not.toBeNull();
  });

  it("pops out, rather than closes, when its page closes during an upload, so the file lands", async () => {
    let done!: (file: object) => void;
    upload.mockReturnValue(new Promise((resolve) => (done = resolve)));
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    const input = find("[data-email-writer] input[type=file]")!;
    const file = new File(["x"], "deck.pdf");
    Object.defineProperty(input, "files", { value: [file] });
    input.dispatchEvent(new Event("change"));
    page.value = "";
    await settle();
    expect(emailWriterState.open).toBe(true);
    expect(windowState()).toBe("floating");

    done({ name: "FILE-1", file_name: "deck.pdf", file_url: "/f/deck.pdf" });
    await settle();
    expect(readEmailDraft("Lead", "L-1").attachments).toMatchObject([
      { name: "FILE-1" },
    ]);
  });

  it("stays open on a phone when its page closes, as a BottomSheet or its pill", async () => {
    phone.value = true;
    await mount();
    openEmail("Lead", "L-1");
    await settle();
    page.value = "";
    await settle();
    expect(emailWriterState.open).toBe(true);
    expect(find("[data-email-window]")).not.toBeNull();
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

describe("another FloatingWindow", () => {
  const otherMode = ref("docked");

  async function mountWithOther() {
    page.value = "";
    const root = document.createElement("div");
    document.body.appendChild(root);
    app = createApp({
      render: () => [
        h(FloatingWindow, {
          mode: otherMode.value,
          "onUpdate:mode": (mode: string) => (otherMode.value = mode),
        }),
        h(EmailComposerHost),
      ],
    });
    app.mount(root);
    await settle();
  }

  afterEach(() => (otherMode.value = "docked"));

  it("pops out over the floating writer, which minimizes to its pill", async () => {
    await mountWithOther();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    otherMode.value = "floating";
    await settle();
    expect(otherMode.value).toBe("floating");
    expect(find("[data-email-pill]")).not.toBeNull();

    find("[data-email-pill] button")!.click();
    await settle();
    expect(windowState()).toBe("floating");
    expect(otherMode.value).toBe("docked");
  });

  it("pops out while the writer is minimized, and the writer stays minimized", async () => {
    await mountWithOther();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    find("[data-email-minimize]")!.click();
    await settle();
    otherMode.value = "floating";
    await settle();
    expect(otherMode.value).toBe("floating");
    expect(find("[data-email-pill]")).not.toBeNull();
  });

  it("does not decide where the writer opens by the mode the window stored", async () => {
    document.cookie = "user_id=ada@example.com";
    localStorage.setItem(
      "framework-ui-email-window-ada@example.com",
      JSON.stringify({
        mode: "docked",
        rect: { x: 10, y: 10, width: 460, height: 520 },
      })
    );
    await mountWithOther();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(windowState()).toBe("floating");
    expect(find("[data-email-pill]")).toBeNull();
  });
});

describe("the docked writer's grip", () => {
  const body = () => find("[data-email-body]")!;
  const grip = () => find("[data-email-resize]")!;
  const pointer = (type: string, clientY: number) =>
    grip().dispatchEvent(new MouseEvent(type, { clientY, bubbles: true }));

  beforeEach(() => (document.cookie = "user_id=ada@example.com"));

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

describe("the dock's pill-actions slot", () => {
  async function minimize() {
    await settle();
    find("[data-email-minimize]")!.click();
    await settle();
  }

  it("puts the page's own buttons in the docked pill, before Close", async () => {
    await mount();
    openEmail("Lead", "L-1");
    await minimize();
    const action = inDock("[data-email-pill] [data-page-action]");
    expect(action?.nextElementSibling?.matches("[data-email-pill-close]")).toBe(
      true
    );
    action!.click();
    expect(addComment).toHaveBeenCalledOnce();
  });

  it("leaves them out of a floating writer's pill and off the open writer", async () => {
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(find("[data-page-action]")).toBeNull();
    await minimize();
    expect(find("[data-email-pill]")).not.toBeNull();
    expect(find("[data-page-action]")).toBeNull();
  });

  it("leaves them out on a phone", async () => {
    phone.value = true;
    await mount();
    openEmail("Lead", "L-1");
    await minimize();
    expect(find("[data-email-pill]")).not.toBeNull();
    expect(find("[data-page-action]")).toBeNull();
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

  it("leaves out To, the subject and the host's signature, and counts an attachment", async () => {
    await mount({ signature: () => '<div class="signature">-- Ann</div>' });
    saveEmailDraft("Lead", "L-1", {
      to: ["ada@example.com"],
      subject: "Hi",
      content: "<p></p><p>-- Ann</p>",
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
