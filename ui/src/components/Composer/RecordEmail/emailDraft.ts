import type { UploadedFile } from "../types";

/** A record's unsent email, as the writer keeps it between opens. */
export interface EmailDraft {
  /** `""` lets the server pick the sender. */
  from: string;
  to: string[];
  cc: string[];
  bcc: string[];
  subject: string;
  content: string;
  attachments: UploadedFile[];
  /** The Communication this answers, `""` if none. */
  inReplyTo: string;
  /** The answered email as the editor quotes it under the body, `""` if none. */
  quoted: string;
}

export function emptyEmailDraft(): EmailDraft {
  return {
    from: "",
    to: [],
    cc: [],
    bcc: [],
    subject: "",
    content: "",
    attachments: [],
    inReplyTo: "",
    quoted: "",
  };
}

/** Any stored or host-given value as a full draft; addresses may come comma separated. */
export function asEmailDraft(raw: Record<string, unknown>): EmailDraft {
  return { ...emptyEmailDraft(), ...emailFields(raw) };
}

/** Only the keys `raw` carries, each normalised; the rest of a draft is left alone. */
export function emailFields(raw: Record<string, unknown>): Partial<EmailDraft> {
  const fields: Partial<EmailDraft> = {};
  for (const key of [
    "from",
    "subject",
    "content",
    "inReplyTo",
    "quoted",
  ] as const)
    if (typeof raw[key] === "string") fields[key] = raw[key] as string;
  for (const key of ["to", "cc", "bcc"] as const)
    if (raw[key] !== undefined) fields[key] = addressList(raw[key]);
  if (Array.isArray(raw.attachments))
    fields.attachments = raw.attachments as UploadedFile[];
  return fields;
}

/** No text or media in the HTML. */
export function isBlankHtml(html: string) {
  if (!html) return true;
  const doc = new DOMParser().parseFromString(html, "text/html");
  if (doc.querySelector("img, video, iframe, embed, object")) return false;
  return (doc.body.textContent ?? "").trim() === "";
}

/** Only the body counts: a draft seeded with To and a subject is still blank. */
export function isBlankEmailDraft({ content, attachments }: EmailDraft) {
  return isBlankHtml(content) && !attachments.length;
}

/** The body holds more than a fresh open's (a signature, say), or the draft has attachments. */
export function hasOwnBody(draft: EmailDraft, fresh: EmailDraft) {
  if (draft.attachments.length) return true;
  if (isBlankHtml(draft.content)) return false;
  if (isBlankHtml(fresh.content)) return true;
  return textOf(draft.content) !== textOf(fresh.content);
}

/** No body of its own under the headers a fresh open gives; the sender does not count. */
export function isFreshEmailDraft(draft: EmailDraft, fresh: EmailDraft) {
  const same = (key: "to" | "cc" | "bcc") =>
    draft[key].join() === fresh[key].join();
  return (
    !hasOwnBody(draft, fresh) &&
    draft.subject === fresh.subject &&
    draft.inReplyTo === fresh.inReplyTo &&
    draft.quoted === fresh.quoted &&
    same("to") &&
    same("cc") &&
    same("bcc")
  );
}

/** Text or media of its own in the body, a `.signature` left out, or an attachment; headers do not count. */
export function hasDraftBody({ content, attachments }: EmailDraft) {
  if (attachments.length) return true;
  const body = new DOMParser().parseFromString(content || "", "text/html").body;
  for (const signature of Array.from(body.querySelectorAll(".signature")))
    signature.remove();
  return !isBlankHtml(body.innerHTML);
}

/** The body's first line of text, the signature left out, as the minimized writer shows it. */
export function draftPreview(html: string): string {
  const body = new DOMParser().parseFromString(html || "", "text/html").body;
  for (const signature of Array.from(body.querySelectorAll(".signature")))
    signature.remove();
  const blocks = body.children.length ? Array.from(body.children) : [body];
  const line = blocks.map((block) => block.textContent?.trim()).find(Boolean);
  return line ? `${line.replace(/[.\s]+$/, "")}...` : "";
}

function textOf(html: string) {
  const doc = new DOMParser().parseFromString(html, "text/html");
  return (doc.body.textContent ?? "").replace(/\s+/g, "");
}

/** The failed post's body first, then the newer draft's; the newer draft keeps its own headers. */
export function mergeEmailDrafts(
  failed: EmailDraft,
  current: EmailDraft
): EmailDraft {
  const names = new Set(failed.attachments.map((file) => file.name));
  const thread = current.inReplyTo ? current : failed;
  return {
    from: current.from || failed.from,
    to: distinct([...failed.to, ...current.to]),
    cc: distinct([...failed.cc, ...current.cc]),
    bcc: distinct([...failed.bcc, ...current.bcc]),
    subject: current.subject || failed.subject,
    content: [failed.content, current.content]
      .filter((html) => !isBlankHtml(html))
      .join(""),
    attachments: [
      ...failed.attachments,
      ...current.attachments.filter((file) => !names.has(file.name)),
    ],
    inReplyTo: thread.inReplyTo,
    quoted: thread.quoted,
  };
}

/** Bare addresses from a list or a delimited string; `Name <address>` reads as the address. */
export function addressList(value: unknown): string[] {
  const parts = Array.isArray(value)
    ? value
    : typeof value === "string"
    ? splitAddresses(value)
    : [];
  const strings = parts.filter(
    (part): part is string => typeof part === "string"
  );
  return distinct(
    strings.map(bareAddress).filter((address) => address.includes("@"))
  );
}

// A comma, semicolon or newline ends an address, except inside a quoted name or angle brackets.
function splitAddresses(text: string) {
  return text.match(/(?:"[^"\n]*"|<[^>\n]*>|[^,;\n])+/g) ?? [];
}

// An unclosed bracket still marks the address.
function bareAddress(address: string) {
  const angled = /<([^<>]*)>?\s*$/.exec(address);
  return (angled ? angled[1] : address).trim();
}

function distinct(addresses: string[]) {
  const seen = new Set<string>();
  return addresses.filter((address) => {
    const key = address.toLowerCase();
    if (!address || seen.has(key)) return false;
    seen.add(key);
    return true;
  });
}
