// The host's optional writer hooks: unsubscribed recipients, telemetry and creating a template.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, type App } from "vue";

const { call } = vi.hoisted(() => ({ call: vi.fn() }));
vi.mock("frappe-ui", async (importOriginal) => ({
  ...((await importOriginal()) as object),
  call,
  toast: { success: vi.fn(), error: vi.fn() },
}));
const { capture } = vi.hoisted(() => ({ capture: vi.fn() }));
vi.mock("../../../../telemetry", () => ({ useTelemetry: () => ({ capture }) }));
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
import {
  clearEmailDraft,
  closeEmail,
  openEmailAway,
  openEmailTemplates,
  saveEmailDraft,
} from "../emailStore";
import { resetEmailTemplates } from "../emailTemplates";

const DOC = { doctype: "Lead", name: "L-1", lead_name: "Ada Lovelace" };
const TEMPLATES = [{ name: "Follow up", subject: "Hi", response: "<p>Hi</p>" }];

let app: App | undefined;

beforeEach(() => {
  vi.clearAllMocks();
  resetEmailTemplates();
  call.mockImplementation(async (method: string) => {
    if (method === "frappe.client.get") return DOC;
    if (method === "frappe.client.get_list") return TEMPLATES;
    if (method.endsWith("get_email_template"))
      return { subject: "Hello", message: "<p>Templated</p>" };
    return [];
  });
});
afterEach(() => {
  app?.unmount();
  app = undefined;
  closeEmail();
  clearEmailDraft("Lead", "L-1");
  document.body.innerHTML = "";
});

async function mount(props: Record<string, unknown> = {}, slots = {}) {
  const root = document.createElement("div");
  document.body.appendChild(root);
  app = createApp({ render: () => h(EmailComposerHost, props, slots) });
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

/** Opens the writer on L-1 with a body and the given recipients, ready to send but for them. */
async function openWith(draft: { to?: string[]; cc?: string[] }) {
  saveEmailDraft("Lead", "L-1", { ...draft, content: "<p>Hello</p>" });
  openEmailAway("Lead", "L-1", []);
  await settle();
}

describe("unsubscribed", () => {
  it("names the opted-out recipients and holds Send", async () => {
    const unsubscribed = vi.fn(
      async (_d: string, _n: string, emails: string[]) =>
        emails.filter((email) => email.startsWith("gone"))
    );
    await mount({ unsubscribed });
    await openWith({ to: ["ada@example.com", "gone@example.com"] });
    expect(unsubscribed).toHaveBeenCalledWith("Lead", "L-1", [
      "ada@example.com",
      "gone@example.com",
    ]);
    expect(find("[data-email-unsubscribed]")?.textContent).toContain(
      "gone@example.com unsubscribed from emails for this record, so this address won't receive this email."
    );
    expect(find("[data-email-send]")).toHaveProperty("disabled", true);
  });

  it("shows a hidden Cc row an opted-out address sits in", async () => {
    let answer!: (emails: string[]) => void;
    await mount({
      unsubscribed: () =>
        new Promise<string[]>((resolve) => (answer = resolve)),
    });
    await openWith({ to: ["ada@example.com"], cc: ["gone@example.com"] });
    const labels = () =>
      [...document.querySelectorAll("[data-email-writer] span.leading-8")].map(
        (span) => span.textContent?.trim()
      );
    [...document.querySelectorAll("button")]
      .find((button) => button.textContent?.trim() === "Cc")!
      .click();
    await settle();
    expect(labels()).not.toContain("Cc");

    answer(["gone@example.com"]);
    await settle();
    expect(labels()).toContain("Cc");
  });

  it("lets the email go when none opted out, or when the read fails", async () => {
    await mount({ unsubscribed: () => [] });
    await openWith({ to: ["ada@example.com"] });
    expect(find("[data-email-unsubscribed]")).toBeNull();
    expect(find("[data-email-send]")).toHaveProperty("disabled", false);
    app!.unmount();
    closeEmail();

    await mount({ unsubscribed: () => Promise.reject(new Error("down")) });
    await openWith({ to: ["ada@example.com"] });
    expect(find("[data-email-send]")).toHaveProperty("disabled", false);
  });

  it("holds Send while the read is on its way, for up to 10 seconds", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    await mount({ unsubscribed: () => new Promise(() => {}) });
    await openWith({ to: ["ada@example.com"] });
    expect(find("[data-email-send]")).toHaveProperty("disabled", true);
    await vi.advanceTimersByTimeAsync(10_000);
    await settle();
    vi.useRealTimers();
    expect(find("[data-email-send]")).toHaveProperty("disabled", false);
  });

  it("lets the email go when the hook answers with no list", async () => {
    await mount({ unsubscribed: () => undefined });
    await openWith({ to: ["ada@example.com"] });
    expect(find("[data-email-unsubscribed]")).toBeNull();
    expect(find("[data-email-send]")).toHaveProperty("disabled", false);
  });

  it("names several in a list, and shows a Cc row whatever the address's case", async () => {
    await mount({
      unsubscribed: () => ["GONE@example.com", "left@example.com"],
    });
    await openWith({
      to: ["ada@example.com", "left@example.com"],
      cc: ["gone@example.com"],
    });
    expect(find("[data-email-unsubscribed]")?.textContent?.trim()).toBe(
      "GONE@example.com and left@example.com unsubscribed from emails for this record, so these addresses won't receive this email."
    );
    const labels = [
      ...document.querySelectorAll("[data-email-writer] span.leading-8"),
    ].map((span) => span.textContent?.trim());
    expect(labels).toContain("Cc");
  });

  it("ignores an answer for recipients that changed since", async () => {
    const answers: ((emails: string[]) => void)[] = [];
    await mount({
      unsubscribed: () =>
        new Promise<string[]>((resolve) => answers.push(resolve)),
    });
    await openWith({ to: ["ada@example.com", "gone@example.com"] });
    find('[aria-label="Remove recipient"]')!.click();
    await settle();
    expect(answers).toHaveLength(2);
    answers[1]([]);
    answers[0](["gone@example.com"]);
    await settle();
    expect(find("[data-email-unsubscribed]")).toBeNull();
    expect(find("[data-email-send]")).toHaveProperty("disabled", false);
  });
});

describe("telemetry", () => {
  it("captures an applied template and an emoji from the app's picker", async () => {
    await mount(
      {},
      {
        emoji: ({ insert }: { insert: (text: string) => void }) =>
          h("button", { "data-emoji": "", onClick: () => insert("🎉") }),
      }
    );
    await openWith({ to: ["ada@example.com"] });
    find("[data-email-templates]")!.click();
    await settle();
    find("[data-email-template]")!.click();
    await settle();
    find("[data-emoji]")!.click();
    expect(capture.mock.calls).toEqual([
      ["email_template_applied", { doctype: "Lead" }],
      ["emoji_inserted_in_email", { emoji: "🎉" }],
    ]);
  });
});

describe("actions", () => {
  it("puts an app's action after the emoji button, inserting without telemetry", async () => {
    await mount(
      {},
      {
        actions: ({ insert }: { insert: (text: string) => void }) =>
          h("button", { "data-action": "", onClick: () => insert("Book a time") }),
      }
    );
    await openWith({ to: ["ada@example.com"] });
    const action = find("[data-action]")!;
    expect(action.previousElementSibling?.getAttribute("aria-label")).toBe("Insert Emoji");
    action.click();
    await settle();
    expect(find("[data-email-body]")!.textContent).toContain("Book a time");
    expect(capture).not.toHaveBeenCalled();
  });
});

describe("createTemplate", () => {
  async function openPicker() {
    await openWith({ to: ["ada@example.com"] });
    find("[data-email-templates]")!.click();
    await settle();
  }

  it("shows no Create without the hook", async () => {
    await mount();
    await openPicker();
    expect(find("[data-email-template]")).not.toBeNull();
    expect(find("[data-email-template-create]")).toBeNull();
  });

  it("closes the picker and hands the hook the doctype", async () => {
    const createTemplate = vi.fn();
    await mount({ createTemplate });
    await openPicker();
    find("[data-email-template-create]")!.click();
    await settle();
    expect(createTemplate).toHaveBeenCalledWith("Lead");
    expect(find("[data-email-template]")).toBeNull();
  });

  it("offers one Create on an empty list too", async () => {
    call.mockImplementation(async (method: string) =>
      method === "frappe.client.get" ? DOC : []
    );
    await mount({ createTemplate: vi.fn() });
    await openPicker();
    expect(document.body.textContent).toContain("No Templates Found");
    const creates = [
      ...document.querySelectorAll("[data-email-template-create]"),
    ].map((button) => button.textContent?.trim());
    expect(creates).toEqual(["Create"]);
  });
});

describe("openEmailTemplates", () => {
  it("shows the template picker as the writer mounts", async () => {
    await mount();
    openEmailTemplates("Lead", "L-1", { to: ["ada@example.com"] });
    await settle();
    expect(find("[data-email-template]")).not.toBeNull();
  });

  it("shows the picker in a writer that is already open", async () => {
    await mount();
    await openWith({ to: ["ada@example.com"] });
    expect(find("[data-email-template]")).toBeNull();
    openEmailTemplates("Lead", "L-1");
    await settle();
    expect(find("[data-email-template]")).not.toBeNull();
  });
});
