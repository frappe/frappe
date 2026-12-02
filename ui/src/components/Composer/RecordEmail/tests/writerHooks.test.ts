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
import { clearEmailDraft, closeEmail, openEmailAway, saveEmailDraft } from "../emailStore";

const DOC = { doctype: "Lead", name: "L-1", lead_name: "Ada Lovelace" };
const TEMPLATES = [{ name: "Follow up", subject: "Hi", response: "<p>Hi</p>" }];

let app: App | undefined;

beforeEach(() => {
  vi.clearAllMocks();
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
    const unsubscribed = vi.fn(async (_d: string, _n: string, emails: string[]) =>
      emails.filter((email) => email.startsWith("gone"))
    );
    await mount({ unsubscribed });
    await openWith({ to: ["ada@example.com", "gone@example.com"] });
    expect(unsubscribed).toHaveBeenCalledWith("Lead", "L-1", [
      "ada@example.com",
      "gone@example.com",
    ]);
    expect(find("[data-email-unsubscribed]")?.textContent).toContain(
      "gone@example.com unsubscribed from emails for this record"
    );
    expect(find("[data-email-send]")).toHaveProperty("disabled", true);
  });

  it("shows a hidden Cc row an opted-out address sits in", async () => {
    let answer!: (emails: string[]) => void;
    await mount({
      unsubscribed: () => new Promise<string[]>((resolve) => (answer = resolve)),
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

  it("holds Send while the read is on its way", async () => {
    await mount({ unsubscribed: () => new Promise(() => {}) });
    await openWith({ to: ["ada@example.com"] });
    expect(find("[data-email-send]")).toHaveProperty("disabled", true);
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
