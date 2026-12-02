// The floating writer as an app mounts it: the record's subject, the host's hooks, templates,
// schedule send, and a second record's open.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, defineComponent, h, nextTick, type App } from "vue";
import { setConfig } from "frappe-ui";

const { call, toast, upload } = vi.hoisted(() => ({
  call: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn() },
  upload: vi.fn(),
}));
vi.mock("frappe-ui", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  call,
  toast,
  upload,
}));
vi.mock("../../../../composables/useDoctypeMeta", async () => {
  const { computed } = await import("vue");
  return {
    useDoctypeMeta: () => ({
      meta: computed(() => ({ name: "Lead", title_field: "lead_name" })),
      error: computed(() => null),
    }),
  };
});
// Every item drawn as a button, so a test picks one without opening a menu.
vi.mock("../../../ActionMenu/ActionMenu.vue", () => ({
  default: defineComponent({
    props: { groups: Array, title: String },
    setup(props: any, { slots }) {
      return () =>
        h("div", { "data-menu": props.title }, [
          slots.default?.(),
          ...props.groups.flatMap((group: any) =>
            group.items.map((item: any) =>
              h(
                "button",
                { "data-menu-item": item.label, onClick: item.onClick },
                item.label
              )
            )
          ),
        ]);
    },
  }),
}));

import EmailComposerHost from "../EmailComposerHost.vue";
import {
  clearEmailDraft,
  closeEmail,
  emailWriterState,
  openEmailAway,
  readEmailDraft,
  saveEmailDraft,
} from "../emailStore";
import { resetEmailTemplates } from "../emailTemplates";

const MAKE = "frappe.core.doctype.communication.email.make";
const DOCS: Record<string, Record<string, any>> = {
  "L-1": {
    doctype: "Lead",
    name: "L-1",
    lead_name: "Ada Lovelace",
    company: "Analytical",
  },
  "L-2": {
    doctype: "Lead",
    name: "L-2",
    lead_name: "Grace Hopper",
    company: "Navy",
  },
};
const TEMPLATES = [
  { name: "Follow up", subject: "Following up", response: "<p>Hi</p>" },
];

let app: App | undefined;
/** The Files the server holds; null fails the read. */
let files: { name: string }[] | null = [{ name: "FILE-1" }];

beforeEach(() => {
  vi.clearAllMocks();
  resetEmailTemplates();
  setConfig("systemTimezone", "UTC");
  files = [{ name: "FILE-1" }];
  call.mockImplementation(async (method: string, args: Record<string, any>) => {
    if (method === "frappe.client.get") return DOCS[args.name];
    if (method === "frappe.client.get_list" && args.doctype === "File") {
      if (!files) throw new Error("down");
      return files;
    }
    if (method === "frappe.client.get_list") return TEMPLATES;
    if (method.endsWith("get_email_template"))
      return {
        subject: `Hello ${args.doc.lead_name}`,
        message: "<p>Templated body</p>",
      };
    if (method === MAKE) return { name: "COMM-1" };
    return [];
  });
});
afterEach(() => {
  setConfig("systemTimezone", null);
  app?.unmount();
  app = undefined;
  closeEmail();
  for (const name of ["L-1", "L-2"]) clearEmailDraft("Lead", name);
  document.body.innerHTML = "";
});

async function mount(props: Record<string, unknown> = {}) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({ render: () => h(EmailComposerHost, props) });
  app.mount(host);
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
const subjectInput = () =>
  find("[data-email-subject]") as HTMLInputElement | null;
const makeArgs = () => call.mock.calls.find(([method]) => method === MAKE)?.[1];
const UPLOADED = {
  name: "FILE-1",
  file_name: "deck.pdf",
  file_url: "/private/files/deck.pdf",
};

/** Picks a file in the writer's Attach input; the upload ends when the returned function is called. */
function pickFile() {
  let finish!: () => void;
  upload.mockReturnValueOnce(
    new Promise((resolve) => (finish = () => resolve(UPLOADED)))
  );
  const input = find('[data-email-writer] input[type="file"]') as HTMLInputElement;
  Object.defineProperty(input, "files", {
    value: [new File(["x"], "deck.pdf")],
    configurable: true,
  });
  input.dispatchEvent(new Event("change"));
  return finish;
}

const buttonNamed = (text: string) =>
  [...document.body.querySelectorAll("button")].find(
    (button) => button.textContent?.trim() === text
  )!;

describe("EmailComposerHost", () => {
  it("draws nothing until a record is opened", async () => {
    await mount();
    expect(find("[data-email-window]")).toBeNull();
  });

  it("floats the writer on the record, addressed to the value, titled by its title field", async () => {
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(find("[data-email-window-title]")?.textContent?.trim()).toBe(
      "Email · Ada Lovelace"
    );
    expect(find("[data-email-writer]")?.textContent).toContain(
      "ada@example.com"
    );
    expect(readEmailDraft("Lead", "L-1").to).toEqual(["ada@example.com"]);
  });

  it("starts the subject with the app's subject hook, given the record's doc", async () => {
    const subject = vi.fn(
      (_doctype: string, doc: Record<string, any>) => `Deal: ${doc.company}`
    );
    await mount({ subject });
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(subject).toHaveBeenCalledWith("Lead", DOCS["L-1"]);
    expect(subjectInput()?.value).toBe("Deal: Analytical");
  });

  it("falls back to the record's title when the hook returns an empty subject", async () => {
    await mount({ subject: () => "" });
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(subjectInput()?.value).toBe("Ada Lovelace");
  });

  it("starts the subject with the record's title without a hook", async () => {
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(subjectInput()?.value).toBe("Ada Lovelace");
  });

  it("shows Open record only with openRecord, and calls it with the record", async () => {
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(find("[data-email-open-record]")).toBeNull();
    closeEmail();
    app!.unmount();

    const openRecord = vi.fn();
    await mount({ openRecord });
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    find("[data-email-open-record]")!.click();
    expect(openRecord).toHaveBeenCalledWith("Lead", "L-1");
  });

  it("minimizes to a pill showing the draft, which reopens it or closes it", async () => {
    saveEmailDraft("Lead", "L-1", {
      to: ["ada@example.com"],
      content: "<p>Half written.</p><p>More</p>",
    });
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    find("[data-email-minimize]")!.click();
    await settle();
    expect(find("[data-email-window]")?.classList.contains("hidden")).toBe(
      true
    );
    expect(find("[data-email-pill]")?.textContent).toContain("Half written...");

    find("[data-email-pill] button")!.click();
    await settle();
    expect(find("[data-email-window]")?.classList.contains("hidden")).toBe(
      false
    );

    find("[data-email-minimize]")!.click();
    await settle();
    find("[data-email-pill-close]")!.click();
    await settle();
    expect(find("[data-email-window]")).toBeNull();
    expect(readEmailDraft("Lead", "L-1").content).toBe(
      "<p>Half written.</p><p>More</p>"
    );
  });

  it("offers Reply to the record on the pill of an untouched writer", async () => {
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    find("[data-email-minimize]")!.click();
    await settle();
    expect(find("[data-email-pill]")?.textContent).toContain(
      "Reply to Ada Lovelace"
    );
  });

  it("offers Reply on the pill when the body is only the signature, as the editor redrew it", async () => {
    saveEmailDraft("Lead", "L-1", {
      to: ["ada@example.com"],
      content: '<p>-- Ann</p><p class="signature"></p>',
    });
    await mount({ signature: () => "<p>-- Ann</p>" });
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    find("[data-email-minimize]")!.click();
    await settle();
    expect(find("[data-email-pill]")?.textContent).toContain(
      "Reply to Ada Lovelace"
    );
  });

  it("closes on Discard and drops the draft", async () => {
    saveEmailDraft("Lead", "L-1", {
      to: ["ada@example.com"],
      content: "<p>Hello</p>",
    });
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    find("[data-email-discard]")!.click();
    await settle();
    expect(find("[data-email-window]")).toBeNull();
    expect(emailWriterState.open).toBe(false);
    expect(readEmailDraft("Lead", "L-1").content).toBe("");
  });

  it("brings a minimized writer back up on another open of its record", async () => {
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    find("[data-email-minimize]")!.click();
    await settle();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(find("[data-email-window]")?.classList.contains("hidden")).toBe(
      false
    );
    expect(find("[data-email-pill]")).toBeNull();
  });

  it("fills the subject and body from a template rendered for the record", async () => {
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    find("[data-email-templates]")!.click();
    await settle();
    find("[data-email-template]")!.click();
    await settle();

    const render = call.mock.calls.find(([method]) =>
      method.endsWith("get_email_template")
    )!;
    expect(render[1]).toMatchObject({
      template_name: "Follow up",
      doc: { ...DOCS["L-1"], doc: DOCS["L-1"] },
    });
    expect(subjectInput()?.value).toBe("Hello Ada Lovelace");
    expect(readEmailDraft("Lead", "L-1").content).toBe("<p>Templated body</p>");
  });

  it("lists templates for the doctype or for none, only when asked", async () => {
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    const lists = () =>
      call.mock.calls.filter(([method]) => method === "frappe.client.get_list");
    expect(lists()).toHaveLength(0);
    find("[data-email-templates]")!.click();
    await settle();
    expect(lists()[0][1]).toMatchObject({
      doctype: "Email Template",
      or_filters: [
        ["reference_doctype", "=", "Lead"],
        ["reference_doctype", "is", "not set"],
      ],
    });
  });

  it("shows the last list at once and reads it again on each open", async () => {
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    find("[data-email-templates]")!.click();
    await settle();
    document.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape" }));
    await settle();

    let answer!: (list: unknown) => void;
    call.mockImplementationOnce(
      () => new Promise((resolve) => (answer = resolve))
    );
    find("[data-email-templates]")!.click();
    await settle();
    const names = () =>
      [...document.body.querySelectorAll("[data-email-template]")].map(
        (card) => card.querySelector("span")?.textContent?.trim()
      );
    expect(names()).toEqual(["Follow up"]);

    answer([...TEMPLATES, { name: "New one", response: "<p>Hey</p>" }]);
    await settle();
    expect(names()).toEqual(["Follow up", "New one"]);
    expect(
      call.mock.calls.filter(([method]) => method === "frappe.client.get_list")
    ).toHaveLength(2);
  });

  it("sends, closes, and hands the host the sent email and a View action", async () => {
    const onSent = vi.fn();
    const viewSent = vi.fn();
    saveEmailDraft("Lead", "L-1", {
      to: ["ada@example.com"],
      content: "<p>Hello</p>",
    });
    await mount({ onSent, viewSent });
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    find("[data-email-send]")!.click();
    await settle();

    expect(makeArgs()).toMatchObject({
      doctype: "Lead",
      name: "L-1",
      recipients: "ada@example.com",
      subject: "Ada Lovelace",
      send_after: undefined,
    });
    expect(find("[data-email-window]")).toBeNull();
    expect(onSent).toHaveBeenCalledWith({
      doctype: "Lead",
      name: "L-1",
      communication: "COMM-1",
      sendAfter: undefined,
    });
    toast.success.mock.lastCall![1].action.onClick();
    expect(viewSent).toHaveBeenCalledWith("Lead", "L-1");
  });

  it("schedules a send at a slot, on the site's clock", async () => {
    saveEmailDraft("Lead", "L-1", {
      to: ["ada@example.com"],
      content: "<p>Hello</p>",
    });
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    find(
      '[data-menu="Schedule send"] [data-menu-item]:not([data-menu-item^="Custom"])'
    )!.click();
    await settle();
    expect(makeArgs()).toBeUndefined();
    expect(document.body.textContent).toContain("Schedule email?");
    buttonNamed("Schedule").click();
    await settle();

    expect(makeArgs()?.send_after).toMatch(
      /^\d{4}-\d\d-\d\d (09|13|18):00:00$/
    );
    expect(toast.success.mock.lastCall![0]).toMatch(/^Email scheduled for /);
  });

  it("offers no schedule send without the site's time zone", async () => {
    setConfig("systemTimezone", null);
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(find("[data-email-send]")).not.toBeNull();
    expect(find("[data-schedule-send]")).toBeNull();
  });

  it("holds Send and schedule send while a file uploads", async () => {
    saveEmailDraft("Lead", "L-1", {
      to: ["ada@example.com"],
      content: "<p>Hello</p>",
    });
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    const finish = pickFile();
    await settle();

    expect(upload).toHaveBeenCalledWith(
      expect.any(File),
      expect.objectContaining({ private: true, doctype: "Lead", docname: "L-1" })
    );
    expect(find("[data-email-send]")).toHaveProperty("disabled", true);
    expect(find("[data-schedule-send]")).toHaveProperty("disabled", true);
    find("[data-email-writer]")!.dispatchEvent(
      new KeyboardEvent("keydown", { key: "Enter", ctrlKey: true, bubbles: true })
    );
    await settle();
    expect(makeArgs()).toBeUndefined();

    finish();
    await settle();
    expect(find("[data-email-attachment]")?.textContent).toContain("deck.pdf");
    find("[data-email-send]")!.click();
    await settle();
    expect(makeArgs()?.attachments).toEqual(["FILE-1"]);
  });

  describe("an attachment's File", () => {
    const deleted = () =>
      call.mock.calls
        .filter(([method]) => method === "frappe.client.delete")
        .map(([, args]) => args);
    const ATTACHED = {
      to: ["ada@example.com"],
      content: "<p>Hello</p>",
      attachments: [{ ...UPLOADED, file_type: "" }],
    };

    async function openAttached() {
      saveEmailDraft("Lead", "L-1", ATTACHED);
      await mount();
      openEmailAway("Lead", "L-1", "ada@example.com");
      await settle();
    }

    it("is deleted when its chip is removed", async () => {
      await openAttached();
      find("[data-email-attachment] .lucide-x")!.click();
      await settle();
      expect(find("[data-email-attachment]")).toBeNull();
      expect(deleted()).toEqual([{ doctype: "File", name: "FILE-1" }]);
    });

    it("is deleted on Discard", async () => {
      await openAttached();
      find("[data-email-discard]")!.click();
      await settle();
      expect(deleted()).toEqual([{ doctype: "File", name: "FILE-1" }]);
    });

    it("is deleted when it lands after a Discard", async () => {
      saveEmailDraft("Lead", "L-1", { ...ATTACHED, attachments: [] });
      await mount();
      openEmailAway("Lead", "L-1", "ada@example.com");
      await settle();
      const finish = pickFile();
      find("[data-email-discard]")!.click();
      await settle();
      finish();
      await settle();
      expect(deleted()).toEqual([{ doctype: "File", name: "FILE-1" }]);
      expect(readEmailDraft("Lead", "L-1").attachments).toEqual([]);
    });

    it("leaves a saved draft when it was deleted, read in one request", async () => {
      files = [{ name: "FILE-2" }];
      const kept = { ...UPLOADED, name: "FILE-2", file_name: "notes.pdf" };
      saveEmailDraft("Lead", "L-1", {
        ...ATTACHED,
        attachments: [...ATTACHED.attachments, kept],
      });
      await mount();
      openEmailAway("Lead", "L-1", "ada@example.com");
      await settle();
      const reads = call.mock.calls.filter(
        ([method, args]) =>
          method === "frappe.client.get_list" && args.doctype === "File"
      );
      expect(reads).toHaveLength(1);
      expect(reads[0][1].filters).toEqual({
        name: ["in", ["FILE-1", "FILE-2"]],
      });
      expect(
        [...document.querySelectorAll("[data-email-attachment]")].map((chip) =>
          chip.textContent?.trim()
        )
      ).toEqual(["notes.pdf"]);
      expect(
        readEmailDraft("Lead", "L-1").attachments.map((file) => file.name)
      ).toEqual(["FILE-2"]);
    });

    it("stays when the read fails", async () => {
      files = null;
      await openAttached();
      expect(find("[data-email-attachment]")?.textContent).toContain(
        "deck.pdf"
      );
    });

    it("is not read for a draft without attachments", async () => {
      saveEmailDraft("Lead", "L-1", { ...ATTACHED, attachments: [] });
      await mount();
      openEmailAway("Lead", "L-1", "ada@example.com");
      await settle();
      expect(call.mock.calls.some(([, args]) => args?.doctype === "File")).toBe(
        false
      );
    });

    it("stays on send, minimize and a switch to another record", async () => {
      await openAttached();
      find("[data-email-minimize]")!.click();
      await settle();
      openEmailAway("Lead", "L-2", "grace@example.com");
      await settle();
      openEmailAway("Lead", "L-1", "ada@example.com");
      await settle();
      find("[data-email-send]")!.click();
      await settle();
      expect(makeArgs()?.attachments).toEqual(["FILE-1"]);
      expect(deleted()).toEqual([]);
    });
  });

  it("does not send or schedule without a body of its own or a recipient", async () => {
    const signature = () => "<p>-- Ann</p>";
    saveEmailDraft("Lead", "L-2", { content: "<p>Hello</p>" });
    await mount({ signature });
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(find("[data-email-send]")).toHaveProperty("disabled", true);
    expect(find("[data-schedule-send]")).toHaveProperty("disabled", true);
    expect(find("[data-email-writer]")?.textContent).toContain("-- Ann");

    openEmailAway("Lead", "L-2", "");
    await settle();
    expect(find("[data-email-send]")).toHaveProperty("disabled", true);
  });

  it("switches to another record without asking, keeping the first one's draft", async () => {
    saveEmailDraft("Lead", "L-1", {
      to: ["ada@example.com"],
      content: "<p>Half written</p>",
    });
    await mount();
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    openEmailAway("Lead", "L-2", "grace@example.com");
    await settle();

    expect(emailWriterState.name).toBe("L-2");
    expect(find("[data-email-window-title]")?.textContent?.trim()).toBe(
      "Email · Grace Hopper"
    );
    expect(find("[data-email-writer]")?.textContent).toContain(
      "grace@example.com"
    );
    expect(readEmailDraft("Lead", "L-1").content).toBe("<p>Half written</p>");

    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(find("[data-email-writer]")?.textContent).toContain("Half written");
  });

  it("offers a From row from the host's senders, the user's own picked", async () => {
    document.cookie = "user_id=sales@example.com";
    const senders = vi.fn(async () => [
      { email: "support@example.com", label: "Support" },
      { email: "sales@example.com", label: "Sales" },
    ]);
    saveEmailDraft("Lead", "L-1", {
      to: ["ada@example.com"],
      content: "<p>Hello</p>",
    });
    await mount({ senders });
    openEmailAway("Lead", "L-1", "ada@example.com");
    await settle();
    expect(find("[data-email-from]")?.textContent).toContain("Sales");
    find("[data-email-send]")!.click();
    await settle();
    expect(makeArgs()?.sender).toBe("sales@example.com");
  });
});
