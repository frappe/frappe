import { reactive, readonly } from "vue";
import {
  addressList,
  asEmailDraft,
  emailFields,
  type EmailDraft,
} from "./emailDraft";

/** The record the floating writer is on, whether it shows, and how many opens it has had. */
const state = reactive({ doctype: "", name: "", open: false, opens: 0 });
/** Each record's unsent email, kept for the session, so switching records loses nothing. */
const drafts = reactive(new Map<string, Partial<EmailDraft>>());
/** Bumped when a draft changes from outside its writer, which then redraws from the store. */
const revisions = reactive(new Map<string, number>());

export const emailWriterState = readonly(state);

/** Opens the writer on a record; `draft`'s fields go over a draft the record holds. */
export function openEmail(
  doctype: string,
  name: string,
  draft: Record<string, unknown> = {}
) {
  const fields = emailFields(draft);
  const stored = drafts.get(recordKey(doctype, name));
  if (stored && Object.keys(fields).length)
    replaceEmailDraft(doctype, name, { ...stored, ...fields });
  else if (!stored && Object.keys(fields).length)
    drafts.set(recordKey(doctype, name), fields);
  show(doctype, name);
}

/** Opens the writer on a record whose page is not on screen, as a list row's email button does. */
export function openEmailAway(
  doctype: string,
  name: string,
  to: string | string[]
) {
  const addresses = addressList(to);
  if (drafts.has(recordKey(doctype, name)))
    addRecipients(doctype, name, addresses);
  else if (addresses.length)
    drafts.set(recordKey(doctype, name), { to: addresses });
  show(doctype, name);
}

/** Adds the addresses to the To of an unsent draft the record holds; the rest of it stays. */
export function addRecipients(doctype: string, name: string, to: string[]) {
  const stored = drafts.get(recordKey(doctype, name));
  if (!stored) return;
  const before = stored.to ?? [];
  const next = addressList([...before, ...to]);
  if (next.length > before.length)
    replaceEmailDraft(doctype, name, { ...stored, to: next });
}

/** Hides the writer; the record's draft stays. */
export function closeEmail() {
  state.open = false;
}

export function isEmailOpenOn(doctype: string, name: string) {
  return state.open && state.doctype === doctype && state.name === name;
}

/** The fields the record's draft holds, or undefined when it holds none. */
export function storedEmailDraft(
  doctype: string,
  name: string
): Partial<EmailDraft> | undefined {
  return drafts.get(recordKey(doctype, name));
}

export function readEmailDraft(doctype: string, name: string): EmailDraft {
  return asEmailDraft(storedEmailDraft(doctype, name) ?? {});
}

/** The writer's own save: the draft changes, the writer stays as it is. */
export function saveEmailDraft(
  doctype: string,
  name: string,
  draft: Partial<EmailDraft>
) {
  drafts.set(recordKey(doctype, name), draft);
}

/** Sets a draft from outside its writer; an open writer redraws with it. */
export function replaceEmailDraft(
  doctype: string,
  name: string,
  draft: Partial<EmailDraft>
) {
  const key = recordKey(doctype, name);
  drafts.set(key, draft);
  revisions.set(key, (revisions.get(key) ?? 0) + 1);
}

export function clearEmailDraft(doctype: string, name: string) {
  drafts.delete(recordKey(doctype, name));
}

export function emailDraftRevision(doctype: string, name: string): number {
  return revisions.get(recordKey(doctype, name)) ?? 0;
}

function show(doctype: string, name: string) {
  Object.assign(state, { doctype, name, open: true, opens: state.opens + 1 });
}

function recordKey(doctype: string, name: string) {
  return JSON.stringify([doctype, name]);
}
