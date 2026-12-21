import { toast } from "frappe-ui";
import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { createApp, reactive } from "vue";
import type { App } from "vue";
import AccountList from "../AccountList.vue";

const { confirm } = vi.hoisted(() => ({ confirm: vi.fn() }));
vi.mock("frappe-ui", async (importOriginal) => ({
  ...(await importOriginal<typeof import("frappe-ui")>()),
  toast: { success: vi.fn(), error: vi.fn() },
  dialog: { confirm },
}));
const oneClick = vi.hoisted(() => ({ services: {} as Record<string, unknown> }));
vi.mock("../useEmailAccounts", () => ({
  useOneClick: () => ({ data: oneClick.services }),
}));

let app: App;
let root: HTMLElement;
let setDefault: ReturnType<typeof vi.fn>;

const account = (name: string, default_outgoing: 0 | 1) => ({
  name,
  email_account_name: name,
  email_id: `${name.toLowerCase()}@example.com`,
  service: "GMail",
  auth_method: "Basic",
  authKind: "password",
  status: "active",
  enable_incoming: 0,
  enable_outgoing: 1,
  default_incoming: 0,
  default_outgoing,
});

function mount(controller = {}, props = {}) {
  root = document.createElement("div");
  document.body.append(root);
  app = createApp(AccountList, {
    controller: reactive({
      accounts: [account("Sales", 1), account("Support", 0)],
      loading: false,
      error: null,
      setDefault,
      ...controller,
    }),
    ...props,
  });
  app.mount(root);
}

beforeEach(() => {
  vi.clearAllMocks();
  setDefault = vi.fn().mockResolvedValue(undefined);
  mount();
});

afterEach(() => {
  app.unmount();
  root.remove();
  oneClick.services = {};
});

it("offers reconnect for an own OAuth app anywhere, and for a Frappe Cloud sign-in while its service signs in in one click", () => {
  const signedOut = (name: string, authKind: string) => ({
    ...account(name, 0),
    auth_method: "OAuth",
    authKind,
    status: "needs-reconnect",
  });
  const actions = () =>
    [...root.querySelectorAll("li")].map((li) =>
      li.textContent?.includes("Open in Desk") ? "desk" : li.textContent?.includes("Reconnect") ? "reconnect" : null,
    );
  const accounts = [signedOut("Support", "oauth"), signedOut("Legacy", "oauth-custom")];

  remount({ accounts });
  expect(actions()).toEqual(["desk", "reconnect"]);

  oneClick.services = { GMail: { label: "Gmail", client_id: null } };
  remount({ accounts });
  expect(actions()).toEqual(["reconnect", "reconnect"]);
});

it("turns a direction on from its row's toggle, holding the whole row until it saves", async () => {
  let saved!: () => void;
  const update = vi.fn(() => new Promise<void>((resolve) => (saved = resolve)));
  remount({ update });
  const row = () => root.querySelector("li")!;
  const locked = () =>
    [...row().querySelectorAll<HTMLButtonElement>('[role="switch"], [data-open]')].map((b) => b.disabled);
  // the hover covers the whole row, switches and menu included, but not while it saves
  const hovers = () => row().firstElementChild!.classList.contains("hover:bg-surface-gray-1");
  expect(hovers()).toBe(true);
  // the text and divider sit on the content edges; only the hover goes past them
  expect(row().firstElementChild!.classList.contains("-mx-2")).toBe(true);
  (row().querySelector('[role="switch"]') as HTMLButtonElement).click();
  await new Promise((resolve) => setTimeout(resolve));
  expect(update).toHaveBeenCalledWith(expect.objectContaining({ name: "Sales" }), { enable_incoming: 1 });
  expect([row().getAttribute("aria-busy"), ...locked()]).toEqual(["true", true, true, true]);
  expect(hovers()).toBe(false);
  // the switch shows what was picked while it saves
  expect(row().querySelector('[role="switch"]')!.getAttribute("aria-checked")).toBe("true");

  saved();
  await new Promise((resolve) => setTimeout(resolve));
  expect([row().getAttribute("aria-busy"), ...locked()]).toEqual(["false", false, false, false]);
  expect(hovers()).toBe(true);
});

it("asks before turning off sending on the default outgoing account, and saves only if confirmed", async () => {
  const update = vi.fn().mockResolvedValue(undefined);
  remount({ update });
  const send = () => root.querySelectorAll("li")[0].querySelectorAll<HTMLButtonElement>('[role="switch"]')[1];
  send().click();
  await new Promise((resolve) => setTimeout(resolve));
  expect(confirm.mock.calls[0][0]).toMatchObject({
    title: "Turn off the default account?",
    message: "Sales is the default outgoing account. Turn this off and you won't be able to send email.",
  });
  expect(update).not.toHaveBeenCalled();
  expect(send().getAttribute("aria-checked")).toBe("true");

  confirm.mock.calls[0][0].onConfirm({ close: vi.fn() });
  expect(update).toHaveBeenCalledWith(expect.objectContaining({ name: "Sales" }), { enable_outgoing: 0 });
});

it("turns sending off without asking on an account that isn't the default", async () => {
  const update = vi.fn().mockResolvedValue(undefined);
  remount({ update });
  root.querySelectorAll("li")[1].querySelectorAll<HTMLButtonElement>('[role="switch"]')[1].click();
  await new Promise((resolve) => setTimeout(resolve));
  expect(confirm).not.toHaveBeenCalled();
  expect(update).toHaveBeenCalledWith(expect.objectContaining({ name: "Support" }), { enable_outgoing: 0 });
});

const button = (name: string) =>
  [...root.querySelectorAll("button")].find(
    (b) => b.textContent?.trim() === name || b.getAttribute("aria-label") === name,
  )!;

function remount(controller = {}, props = {}) {
  app.unmount();
  root.remove();
  mount(controller, props);
}

async function pickDefaultOutgoing(option: string) {
  const label = [...root.querySelectorAll("label")].find(
    (l) => l.textContent?.trim() === "Default outgoing",
  )!;
  const press = (el: Element) =>
    el.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
  press(document.getElementById(label.htmlFor)!);
  await new Promise((resolve) => setTimeout(resolve));
  press([...document.querySelectorAll('[role="option"]')].find((o) => o.textContent?.trim() === option)!);
  await new Promise((resolve) => setTimeout(resolve));
}

it("ignores a pick of the saved default after a failed change", async () => {
  setDefault.mockRejectedValueOnce(new Error("nope"));
  await pickDefaultOutgoing("Support");
  await pickDefaultOutgoing("Sales");
  expect(setDefault).toHaveBeenCalledTimes(1);
  expect(toast.success).not.toHaveBeenCalled();
});

it("makes another account the default, and says so", async () => {
  await pickDefaultOutgoing("Support");
  expect(setDefault).toHaveBeenCalledWith("outgoing", "Support");
  expect(toast.success).toHaveBeenCalledWith("Default outgoing account updated");
});

it("clears the default when None is picked, and says so", async () => {
  await pickDefaultOutgoing("None");
  expect(setDefault).toHaveBeenCalledWith("outgoing", null);
  expect(toast.success).toHaveBeenCalledWith("Default outgoing account cleared");
});

it("retries a failed load, refocusing Retry while it still fails and New once it loads", async () => {
  let fail = true;
  const load = vi.fn(async function (this: { error: unknown }) {
    if (!fail) this.error = null;
  });
  remount({ accounts: [], error: new Error("Network error"), load });
  const banner = root.querySelector('[role="alert"]')!;
  expect(banner.textContent).toContain("Couldn't load email accounts");
  expect(banner.textContent).toContain("Network error");

  button("Retry").click();
  await new Promise((resolve) => setTimeout(resolve));
  expect(load).toHaveBeenCalledOnce();
  expect(document.activeElement).toBe(button("Retry"));

  fail = false;
  (document.activeElement as HTMLElement).blur();
  button("Retry").click();
  await new Promise((resolve) => setTimeout(resolve));
  expect(root.textContent).not.toContain("Couldn't load email accounts");
  expect(document.activeElement).toBe(button("New"));
});

it("shows ten rows at a time, opening on the page with the row to focus", async () => {
  const accounts = Array.from({ length: 23 }, (_, i) => account(`Box${i}`, 0));
  const rows = () => root.querySelectorAll("[data-open]").length;
  const more = () => [...root.querySelectorAll("button")].find((b) => b.textContent?.includes("Show more"));

  remount({ accounts });
  expect(rows()).toBe(10);
  more()!.click();
  await new Promise((r) => setTimeout(r));
  expect(rows()).toBe(20);
  expect(document.activeElement?.textContent).toContain("Box10");
  more()!.click();
  await new Promise((r) => setTimeout(r));
  expect([rows(), more()]).toEqual([23, undefined]);

  remount({ accounts }, { focus: "Box14" });
  expect(rows()).toBe(20);
  expect(document.activeElement?.textContent).toContain("Box14");
});

it("lists each mailbox as a row: name and email, then Receive and Send switches grouped under its name", () => {
  remount({ accounts: [account("Sales", 1), { ...account("Old", 0), enable_outgoing: 0 }] });
  expect([...root.querySelectorAll("[aria-hidden] > span")].map((s) => s.textContent?.trim())).toEqual([
    "Mailbox",
    "Receive",
    "Send",
    "",
  ]);
  const rows = [...root.querySelectorAll("li")].map((li) => {
    const group = li.querySelector('[role="group"]')!;
    return {
      mailbox: [...li.querySelectorAll("[data-open] > span:last-child > span")].map((s) =>
        s.textContent!.replace(/\s+/g, " ").trim(),
      ),
      group: document.getElementById(group.getAttribute("aria-labelledby")!)!.textContent!.trim(),
      switches: [...group.querySelectorAll('[role="switch"]')].map(
        (s) => `${s.getAttribute("aria-label")}:${s.getAttribute("aria-checked")}`,
      ),
    };
  });
  expect(rows).toEqual([
    { mailbox: ["Sales", "sales@example.com"], group: "Sales", switches: ["Receive:false", "Send:true"] },
    { mailbox: ["OldDisabled", "old@example.com"], group: "Old", switches: ["Receive:false", "Send:false"] },
  ]);
  // Disabled is a badge right after the name, outside the truncated name
  const nameLine = root.querySelectorAll("li")[1].querySelector("[data-open] > span:last-child > span")!;
  expect([...nameLine.children].map((c) => c.textContent!.trim())).toEqual(["Old", "Disabled"]);
  expect(root.textContent).not.toContain("Mailboxes");
});

it("shows Mail stopped after the name and Reconnect in place of the toggles for a mailbox that needs reconnect", () => {
  remount({ accounts: [{ ...account("Support", 0), auth_method: "OAuth", authKind: "oauth-custom", status: "needs-reconnect" }] });
  const group = root.querySelector('li [role="group"]')!;
  expect(group.querySelectorAll('[role="switch"]').length).toBe(0);
  expect(group.textContent!.trim()).toBe("Reconnect");
  expect(group.querySelector(".lucide-refresh-cw")).not.toBeNull();
  const nameLine = root.querySelector("[data-open] > span:last-child > span")!;
  expect([...nameLine.children].map((c) => c.textContent!.trim())).toEqual(["Support", "Mail stopped"]);
});

it("locks Receive on an outgoing-only mailbox, and shows the mail icon for one with no logo", () => {
  remount({ accounts: [{ ...account("Relay", 0), service: "Sendgrid" }, { ...account("Own", 0), service: "" }] });
  const [relay, own] = [...root.querySelectorAll("li")];
  const switchOf = (li: Element, name: string) =>
    li.querySelector<HTMLButtonElement>(`[role="switch"][aria-label="${name}"]`)!;
  expect(switchOf(relay, "Receive").disabled).toBe(true);
  expect(switchOf(relay, "Send").disabled).toBe(false);
  expect(own.querySelector("[data-open] img")).toBeNull();
  expect(own.querySelector("[data-open] .lucide-mail")).not.toBeNull();
});

it("opens a mailbox from Edit in its row menu", async () => {
  const open = vi.fn();
  remount({}, { onOpen: open });
  const menu = button("Actions for Support");
  menu.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", bubbles: true }));
  await new Promise((resolve) => setTimeout(resolve));
  const items = [...document.querySelectorAll('[role="menuitem"]')];
  expect(items.map((i) => i.textContent?.trim())).toEqual(["Edit"]);
  (items[0] as HTMLElement).click();
  await new Promise((resolve) => setTimeout(resolve));
  expect(open).toHaveBeenCalledWith("Support");
});
