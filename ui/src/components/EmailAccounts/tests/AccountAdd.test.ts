import { toast } from "frappe-ui";
import { afterEach, expect, it, vi } from "vitest";
import { createApp, nextTick } from "vue";
import type { App } from "vue";
import AccountAdd from "../AccountAdd.vue";
import type { OneClickService } from "../types";

const oneClick = vi.hoisted(() => ({
  services: {} as
    Record<string, OneClickService> | Promise<Record<string, OneClickService>>,
}));
vi.mock("frappe-ui", async (importOriginal) => {
  const ui = await importOriginal<typeof import("frappe-ui")>();
  // only the one-click services resource fetches here
  ui.setConfig("resourceFetcher", async () => oneClick.services);
  return { ...ui, toast: { success: vi.fn(), error: vi.fn() } };
});

// Email Account's Meta, for the host's extra fields
const meta = vi.hoisted(() => ({ fields: [] as object[] }));
vi.mock("../../../composables/useDoctypeMeta", async (importOriginal) => {
  const { computed } = await import("vue");
  return {
    ...(await importOriginal<object>()),
    useDoctypeMeta: () => ({ meta: computed(() => ({ fields: meta.fields })) }),
  };
});

const OUTLOOK = { label: "Outlook", client_id: null };

let app: App;
let root: HTMLElement;

afterEach(() => {
  app.unmount();
  root.remove();
  oneClick.services = {};
});

const button = (name: string) =>
  [...root.querySelectorAll("button")].find((b) =>
    b.textContent?.trim().startsWith(name),
  )!;

function fill(label: string, value: string) {
  const input = [...root.querySelectorAll("input")].find((i) =>
    i.labels?.[0]?.textContent?.includes(label),
  )!;
  input.value = value;
  input.dispatchEvent(new Event("input"));
}

it("Back is disabled while a create is in flight, and `created` is emitted when it resolves", async () => {
  const saved = { name: "Support", email_id: "support@example.com", service: "GMail" };
  let succeed!: (doc: typeof saved) => void;
  const created = vi.fn();
  root = document.createElement("div");
  document.body.append(root);
  app = createApp(AccountAdd, {
    controller: {
      create: () => new Promise((resolve) => (succeed = resolve)),
    },
    onCreated: created,
  });
  app.mount(root);
  await new Promise((resolve) => setTimeout(resolve));

  button("Gmail").click();
  await nextTick();
  fill("Account name", "Support");
  fill("Email address", "support@example.com");
  fill("App password", "secret");
  root.querySelector("form")!.dispatchEvent(new Event("submit"));
  await nextTick();
  expect(button("Back:").disabled).toBe(true);
  expect(root.querySelector("fieldset")!.disabled).toBe(true);

  succeed(saved);
  await new Promise((resolve) => setTimeout(resolve));
  expect(created).toHaveBeenCalledWith("GMail", saved);
  expect(button("Back:").disabled).toBe(false);
  expect(root.querySelector("fieldset")!.disabled).toBe(false);
});

async function mountOneClick(
  connect: (service: string) => Promise<boolean> = vi.fn(),
) {
  oneClick.services = { "Outlook.com": OUTLOOK };
  root = document.createElement("div");
  document.body.append(root);
  app = createApp(AccountAdd, { controller: { connect } });
  app.mount(root);
  await new Promise((resolve) => setTimeout(resolve));
}

const title = () => root.querySelector("h2")!.textContent;
const alert = () => root.querySelector('[role="alert"]');

it("signs in straight from a one-click tile and locks Back meanwhile, opening the form with a note when Frappe Cloud can't sign in", async () => {
  let answer!: (signedIn: boolean) => void;
  const connect = vi.fn(
    () => new Promise<boolean>((resolve) => (answer = resolve)),
  );
  await mountOneClick(connect);

  button("Outlook").click();
  await nextTick();
  expect(connect).toHaveBeenCalledWith("Outlook.com");
  expect(button("Outlook").disabled).toBe(true);
  expect(button("Gmail").disabled).toBe(true);
  expect(button("Back:").disabled).toBe(true);
  expect(button("Sign in with")).toBeUndefined();

  answer(false);
  await new Promise((resolve) => setTimeout(resolve));
  expect(title()).toContain("New Outlook account");
  expect(root.querySelector("form")).not.toBeNull();
  expect(root.querySelector('[role="status"]')?.textContent).toContain(
    "Outlook sign-in isn't available right now",
  );
  expect(button("Back:").disabled).toBe(false);

  button("Back:").click();
  await nextTick();
  button("Gmail").click();
  await nextTick();
  expect(root.querySelector('[role="status"]')).toBeNull();
});

it("shows a failed sign-in's error, refocuses its tile, and clears it on the next pick", async () => {
  let fail!: (e: Error) => void;
  await mountOneClick(
    () => new Promise<boolean>((_, reject) => (fail = reject)),
  );

  button("Outlook").focus();
  button("Outlook").click();
  // happy-dom lacks the focus fixup rule that blurs the tile once `loading` disables it
  button("Outlook").blur();
  fail(new Error("Consent denied"));
  await new Promise((resolve) => setTimeout(resolve));
  expect(alert()?.textContent).toContain("Consent denied");
  expect(document.activeElement).toBe(button("Outlook"));
  expect(root.querySelector("form")).toBeNull();

  button("Gmail").click();
  await nextTick();
  expect(alert()).toBeNull();
});

it("opens the form directly for a service without one-click sign-in, and for every service off Frappe Cloud V2", async () => {
  await mountOneClick();
  button("Gmail").click();
  await nextTick();
  expect(root.querySelector("form")).not.toBeNull();
  app.unmount();
  root.remove();

  oneClick.services = {};
  root = document.createElement("div");
  document.body.append(root);
  app = createApp(AccountAdd, { controller: {} });
  app.mount(root);
  await new Promise((resolve) => setTimeout(resolve));
  button("Outlook").click();
  await nextTick();
  expect(root.querySelector("form")).not.toBeNull();
});

it("waits for the one-click list when a tile is picked before it arrives", async () => {
  let arrive!: (services: Record<string, OneClickService>) => void;
  oneClick.services = new Promise((resolve) => (arrive = resolve));
  const connect = vi.fn(() => new Promise<boolean>(() => {}));
  root = document.createElement("div");
  document.body.append(root);
  app = createApp(AccountAdd, { controller: { connect } });
  app.mount(root);

  button("Outlook").click();
  await nextTick();
  expect(root.querySelector("form")).toBeNull();

  arrive({ "Outlook.com": OUTLOOK });
  await new Promise((resolve) => setTimeout(resolve));
  expect(connect).toHaveBeenCalledWith("Outlook.com");
  expect(root.querySelector("form")).toBeNull();
});

function mountCreate(create: () => Promise<unknown>, onCreated?: () => void) {
  root = document.createElement("div");
  document.body.append(root);
  app = createApp(AccountAdd, {
    controller: { create },
    onCreated,
  });
  app.mount(root);
}

async function submitGmail() {
  await new Promise((resolve) => setTimeout(resolve));
  button("Gmail").click();
  await nextTick();
  fill("Account name", "Support");
  fill("Email address", "support@example.com");
  fill("App password", "secret");
  const field = root.querySelector("input")!;
  field.focus();
  root.querySelector("form")!.dispatchEvent(new Event("submit"));
  await nextTick();
  return field;
}

it("reports a failed create in a toast, keeps the form and refocuses the field", async () => {
  let fail!: (e: Error) => void;
  const created = vi.fn();
  mountCreate(() => new Promise<void>((_, reject) => (fail = reject)), created);
  const field = await submitGmail();
  // Chrome blurs a field when its fieldset is disabled; happy-dom doesn't.
  field.blur();
  fail(new Error("Couldn't create"));
  await new Promise((resolve) => setTimeout(resolve));
  expect(toast.error).toHaveBeenCalledWith("Couldn't create");
  expect(root.querySelector('[role="alert"]')).toBeNull();
  expect(created).not.toHaveBeenCalled();
  expect(field.value).toBe("Support");
  expect(document.activeElement).toBe(field);
});

it("flags a field once it is left with a problem, and clears it once fixed", async () => {
  mountCreate(vi.fn());
  await new Promise((resolve) => setTimeout(resolve));
  button("Gmail").click();
  await nextTick();
  const name = [...root.querySelectorAll("input")].find((i) =>
    i.labels?.[0]?.textContent?.includes("Account name"),
  )!;

  name.dispatchEvent(new FocusEvent("focusout", { bubbles: true }));
  await nextTick();
  expect(root.textContent).toContain("Account name is required");
  expect(root.textContent).not.toContain("App password is required");

  fill("Account name", "Support");
  await nextTick();
  expect(root.textContent).not.toContain("Account name is required");
});

it("shows a wrong Gmail password on its field, saying to use an app password", async () => {
  vi.mocked(toast.error).mockClear();
  let fail!: (e: Error) => void;
  mountCreate(() => new Promise<void>((_, reject) => (fail = reject)));
  await submitGmail();

  fail(
    Object.assign(new Error("Please check your email login credentials."), {
      exc_type: "InvalidEmailCredentials",
    }),
  );
  await new Promise((resolve) => setTimeout(resolve));
  expect(toast.error).not.toHaveBeenCalled();
  expect(root.textContent).toContain(
    "Use the app password you created, not your Gmail one.",
  );
  const password = [...root.querySelectorAll("input")].find((i) =>
    i.labels?.[0]?.textContent?.includes("App password"),
  )!;
  expect(password.getAttribute("aria-invalid")).toBe("true");

  fill("App password", "abcdabcdabcdabcd");
  await nextTick();
  expect(root.textContent).not.toContain("Use the app password you created");
  expect(password.getAttribute("aria-invalid")).not.toBe("true");
});

const GMAIL = { label: "Gmail", client_id: "gid.apps.googleusercontent.com" };
const inDialog = (name: string) =>
  [...document.querySelectorAll<HTMLButtonElement>('[role="dialog"] button')].find((b) =>
    b.textContent?.trim().startsWith(name),
  );

async function openGmail(connect: (service: string, email?: string) => Promise<boolean> = vi.fn()) {
  oneClick.services = { GMail: GMAIL };
  root = document.createElement("div");
  document.body.append(root);
  app = createApp(AccountAdd, { controller: { connect } });
  app.mount(root);
  await new Promise((resolve) => setTimeout(resolve));
  button("Gmail").click();
  await new Promise((resolve) => setTimeout(resolve));
}

async function type(address: string) {
  const input = document.querySelector<HTMLInputElement>('[role="dialog"] input[type="email"]')!;
  input.value = address;
  input.dispatchEvent(new Event("input"));
  await nextTick();
}

async function leave() {
  document.querySelector('[role="dialog"] input[type="email"]')!.dispatchEvent(new Event("blur"));
  await nextTick();
}

it("opens a personal Gmail address in the form with an app password, without signing in", async () => {
  const connect = vi.fn();
  await openGmail(connect);
  expect(inDialog("Continue")!.disabled).toBe(true);

  await type("support.acme@gmail.com");
  expect(inDialog("Set up manually")).toBeUndefined();
  inDialog("Continue")!.click();
  await new Promise((resolve) => setTimeout(resolve));

  expect(connect).not.toHaveBeenCalled();
  expect(title()).toContain("New Gmail account");
  const email = [...root.querySelectorAll("input")].find((i) => i.type === "email")!;
  expect(email.value).toBe("support.acme@gmail.com");
  expect(email.disabled).toBe(false);
  expect(root.textContent).toContain("App password");
});

it("signs a company address in with Google, shows the admin's client ID once the field is left, and falls back to the form when Google sign-in is off", async () => {
  const connect = vi.fn(async () => false);
  await openGmail(connect);
  await type("support@fabkart.example.com");
  expect(document.querySelector('[role="dialog"]')!.textContent).not.toContain(GMAIL.client_id);
  await leave();
  expect(document.querySelector('[role="dialog"]')!.textContent).toContain(GMAIL.client_id);

  inDialog("Continue")!.click();
  await new Promise((resolve) => setTimeout(resolve));
  expect(connect).toHaveBeenCalledWith("GMail", "support@fabkart.example.com");
  expect(document.querySelector('[role="dialog"] [role="status"]')?.textContent).toContain(
    "Google sign-in isn't available right now",
  );
  expect(inDialog("Continue")).toBeUndefined();

  inDialog("Set up manually")!.click();
  await new Promise((resolve) => setTimeout(resolve));
  expect(title()).toContain("New Gmail account");
});

it("shows a company address's admin steps on Enter without signing in", async () => {
  const connect = vi.fn(async () => true);
  await openGmail(connect);
  await type("support@fabkart.example.com");
  const form = document.querySelector('[role="dialog"] form')!;

  form.dispatchEvent(new Event("submit", { cancelable: true }));
  await nextTick();
  expect(document.querySelector('[role="dialog"]')!.textContent).toContain(GMAIL.client_id);
  form.dispatchEvent(new Event("submit", { cancelable: true }));
  await nextTick();
  expect(connect).not.toHaveBeenCalled();
});

it("flags a wrong Gmail address only once the field is left, and clears it once fixed", async () => {
  await openGmail(vi.fn());
  const text = () => document.querySelector('[role="dialog"]')!.textContent;
  await type("knnsd3jmg");
  expect(text()).not.toContain("Enter a valid email address");
  await leave();
  expect(text()).toContain("Enter a valid email address");
  await type("support.acme@gmail.com");
  expect(text()).not.toContain("Enter a valid email address");
});

/** Guided Gmail's Continue: to its second page, or on to the form. */
async function next() {
  button("Continue")!.click();
  await new Promise((resolve) => setTimeout(resolve));
}

async function openGuidedGmail(
  connect: (service: string, email?: string) => Promise<boolean>,
  gmail?: { email: string; wrongMailbox?: boolean; blocked?: boolean },
  create: () => Promise<unknown> = vi.fn(),
) {
  oneClick.services = { GMail: GMAIL };
  root = document.createElement("div");
  document.body.append(root);
  app = createApp(AccountAdd, {
    controller: { connect, create },
    guided: true,
    gmail,
  });
  app.mount(root);
  await new Promise((resolve) => setTimeout(resolve));
  if (!gmail) button("Gmail").click();
  await new Promise((resolve) => setTimeout(resolve));
}

it("guided: keeps a personal Gmail address fixed on the app password form", async () => {
  await openGuidedGmail(vi.fn());
  fill("Email address", "support.acme@gmail.com");
  root.querySelector('input[type="email"]')!.dispatchEvent(new Event("blur"));
  await nextTick();
  await next();
  await next();

  const address = root.querySelector<HTMLInputElement>('input[type="email"]')!;
  expect(address.value).toBe("support.acme@gmail.com");
  expect(address.disabled).toBe(true);
  expect(root.querySelector("img[src*='gmail' i]")).not.toBeNull();
});

it("guided: asks for an account name on the app password form", async () => {
  const create = vi.fn(async () => {});
  await openGuidedGmail(vi.fn(), undefined, create);
  fill("Email address", "support.acme@gmail.com");
  root.querySelector('input[type="email"]')!.dispatchEvent(new Event("blur"));
  await nextTick();
  await next();
  await next();

  fill("Account name", "Acme Support");
  fill("App password", "abcdabcdabcdabcd");
  root.querySelector("form")!.dispatchEvent(new Event("submit"));
  await new Promise((resolve) => setTimeout(resolve));
  expect(create).toHaveBeenCalledWith(
    expect.objectContaining({ service: "GMail" }),
    expect.objectContaining({
      email_account_name: "Acme Support",
      email_id: "support.acme@gmail.com",
    }),
  );
});

it("guided: after another Google account signs in, offers only signing in again for a company address", async () => {
  await openGuidedGmail(vi.fn(), {
    email: "support@fabkart.example.com",
    wrongMailbox: true,
  });

  expect(root.textContent).toContain(
    "That isn't the address you entered. Sign in with support@fabkart.example.com.",
  );
  expect(root.textContent).not.toContain("or set up manually");
});

it("guided: shows the admin's steps for a company address, with Sign in with Google below", async () => {
  const connect = vi.fn(async () => true);
  await openGuidedGmail(connect);
  fill("Email address", "support@fabkart.example.com");
  root.querySelector('input[type="email"]')!.dispatchEvent(new Event("blur"));
  await nextTick();
  expect(root.textContent).not.toContain("Turn on 2-Step Verification");
  expect(root.textContent).not.toContain("Your Google Workspace admin must allow Frappe first");
  await next();

  expect(root.textContent).toContain("Your Google Workspace admin must allow Frappe first");
  expect(root.textContent).toContain(GMAIL.client_id);

  button("Sign in with Google")!.click();
  await new Promise((resolve) => setTimeout(resolve));
  expect(connect).toHaveBeenCalledWith("GMail", "support@fabkart.example.com");
});

it("guided: shows Google's app password screen for a personal address", async () => {
  await openGuidedGmail(vi.fn());
  fill("Email address", "support.acme@gmail.com");
  root.querySelector('input[type="email"]')!.dispatchEvent(new Event("blur"));
  await nextTick();
  expect(root.textContent).not.toContain("Turn on 2-Step Verification");
  expect(root.textContent).not.toContain("Your Google Workspace admin must allow Frappe first");
  await next();

  expect(
    root.querySelector("[data-slot=app-password-demo]")?.textContent,
  ).toContain("Generated app password");
  expect(root.textContent).toContain("Turn on 2-Step Verification");
});

it("guided: shows the admin's steps in place after Google blocked the sign-in", async () => {
  await openGuidedGmail(vi.fn(), {
    email: "support@fabkart.example.com",
    blocked: true,
  });

  expect(root.textContent).toContain(
    "Your Google Workspace admin must allow Frappe first",
  );
  expect(root.textContent).toContain(GMAIL.client_id);
});

it("starts a host's extra field at its Meta default, and sends it only once it is changed", async () => {
  meta.fields = [
    { fieldname: "create_lead_from_incoming_email", fieldtype: "Check", label: "Create leads", default: "1" },
  ];
  const create = vi.fn().mockResolvedValue({ name: "Support", service: "GMail" });
  root = document.createElement("div");
  document.body.append(root);
  app = createApp(AccountAdd, {
    controller: { create, extraFields: ["create_lead_from_incoming_email"] },
  });
  app.mount(root);
  await new Promise((resolve) => setTimeout(resolve));

  button("Gmail").click();
  await nextTick();
  fill("Account name", "Support");
  fill("Email address", "support@example.com");
  fill("App password", "secret");
  await nextTick();
  // Receive and Send come first, then the host's field, on by its default
  const extra = root.querySelectorAll('[role="switch"]')[2];
  expect(extra.getAttribute("aria-checked")).toBe("true");
  root.querySelector("form")!.dispatchEvent(new Event("submit"));
  await nextTick();
  expect(create.mock.calls[0][1].extra).toEqual({ create_lead_from_incoming_email: null });
  await new Promise((resolve) => setTimeout(resolve));
});

it("sends a host's extra field once it is turned off", async () => {
  meta.fields = [
    { fieldname: "create_lead_from_incoming_email", fieldtype: "Check", label: "Create leads", default: "1" },
  ];
  const create = vi.fn().mockResolvedValue({ name: "Support", service: "GMail" });
  root = document.createElement("div");
  document.body.append(root);
  app = createApp(AccountAdd, {
    controller: { create, extraFields: ["create_lead_from_incoming_email"] },
  });
  app.mount(root);
  await new Promise((resolve) => setTimeout(resolve));

  button("Gmail").click();
  await nextTick();
  fill("Account name", "Support");
  fill("Email address", "support@example.com");
  fill("App password", "secret");
  await nextTick();
  root.querySelectorAll<HTMLButtonElement>('[role="switch"]')[2].click();
  await nextTick();
  root.querySelector("form")!.dispatchEvent(new Event("submit"));
  await nextTick();
  expect(create.mock.calls[0][1].extra).toEqual({ create_lead_from_incoming_email: false });
  await new Promise((resolve) => setTimeout(resolve));
});
