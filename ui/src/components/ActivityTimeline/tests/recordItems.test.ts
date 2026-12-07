// The record rows draw their actions only where they apply, and act through the record's writer and the server.
import { afterEach, describe, expect, it, vi } from "vitest";
import { createApp, h, nextTick, type App } from "vue";

const { openEmail, call, danger } = vi.hoisted(() => ({
  openEmail: vi.fn(),
  call: vi.fn(),
  danger: vi.fn(),
}));
vi.mock("../../Composer/RecordEmail/emailStore", () => ({ openEmail }));
// the ⋯ menu as a phone's BottomSheet, whose rows are plain buttons
vi.mock("../../../composables/usePhone", () => ({
  usePhone: () => ({ value: true }),
}));
vi.mock("frappe-ui", async (original) => ({
  ...(await original<typeof import("frappe-ui")>()),
  call,
  dialog: { danger },
}));

import RecordCommentItem from "../RecordCommentItem.vue";
import RecordEmailItem from "../RecordEmailItem.vue";

let app: App | undefined;

afterEach(() => {
  app?.unmount();
  app = undefined;
  document.body.innerHTML = "";
  vi.clearAllMocks();
});

async function settle() {
  for (let i = 0; i < 5; i++) await nextTick();
}

function button(label: string) {
  return [...document.querySelectorAll<HTMLElement>("button")].find(
    (one) => one.textContent?.trim() === label,
  );
}

async function render(component: object, props: Record<string, unknown>) {
  const host = document.createElement("div");
  document.body.appendChild(host);
  app = createApp({ render: () => h(component, props) });
  app.mount(host);
  await nextTick();
  return host;
}

const lena = {
  type: "email",
  key: "e1",
  timestamp: "2026-12-07 10:00:00",
  author: { fullname: "Lena", email: "lena@example.com" },
  data: {
    name: "e1",
    subject: "Pricing",
    sender: "lena@example.com",
    to: "admin@example.com",
    cc: "sam@example.com",
    content: "<p>Hi</p>",
    deliveryStatus: "Received",
  },
};
const record = {
  doctype: "CRM Lead",
  name: "CRM-LEAD-1",
  user: "admin@example.com",
};

describe("RecordEmailItem", () => {
  it("Reply all opens the record's writer with the sender and the other recipients", async () => {
    const host = await render(RecordEmailItem, { email: lena, ...record });
    host.querySelector<HTMLElement>("[data-email-reply-all]")!.click();
    expect(openEmail).toHaveBeenCalledOnce();
    const [doctype, name, draft] = openEmail.mock.calls[0];
    expect([doctype, name]).toEqual(["CRM Lead", "CRM-LEAD-1"]);
    expect(draft).toMatchObject({
      to: ["lena@example.com"],
      cc: ["sam@example.com"],
      subject: "Re: Pricing",
      inReplyTo: "e1",
    });
  });

  it("has no reply on a scheduled email", async () => {
    const scheduled = {
      ...lena,
      data: { ...lena.data, deliveryStatus: "Scheduled" },
    };
    const host = await render(RecordEmailItem, { email: scheduled, ...record });
    expect(host.querySelector("[data-email-reply]")).toBeNull();
  });

  it("puts the app's menu in a ⋯ after the replies", async () => {
    const followUp = vi.fn();
    const menu = [{ label: "Follow up in", items: [{ label: "Tomorrow", onClick: followUp }] }];
    const host = await render(RecordEmailItem, { email: lena, ...record, menu });
    host.querySelector<HTMLElement>("[data-email-actions]")!.click();
    await settle();
    button("Tomorrow")!.click();
    expect(followUp).toHaveBeenCalledOnce();
  });
});

const note = {
  type: "comment",
  key: "c1",
  timestamp: "2026-12-07 10:00:00",
  author: { fullname: "Admin", email: "admin@example.com" },
  data: { name: "c1", content: "<p>Note</p>" },
};

describe("RecordCommentItem", () => {
  it("shows the ⋯ menu to the author only", async () => {
    let host = await render(RecordCommentItem, {
      comment: note,
      user: "admin@example.com",
    });
    expect(host.querySelector("[data-comment-actions]")).not.toBeNull();
    app?.unmount();
    host = await render(RecordCommentItem, {
      comment: note,
      user: "lena@example.com",
    });
    expect(host.querySelector("[data-comment-actions]")).toBeNull();
  });
});

describe("RecordCommentItem actions", () => {
  async function openMenu() {
    const changed = vi.fn();
    const host = await render(RecordCommentItem, {
      comment: note,
      user: "admin@example.com",
      onChanged: changed,
    });
    host.querySelector<HTMLElement>("[data-comment-actions]")!.click();
    await settle();
    return changed;
  }

  it("Edit opens the editor and Save updates the comment", async () => {
    call.mockResolvedValue(undefined);
    const changed = await openMenu();
    button("Edit")!.click();
    await settle();
    button("Save")!.click();
    await settle();
    expect(call).toHaveBeenCalledWith("frappe.desk.form.utils.update_comment", {
      name: "c1",
      content: "<p>Note</p>",
    });
    expect(changed).toHaveBeenCalledOnce();
    expect(button("Save")).toBeUndefined();
  });

  it("Delete asks first, then deletes the comment", async () => {
    call.mockResolvedValue(undefined);
    const changed = await openMenu();
    button("Delete")!.click();
    await settle();
    expect(call).not.toHaveBeenCalled();
    const close = vi.fn();
    danger.mock.calls[0][0].onConfirm({ close });
    await settle();
    expect(close).toHaveBeenCalled();
    expect(call).toHaveBeenCalledWith("frappe.client.delete", {
      name: "c1",
      doctype: "Comment",
    });
    expect(changed).toHaveBeenCalledOnce();
  });
});
