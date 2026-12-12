// The send: what `make` gets, the toast and `onSent` after, and the draft back on a failure.
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

const { call, toast } = vi.hoisted(() => ({
  call: vi.fn(),
  toast: { success: vi.fn(), error: vi.fn() },
}));
vi.mock("frappe-ui", () => ({ call, toast }));
const { capture } = vi.hoisted(() => ({ capture: vi.fn() }));
vi.mock("../../../../telemetry", () => ({ useTelemetry: () => ({ capture }) }));

import { asEmailDraft } from "../emailDraft";
import { postEmail } from "../emailPost";
import {
  clearEmailDraft,
  closeEmail,
  emailWriterState,
  openEmailAway,
  readEmailDraft,
  saveEmailDraft,
  storedEmailDraft,
} from "../emailStore";

const MAKE = "frappe.core.doctype.communication.email.make";
const DRAFT = asEmailDraft({
  to: ["a@example.com", "b@example.com"],
  cc: ["c@example.com"],
  subject: "Quote",
  content: "<p>Hi</p>",
  attachments: [
    {
      name: "F-1",
      file_name: "q.pdf",
      file_url: "/private/files/q.pdf",
      file_type: "PDF",
    },
  ],
});

beforeEach(() => {
  vi.clearAllMocks();
  call.mockResolvedValue({ name: "COMM-1" });
});
afterEach(() => {
  closeEmail();
  for (const name of ["L-1", "L-2"]) clearEmailDraft("Lead", name);
});

describe("postEmail", () => {
  it("captures the sent email and its attachments for telemetry", async () => {
    await postEmail("Lead", "L-1", DRAFT, "<p>Hi</p>");
    expect(capture.mock.calls).toEqual([
      ["email_attachments_added"],
      ["email_sent", { doctype: "Lead" }],
    ]);
  });

  it("captures a scheduled email, and nothing for a failed one", async () => {
    const schedule = { sendAfter: "2026-12-03 09:00:00", label: "Tomorrow" };
    await postEmail("Lead", "L-1", { ...DRAFT, attachments: [] }, "<p>Hi</p>", {
      schedule,
    });
    expect(capture.mock.calls).toEqual([
      ["email_scheduled", { doctype: "Lead" }],
    ]);

    capture.mockClear();
    call.mockRejectedValueOnce(new Error("down"));
    await postEmail("Lead", "L-2", DRAFT, "<p>Hi</p>");
    expect(capture).not.toHaveBeenCalled();
  });

  it("closes the writer and clears the draft before the answer", () => {
    openEmailAway("Lead", "L-1", "a@example.com");
    void postEmail("Lead", "L-1", DRAFT, "<p>Hi</p>");
    expect(emailWriterState.open).toBe(false);
    expect(storedEmailDraft("Lead", "L-1")).toBeUndefined();
  });

  it("sends every field make takes, and lets the server pick a missing sender", async () => {
    await postEmail(
      "Lead",
      "L-1",
      DRAFT,
      "<p>Hi</p><blockquote>Q</blockquote>"
    );
    expect(call).toHaveBeenCalledWith(MAKE, {
      doctype: "Lead",
      name: "L-1",
      content: "<p>Hi</p><blockquote>Q</blockquote>",
      subject: "Quote",
      recipients: "a@example.com, b@example.com",
      cc: "c@example.com",
      bcc: "",
      sender: undefined,
      send_email: 1,
      attachments: ["F-1"],
      in_reply_to: undefined,
      send_after: undefined,
    });
  });

  it("schedules with send_after and says when", async () => {
    const schedule = {
      sendAfter: "2026-12-03 09:00:00",
      label: "Thu, 3 Dec, 9:00 AM",
    };
    const onSent = vi.fn();
    await postEmail("Lead", "L-1", DRAFT, "<p>Hi</p>", {
      schedule,
      hooks: { onSent },
    });
    expect(call.mock.calls[0][1]).toMatchObject({
      send_after: "2026-12-03 09:00:00",
    });
    expect(toast.success).toHaveBeenCalledWith(
      "Email scheduled for Thu, 3 Dec, 9:00 AM",
      {
        action: undefined,
      }
    );
    expect(onSent).toHaveBeenCalledWith({
      doctype: "Lead",
      name: "L-1",
      communication: "COMM-1",
      sendAfter: "2026-12-03 09:00:00",
    });
  });

  it("offers View on the toast only with viewSent", async () => {
    await postEmail("Lead", "L-1", DRAFT, "<p>Hi</p>");
    expect(toast.success).toHaveBeenLastCalledWith("Email sent", {
      action: undefined,
    });

    const viewSent = vi.fn();
    await postEmail("Lead", "L-1", DRAFT, "<p>Hi</p>", { hooks: { viewSent } });
    const { action } = toast.success.mock.lastCall![1];
    expect(action.label).toBe("View");
    action.onClick();
    expect(viewSent).toHaveBeenCalledWith("Lead", "L-1");
  });

  it("restores the draft, reopens the writer and says why on a failure", async () => {
    call.mockRejectedValue({ messages: ["No outgoing email account"] });
    const onSent = vi.fn();
    openEmailAway("Lead", "L-1", "a@example.com");
    await postEmail("Lead", "L-1", DRAFT, "<p>Hi</p>", { hooks: { onSent } });

    expect(readEmailDraft("Lead", "L-1")).toEqual(DRAFT);
    expect(emailWriterState).toMatchObject({ name: "L-1", open: true });
    expect(toast.error).toHaveBeenCalledWith("No outgoing email account");
    expect(onSent).not.toHaveBeenCalled();
  });

  it("puts the failed body before a newer draft's", async () => {
    let fail!: (error: unknown) => void;
    call.mockReturnValue(new Promise((_, reject) => (fail = reject)));
    const sending = postEmail("Lead", "L-1", DRAFT, "<p>Hi</p>");
    saveEmailDraft("Lead", "L-1", {
      to: ["d@example.com"],
      content: "<p>Also</p>",
    });
    fail(new Error("Server down"));
    await sending;

    expect(readEmailDraft("Lead", "L-1")).toMatchObject({
      to: ["a@example.com", "b@example.com", "d@example.com"],
      content: "<p>Hi</p><p>Also</p>",
    });
  });

  it("leaves the writer on another record the reader moved to", async () => {
    let fail!: (error: unknown) => void;
    call.mockReturnValue(new Promise((_, reject) => (fail = reject)));
    openEmailAway("Lead", "L-1", "a@example.com");
    const sending = postEmail("Lead", "L-1", DRAFT, "<p>Hi</p>");
    openEmailAway("Lead", "L-2", "z@example.com");
    fail(new Error("Server down"));
    await sending;

    expect(emailWriterState).toMatchObject({ name: "L-2", open: true });
    expect(readEmailDraft("Lead", "L-1").content).toBe("<p>Hi</p>");
  });
});
