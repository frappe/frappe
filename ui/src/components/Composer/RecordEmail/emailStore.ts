import {
  reactive,
  readonly,
  ref,
  shallowReactive,
  type FunctionalComponent,
} from "vue";
import {
  addressList,
  asEmailDraft,
  draftPreview,
  emailFields,
  hasOwnBody,
  type EmailDraft,
} from "./emailDraft";
import { sessionUser } from "../../../utils/session";
import {
  onStoredEmailDraft,
  recallEmailDrafts,
  rememberEmailDraft,
} from "./emailDraftMemory";

/**
 * The record the writer is on, whether it shows, and how many opens it has had. `floating`
 * keeps it out of the record page's dock. `templatesAsked` waits for the writer to show its
 * template picker.
 */
const state = reactive({
  doctype: "",
  name: "",
  open: false,
  opens: 0,
  floating: true,
  templatesAsked: false,
});
/**
 * Each record's unsent email for the signed-in user, kept in the browser, so switching records or
 * a reload loses nothing. Read it through `userDrafts()`.
 */
const drafts = reactive(new Map<string, Partial<EmailDraft>>());
/** The user `drafts` belongs to; undefined before the first read. */
let draftsUser: string | null | undefined;
/** Bumped when a draft changes from outside its writer, which then redraws from the store. */
const revisions = reactive(new Map<string, number>());

// Another tab's save or send changes the draft here too, and an open writer redraws with it.
onStoredEmailDraft(({ user, doctype, name, draft }) => {
  if (user !== draftsUser) return;
  const key = recordKey(doctype, name);
  if (draft) drafts.set(key, draft);
  else drafts.delete(key);
  bump(key);
});

/** A mounted record page's place for the writer, and what the page adds to the docked pill. */
export interface EmailDock {
  element: HTMLElement;
  pillActions: FunctionalComponent;
}

/** The docks of each record's mounted pages; the newest one takes the writer. */
const docks = shallowReactive(new Map<string, EmailDock[]>());
/** The host's signature, which the store leaves out of a draft's body. */
const signature = ref("");

export const emailWriterState = readonly(state);

/**
 * Opens the writer on a record; `draft`'s fields go over a draft the record holds. On the record's
 * page it docks; a writer already open on the record stays where it is.
 */
export function openEmail(
  doctype: string,
  name: string,
  draft: Record<string, unknown> = {}
) {
  const fields = emailFields(draft);
  const stored = storedEmailDraft(doctype, name);
  if (stored && Object.keys(fields).length)
    setEmailDraft(doctype, name, { ...stored, ...fields });
  else if (!stored && Object.keys(fields).length)
    saveEmailDraft(doctype, name, fields);
  const floating = isEmailOpenOn(doctype, name)
    ? state.floating
    : !hasEmailDock(doctype, name);
  show(doctype, name, floating);
}

/** Opens the writer on a record, as `openEmail` does, with its template picker showing. */
export function openEmailTemplates(
  doctype: string,
  name: string,
  draft: Record<string, unknown> = {}
) {
  openEmail(doctype, name, draft);
  state.templatesAsked = true;
}

/** The writer on the record takes the template picker `openEmailTemplates` asked for. */
export function takeTemplatesAsk(doctype: string, name: string): boolean {
  if (!state.templatesAsked || !isEmailOpenOn(doctype, name)) return false;
  state.templatesAsked = false;
  return true;
}

/** Opens the writer on a record whose page is not on screen, as a list row's email button does. */
export function openEmailAway(
  doctype: string,
  name: string,
  to: string | string[]
) {
  const addresses = addressList(to);
  if (storedEmailDraft(doctype, name)) addRecipients(doctype, name, addresses);
  else if (addresses.length) saveEmailDraft(doctype, name, { to: addresses });
  show(doctype, name, true);
}

/** The record's unsent email, or undefined when it holds none. */
export function getEmailDraft(
  doctype: string,
  name: string
): EmailDraft | undefined {
  const stored = storedEmailDraft(doctype, name);
  return stored && asEmailDraft(stored);
}

/**
 * Sets the record's unsent email without opening the writer, as an import of an app's older
 * drafts does; the given fields are the whole draft. An open writer redraws with it.
 */
export function setEmailDraft(
  doctype: string,
  name: string,
  draft: Partial<EmailDraft>
) {
  saveEmailDraft(doctype, name, emailFields(draft));
  bump(recordKey(doctype, name));
}

/** The first line of the record's draft, the signature left out, as a pill shows it; "" for none. */
export function emailDraftPreview(doctype: string, name: string): string {
  const stored = storedEmailDraft(doctype, name);
  return stored ? draftPreview(stored.content ?? "", emailSignature()) : "";
}

/** Adds the addresses to the To of an unsent draft the record holds; the rest of it stays. */
export function addRecipients(doctype: string, name: string, to: string[]) {
  const stored = storedEmailDraft(doctype, name);
  if (!stored) return;
  const before = stored.to ?? [];
  const next = addressList([...before, ...to]);
  if (next.length > before.length)
    setEmailDraft(doctype, name, { ...stored, to: next });
}

/** Hides the writer; the record's draft stays. */
export function closeEmail() {
  state.open = false;
  state.templatesAsked = false;
}

export function isEmailOpenOn(doctype: string, name: string) {
  return state.open && state.doctype === doctype && state.name === name;
}

/** Moves the open writer out of its record page into a floating window. */
export function popOutEmail() {
  state.floating = true;
}

/** Moves the open writer back into its record page. */
export function dockEmail() {
  state.floating = false;
}

/** The record's page is on screen and docks its writer in `dock.element`. */
export function addEmailDock(doctype: string, name: string, dock: EmailDock) {
  const key = recordKey(doctype, name);
  docks.set(key, [...(docks.get(key) ?? []), dock]);
}

/** The record's page closed; the writer decides whether it closes too. */
export function removeEmailDock(
  doctype: string,
  name: string,
  element: HTMLElement
) {
  const key = recordKey(doctype, name);
  const rest = (docks.get(key) ?? []).filter((one) => one.element !== element);
  if (rest.length) docks.set(key, rest);
  else docks.delete(key);
}

export function emailDock(
  doctype: string,
  name: string
): EmailDock | undefined {
  return docks.get(recordKey(doctype, name))?.at(-1);
}

export function hasEmailDock(doctype: string, name: string) {
  return docks.has(recordKey(doctype, name));
}

/**
 * The record holds an unsent email with a body of its own, as a page's own Email button may show.
 * To, the subject and the host's signature do not count.
 */
export function hasEmailDraft(doctype: string, name: string) {
  const stored = storedEmailDraft(doctype, name);
  return Boolean(stored) && hasOwnBody(asEmailDraft(stored!), emailSignature());
}

/** The host's signature as last loaded; "" before it loads or without one. */
export function emailSignature() {
  return signature.value;
}

/** Reads the host's signature again; a failed read keeps the last one. */
export async function loadEmailSignature(
  hook?: () => Promise<string> | string
) {
  try {
    signature.value = (hook ? await hook() : "") ?? "";
  } catch {
    // The writer opens with the signature it had.
  }
}

/** The fields the record's draft holds, or undefined when it holds none. */
export function storedEmailDraft(
  doctype: string,
  name: string
): Partial<EmailDraft> | undefined {
  return userDrafts().get(recordKey(doctype, name));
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
  userDrafts().set(recordKey(doctype, name), draft);
  remember(doctype, name, draft);
}

export function clearEmailDraft(doctype: string, name: string) {
  userDrafts().delete(recordKey(doctype, name));
  remember(doctype, name, undefined);
}

export function emailDraftRevision(doctype: string, name: string): number {
  return revisions.get(recordKey(doctype, name)) ?? 0;
}

function show(doctype: string, name: string, floating: boolean) {
  Object.assign(state, {
    doctype,
    name,
    open: true,
    opens: state.opens + 1,
    floating,
    templatesAsked: false,
  });
}

/** The session user's drafts, read from the browser again when the user changes. */
function userDrafts() {
  const user = sessionUser();
  if (user === draftsUser) return drafts;
  draftsUser = user;
  drafts.clear();
  for (const stored of user ? recallEmailDrafts(user) : [])
    drafts.set(recordKey(stored.doctype, stored.name), stored.draft!);
  return drafts;
}

// Without a signed-in user, drafts stay in the tab.
function remember(
  doctype: string,
  name: string,
  draft: Partial<EmailDraft> | undefined
) {
  if (draftsUser)
    rememberEmailDraft({ user: draftsUser, doctype, name, draft });
}

function bump(key: string) {
  revisions.set(key, (revisions.get(key) ?? 0) + 1);
}

function recordKey(doctype: string, name: string) {
  return JSON.stringify([doctype, name]);
}
