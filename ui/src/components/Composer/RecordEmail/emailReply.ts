import { dayjsLocal } from "frappe-ui";
import type { EmailActivity } from "../../ActivityTimeline/types";
import { translate as __ } from "../../../utils/translate";
import { addressList, type EmailDraft } from "./emailDraft";

type ReplyFields = Pick<EmailDraft, "to" | "cc" | "bcc" | "subject">;

// Desk v1's clip, so a long thread does not bloat every reply.
const QUOTE_LIMIT = 20 * 1024;

/** The draft fields of a Reply (or Reply all, `all`) to `email`: headers, thread and quote. */
export function replyDraft(
  email: EmailActivity,
  user: string,
  all = false
): Partial<EmailDraft> {
  return {
    ...replyFill(email.data, user, all),
    inReplyTo: email.data.name,
    quoted: quoteEmail(email.data, email.timestamp),
  };
}

/** Desk v1's reply: to the sender, or to the recipients of the user's own email; `all` adds Cc. */
export function replyFill(
  email: EmailActivity["data"],
  user: string,
  all: boolean
): ReplyFields {
  const sender = addressList(email.sender);
  const mine = same(sender[0], user);
  const recipients = addressList(email.to);
  const to = mine ? recipients : sender;
  const others = [...(mine ? [] : recipients), ...addressList(email.cc)];
  return {
    to,
    cc: all
      ? others.filter(
          (one) => !same(one, user) && !to.some((t) => same(t, one))
        )
      : [],
    bcc: all ? addressList(email.bcc) : [],
    subject: replySubject(email.subject ?? ""),
  };
}

/** Desk v1 adds "Re:" only when the subject does not already start with it. */
export function replySubject(subject: string) {
  if (subject.split(":")[0].trim().toLowerCase() === "re") return subject;
  return __("Re: {0}", [subject]);
}

/** Quoted as desk v1 quotes it, an "On … wrote:" line over the plain text, built as text nodes. */
export function quoteEmail(
  email: EmailActivity["data"],
  timestamp?: string
): string {
  const doc = document.implementation.createHTMLDocument("");
  const line = doc.createElement("p");
  line.textContent = attribution(email.sender, timestamp);
  const text = doc.createElement("p");
  plainText(email.content ?? "")
    .slice(0, QUOTE_LIMIT)
    .split("\n")
    .forEach((part, index) => {
      if (index) text.append(doc.createElement("br"));
      text.append(part);
    });
  doc.body.append(line, text);
  return doc.body.innerHTML;
}

// A row just sent has no time yet.
function attribution(sender: string, timestamp?: string) {
  if (!timestamp) return __("{0} wrote:", [sender]);
  return __("On {0}, {1} wrote:", [
    dayjsLocal(timestamp).format("LLL"),
    sender,
  ]);
}

// Desk v1's html2text: block ends and breaks become newlines, and at most one blank line survives.
function plainText(html: string) {
  const marked = html
    .replace(/<\/(div|p)>/gi, "<br></$1>")
    .replace(/<br\s*\/?>/gi, "\n");
  const doc = new DOMParser().parseFromString(marked, "text/html");
  for (const node of Array.from(doc.querySelectorAll("style, script")))
    node.remove();
  return (doc.body.textContent ?? "").replace(/\n{3,}/g, "\n\n").trim();
}

function same(one: string | undefined, other: string) {
  return (
    Boolean(one) && one!.trim().toLowerCase() === other.trim().toLowerCase()
  );
}
