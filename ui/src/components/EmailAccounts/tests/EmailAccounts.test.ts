import { afterEach, beforeEach, expect, it, vi } from "vitest";
import { toast } from "frappe-ui";
import { createApp, nextTick } from "vue";
import type { App, VNode } from "vue";
import EmailAccounts from "../EmailAccounts.vue";
import { markSignInStarted } from "../services";

const { call } = vi.hoisted(() => ({
  call: vi.fn(),
}));
vi.mock("frappe-ui", async (importOriginal) => {
  const ui = await importOriginal<typeof import("frappe-ui")>();
  // the list resource fetches through this, so one fake backend answers it and `call`
  ui.setConfig("resourceFetcher", ({ url, params }: { url: string; params: object }) =>
    call(url, params),
  );
  return {
    ...ui,
    toast: { success: vi.fn(), error: vi.fn() },
    call: (...args: unknown[]) => call(...args),
  };
});

const CONNECT =
  "frappe.integrations.frappe_providers.email_oauth.initiate_mailbox_connect";
const ONE_CLICK =
  "frappe.integrations.frappe_providers.email_oauth.get_one_click_services";
let oneClick: Record<string, unknown> = {};

let app: App;
let root: HTMLElement;

beforeEach(() => {
  call.mockReset().mockImplementation(async (method: string, args) => {
    if (method === "frappe.client.get_list")
      return [
        {
          name: "Sales",
          email_account_name: "Sales",
          email_id: "sales@example.com",
          service: "GMail",
          auth_method: "Basic",
          enable_incoming: 1,
          enable_outgoing: 1,
        },
      ];
    if (method === "frappe.client.insert")
      return { name: args.doc.email_account_name, ...args.doc };
    if (method === "frappe.client.set_value")
      return { name: args.name, ...args.fieldname };
    if (method === CONNECT) return "https://login.example.com/authorize";
    if (method === ONE_CLICK) return oneClick;
    return null;
  });
  vi.mocked(toast.success).mockClear();
});

afterEach(() => {
  app?.unmount();
  root.remove();
  vi.unstubAllGlobals();
  oneClick = {};
});

const settle = () => new Promise((resolve) => setTimeout(resolve));
const button = (name: string) =>
  [...root.querySelectorAll("button")].find((b) =>
    b.textContent?.trim().startsWith(name),
  )!;

let panel: { screen: string; back(): void };

async function mount(props: Record<string, unknown> = {}) {
  root = document.createElement("div");
  document.body.append(root);
  app = createApp(EmailAccounts, { doctype: "HD Ticket", ...props });
  panel = app.mount(root) as unknown as typeof panel;
  await settle();
}

async function openEdited() {
  const onDirty = vi.fn();
  await mount({ "onUpdate:dirty": onDirty });
  (root.querySelector("li button") as HTMLButtonElement).click();
  await nextTick();
  const name = [...root.querySelectorAll("input")].find((i) =>
    i.labels?.[0]?.textContent?.includes("Account name"),
  )!;
  name.value = "Sales desk";
  name.dispatchEvent(new Event("input"));
  await nextTick();
  return onDirty;
}

async function openTiles(props: Record<string, unknown> = {}) {
  await mount(props);
  button("New").click();
  await nextTick();
  return [...root.querySelectorAll('[role="group"] button')].map((b) =>
    b.textContent?.trim(),
  );
}

it("reports unsaved edits, and clears them once the edit is saved", async () => {
  const onDirty = await openEdited();
  expect(onDirty).toHaveBeenLastCalledWith(true);

  root.querySelector("form")!.dispatchEvent(new Event("submit"));
  await settle();
  expect(onDirty).toHaveBeenLastCalledWith(false);
  expect(root.querySelector("h2")!.textContent).toBe("Email Accounts");
});

it("compares later edits with what a half-failed save stored", async () => {
  const saved = {
    name: "Sales",
    email_account_name: "Sales",
    email_id: "sales@example.com",
    service: "GMail",
    auth_method: "Basic",
    enable_incoming: 1,
    enable_outgoing: 1,
  };
  call.mockImplementation(async (method: string, args) => {
    if (method === "frappe.client.get_list") return [{ ...saved }];
    if (method === "frappe.client.set_value")
      return Object.assign(saved, args.fieldname);
    if (method === "frappe.client.rename_doc")
      throw new Error("Sales desk exists");
    return null;
  });
  await openEdited();
  const email = root.querySelector('input[type="email"]') as HTMLInputElement;
  const submit = async (value: string) => {
    email.value = value;
    email.dispatchEvent(new Event("input"));
    await nextTick();
    root.querySelector("form")!.dispatchEvent(new Event("submit"));
    await settle();
  };

  await submit("desk@example.com");
  await submit("sales@example.com");

  expect(
    call.mock.calls
      .filter(([method]) => method === "frappe.client.set_value")
      .map(([, args]) => args.fieldname.email_id),
  ).toEqual(["desk@example.com", "sales@example.com"]);
});

it("clears unsaved edits when the host unmounts the panel", async () => {
  const onDirty = await openEdited();
  app.unmount();
  expect(onDirty).toHaveBeenLastCalledWith(false);
  app = undefined!;
});

it("offers every provider by default, and only the host's `providers` when given", async () => {
  expect(await openTiles()).toEqual([
    "Gmail",
    "Outlook",
    "Frappe Mail",
    "Yahoo",
    "Yandex",
    "SendGrid",
    "SparkPost",
    "Custom email",
  ]);
  app.unmount();
  root.remove();

  expect(await openTiles({ providers: ["Outlook.com", ""] })).toEqual([
    "Outlook",
    "Custom email",
  ]);
});

it("signs in on Frappe Cloud V2 when the provider has one-click sign-in", async () => {
  const assign = vi.fn();
  vi.stubGlobal("location", {
    ...window.location,
    href: "https://example.com/helpdesk/tickets?status=Open",
    assign,
  });
  oneClick = { "Outlook.com": { label: "Outlook", client_id: null } };
  await openTiles();
  await settle();
  button("Outlook").click();
  await settle();
  expect(call.mock.calls.filter(([m]) => m === CONNECT)).toEqual([
    [
      CONNECT,
      {
        service: "Outlook.com",
        redirect_to: "/helpdesk/tickets?status=Open",
        target_doctype: "HD Ticket",
      },
    ],
  ]);
  expect(assign).toHaveBeenCalledWith("https://login.example.com/authorize");
});

async function landWith(query: string) {
  window.history.replaceState(
    null,
    "",
    `/helpdesk/tickets?status=Open&${query}`,
  );
  const onCreated = vi.fn();
  await mount({ onCreated });
  return onCreated;
}

const toasted = () =>
  vi
    .mocked(toast.success)
    .mock.calls.map(([render]) => (render as () => VNode)().children);

it("reports a new one-click mailbox as created, then drops the result from the URL", async () => {
  const onCreated = await landWith(
    "email_oauth=connected&email_oauth_mailbox=sales%40example.com",
  );
  expect(onCreated).toHaveBeenCalledWith(
    "GMail",
    expect.objectContaining({ email_id: "sales@example.com" }),
  );
  expect(toasted()).toEqual(["Connected sales@example.com"]);
  expect(window.location.pathname + window.location.search).toBe(
    "/helpdesk/tickets?status=Open",
  );
});

it("reports a new one-click mailbox only once its account loads", async () => {
  const listed = call.getMockImplementation()!;
  let down = true;
  call.mockImplementation(async (method: string, args) => {
    if (method === "frappe.client.get_list" && down) {
      down = false;
      throw new Error("Server down");
    }
    return listed(method, args);
  });
  const onCreated = await landWith(
    "email_oauth=connected&email_oauth_mailbox=sales%40example.com",
  );
  expect(onCreated).not.toHaveBeenCalled();

  button("Retry").click();
  await settle();
  expect(onCreated).toHaveBeenCalledOnce();
  expect(onCreated).toHaveBeenCalledWith(
    "GMail",
    expect.objectContaining({ email_id: "sales@example.com" }),
  );
});

const defaultsSet = () =>
  call.mock.calls
    .filter(([method]) => method === "frappe.client.set_value")
    .map(([, args]) => [args.name, args.fieldname]);

it("makes a new one-click mailbox the default when no account is", async () => {
  markSignInStarted();
  await landWith(
    "email_oauth=connected&email_oauth_mailbox=sales%40example.com",
  );
  await settle();
  expect(defaultsSet()).toEqual([
    ["Sales", { default_incoming: 1 }],
    ["Sales", { default_outgoing: 1 }],
  ]);
});

it("changes no default for a sign-in result this tab did not start", async () => {
  await landWith(
    "email_oauth=connected&email_oauth_mailbox=sales%40example.com",
  );
  await settle();
  expect(defaultsSet()).toEqual([]);
});

it("does not report a reconnected mailbox as created", async () => {
  const onCreated = await landWith(
    "email_oauth=reconnected&email_oauth_mailbox=sales%40example.com",
  );
  expect(onCreated).not.toHaveBeenCalled();
  expect(toasted()).toEqual(["Reconnected sales@example.com"]);
});

it("shows a failed sign-in in the list", async () => {
  const onCreated = await landWith(
    "email_oauth=cancelled&email_oauth_mailbox=sales%40example.com",
  );
  expect(onCreated).not.toHaveBeenCalled();
  expect(root.textContent).toContain("Couldn't connect sales@example.com");
});

const dialog = () => document.querySelector('[role="dialog"]');

it("reopens Gmail's Connect dialog when a new mailbox was signed in with another Google account", async () => {
  oneClick = { GMail: { label: "Gmail", client_id: "gid" } };
  markSignInStarted();
  await landWith(
    "email_oauth=wrong_mailbox&email_oauth_mailbox=support%40fabkart.example.com&email_oauth_provider=google",
  );
  await settle();

  expect(dialog()?.textContent).toContain("That isn't the address you entered");
  const input = dialog()!.querySelector<HTMLInputElement>('input[type="email"]')!;
  expect(input.value).toBe("support@fabkart.example.com");
});

it("opens Gmail's Connect dialog with the admin's steps from a blocked sign-in", async () => {
  oneClick = { GMail: { label: "Gmail", client_id: "gid" } };
  await landWith(
    "email_oauth=admin_approval&email_oauth_mailbox=support%40fabkart.example.com&email_oauth_provider=google",
  );
  expect(dialog()).toBeNull();

  button("Show what your admin needs").click();
  await settle();
  expect(dialog()?.textContent).toContain("Your Google Workspace admin must allow Frappe first");
  expect(dialog()?.textContent).toContain("gid");
});


const labels = () =>
  [...root.querySelectorAll("label")].map((l) => l.textContent?.trim());

function fill(label: string, value: string) {
  const input = [...root.querySelectorAll("input")].find((i) =>
    i.labels?.[0]?.textContent?.includes(label),
  )!;
  input.value = value;
  input.dispatchEvent(new Event("input"));
}

it("guided: opens on the tiles with how each one connects, and shows the new mailbox once created", async () => {
  oneClick = { "Outlook.com": { label: "Outlook", client_id: null } };
  const onCreated = vi.fn();
  await mount({ guided: true, onCreated });
  expect(button("Back:")).toBeUndefined();
  expect(root.querySelector("li")).toBeNull();
  expect(button("Outlook").textContent).toContain("Sign in with one click");
  expect(button("Yahoo").textContent).toContain("App password");

  button("Yahoo").click();
  await settle();
  expect(labels()).toContain("Account name *(required)");
  expect(root.textContent).not.toContain("Receive email");
  fill("Account name", "Sales");
  fill("Email address", "sales@example.com");
  fill("App password", "secret");
  expect(button("Sign in").getAttribute("type")).toBe("submit");
  root.querySelector("form")!.dispatchEvent(new Event("submit"));
  await settle();

  const [, { doc }] = call.mock.calls.find(
    ([method]) => method === "frappe.client.insert",
  )!;
  expect(doc.email_account_name).toBe("Sales");
  expect(doc.enable_incoming).toBe(1);
  expect(doc.enable_outgoing).toBe(1);
  expect(onCreated).toHaveBeenCalledWith(
    "Yahoo Mail",
    expect.objectContaining({ email_id: "sales@example.com" }),
  );
  expect(root.textContent).toContain("Connected");
  expect(root.querySelector("form")).toBeNull();
});

it("guided: shows Gmail's steps in place of its dialog, and the host's Back returns to the tiles", async () => {
  oneClick = {
    GMail: { label: "Gmail", client_id: "123.apps.googleusercontent.com" },
  };
  await mount({ guided: true });
  button("Gmail").click();
  await settle();
  expect(document.querySelector('[role="dialog"]')).toBeNull();
  expect(button("Back:")).toBeUndefined();
  expect(labels()).toContain("Email address");
  expect(panel.screen).toBe("gmail");

  panel.back();
  await settle();
  expect(panel.screen).toBe("providers");
  expect(button("Gmail")).toBeDefined();
});

it("guided: Back from the app password form returns to the Gmail screen with its address", async () => {
  oneClick = { GMail: { label: "Gmail", client_id: "gid" } };
  await mount({ guided: true });
  button("Gmail").click();
  await settle();
  fill("Email address", "support.acme@gmail.com");
  root.querySelector('input[type="email"]')!.dispatchEvent(new Event("blur"));
  await settle();
  button("Continue").click();
  await settle();
  expect(root.querySelector('input[type="email"]')).toBeNull();
  expect(root.textContent).toContain("Turn on 2-Step Verification");
  button("Continue").click();
  await settle();
  expect(panel.screen).toBe("form");

  panel.back();
  await settle();
  expect(panel.screen).toBe("gmail");
  expect(root.textContent).toContain("Turn on 2-Step Verification");

  panel.back();
  await settle();
  expect(panel.screen).toBe("gmail");
  expect(root.querySelector<HTMLInputElement>('input[type="email"]')!.value).toBe(
    "support.acme@gmail.com",
  );
});

it("guided: shows a failed sign-in above the tiles", async () => {
  window.history.replaceState(
    null,
    "",
    "/setup?email_oauth=cancelled&email_oauth_mailbox=sales%40example.com",
  );
  await mount({ guided: true });
  expect(root.textContent).toContain("Couldn't connect sales@example.com");
  expect(button("Gmail")).toBeDefined();
});

it("guided: opening the admin's steps from a blocked sign-in replaces the address on an open Gmail screen", async () => {
  oneClick = { GMail: { label: "Gmail", client_id: "gid" } };
  window.history.replaceState(
    null,
    "",
    "/setup?email_oauth=admin_approval&email_oauth_mailbox=support%40fabkart.example.com&email_oauth_provider=google",
  );
  await mount({ guided: true });
  button("Gmail").click();
  await settle();
  fill("Email address", "someone@else.example.com");

  button("Show what your admin needs").click();
  await settle();
  expect(root.textContent).toContain("Your Google Workspace admin must allow Frappe first");

  panel.back();
  await settle();
  expect(root.querySelector<HTMLInputElement>('input[type="email"]')!.value).toBe(
    "support@fabkart.example.com",
  );
});
