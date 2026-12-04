import { call, toast } from "frappe-ui";
import { useTelemetry } from "../../../telemetry";
import { translate as __ } from "../../../utils/translate";
import {
  isBlankEmailDraft,
  mergeEmailDrafts,
  type EmailDraft,
} from "./emailDraft";
import {
  clearEmailDraft,
  closeEmail,
  emailWriterState,
  isEmailOpenOn,
  openEmail,
  readEmailDraft,
  replaceEmailDraft,
  storedEmailDraft,
} from "./emailStore";
import type { EmailComposerHostOptions } from "./hostOptions";

const MAKE = "frappe.core.doctype.communication.email.make";

/** When a scheduled email goes: `sendAfter` on the site's clock, `label` as the reader reads it. */
export interface EmailSchedule {
  sendAfter: string;
  label: string;
}

/**
 * Closes the writer and sends `message`, the body with any quote under it. A failure puts the draft
 * back, before any newer one, and reopens it unless the writer moved to another record.
 */
export async function postEmail(
  doctype: string,
  name: string,
  draft: EmailDraft,
  message: string,
  options: { schedule?: EmailSchedule; hooks?: EmailComposerHostOptions } = {}
) {
  const { schedule, hooks = {} } = options;
  clearEmailDraft(doctype, name);
  if (isEmailOpenOn(doctype, name)) closeEmail();
  let communication: string;
  try {
    ({ name: communication } = await call<{ name: string }>(
      MAKE,
      makeArgs(doctype, name, draft, message, schedule)
    ));
  } catch (error) {
    restore(doctype, name, draft);
    toast.error(errorMessage(error));
    return;
  }
  sentToast(doctype, name, schedule, hooks);
  track(doctype, draft, schedule);
  hooks.onSent?.({
    doctype,
    name,
    communication,
    sendAfter: schedule?.sendAfter,
  });
}

export function makeArgs(
  doctype: string,
  name: string,
  draft: EmailDraft,
  message: string,
  schedule?: EmailSchedule
) {
  return {
    doctype,
    name,
    content: message,
    subject: draft.subject,
    recipients: draft.to.join(", "),
    cc: draft.cc.join(", "),
    bcc: draft.bcc.join(", "),
    sender: draft.from || undefined,
    send_email: 1,
    attachments: draft.attachments.map((file) => file.name),
    in_reply_to: draft.inReplyTo || undefined,
    send_after: schedule?.sendAfter,
  };
}

function sentToast(
  doctype: string,
  name: string,
  schedule: EmailSchedule | undefined,
  { viewSent }: EmailComposerHostOptions
) {
  const message = schedule
    ? __("Email scheduled for {0}", [schedule.label])
    : __("Email sent");
  const action = viewSent
    ? { label: __("View"), onClick: () => viewSent(doctype, name) }
    : undefined;
  toast.success(message, { action });
}

// The event names the apps' own email editors sent, so their numbers carry on.
function track(doctype: string, draft: EmailDraft, schedule?: EmailSchedule) {
  const { capture } = useTelemetry();
  if (draft.attachments.length) capture("email_attachments_added");
  capture(schedule ? "email_scheduled" : "email_sent", { doctype });
}

// A newer draft in the record keeps its text after the failed one.
function restore(doctype: string, name: string, failed: EmailDraft) {
  const current = readEmailDraft(doctype, name);
  const newer = storedEmailDraft(doctype, name) && !isBlankEmailDraft(current);
  replaceEmailDraft(
    doctype,
    name,
    newer ? mergeEmailDrafts(failed, current) : { ...failed }
  );
  const elsewhere = emailWriterState.open && !isEmailOpenOn(doctype, name);
  if (!elsewhere) openEmail(doctype, name);
}

function errorMessage(error: unknown): string {
  const { messages, message } = (error ?? {}) as {
    messages?: string[];
    message?: string;
  };
  return messages?.[0] || message || __("The email was not sent");
}
