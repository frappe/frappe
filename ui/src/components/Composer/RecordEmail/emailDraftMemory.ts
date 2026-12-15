import type { EmailDraft } from "./emailDraft";

/** A record's draft as the browser keeps it. */
export interface StoredEmailDraft {
  user: string;
  doctype: string;
  name: string;
  /** Undefined when the draft was removed. */
  draft?: Partial<EmailDraft>;
}

const PREFIX = "framework-ui-email-draft:";
const SAVE_DELAY = 500;
const MAX_AGE = 30 * 24 * 60 * 60 * 1000;
const MAX_DRAFTS = 50;

/** Drafts that wait for the save delay, by storage key. */
const pending = new Map<string, Partial<EmailDraft>>();
let timer: ReturnType<typeof setTimeout> | undefined;

addEventListener("pagehide", flushEmailDrafts);

/**
 * The user's unsent emails that the browser kept, one key for each record, so a reload loses
 * none. Drafts older than 30 days, and all but the newest 50, are removed. None when storage is
 * blocked.
 */
export function recallEmailDrafts(user: string): StoredEmailDraft[] {
  const kept: (StoredEmailDraft & { key: string; savedAt: number })[] = [];
  for (const key of storageKeys()) {
    const stored = readKey(key);
    if (stored?.user !== user) continue;
    if (stored.draft && Date.now() - stored.savedAt < MAX_AGE)
      kept.push({ ...stored, key });
    else removeKey(key);
  }
  kept.sort((a, b) => b.savedAt - a.savedAt);
  kept.slice(MAX_DRAFTS).forEach(({ key }) => removeKey(key));
  return kept.slice(0, MAX_DRAFTS);
}

/**
 * Keeps the record's draft for the user, or removes it when `draft` is undefined. A save waits
 * 500ms for more changes, and the page hiding writes it at once. A failed save removes the older
 * copy, so a reload never brings back a draft that was sent. Attachments keep only their File
 * records.
 */
export function rememberEmailDraft({
  user,
  doctype,
  name,
  draft,
}: StoredEmailDraft) {
  const key = PREFIX + JSON.stringify([user, doctype, name]);
  if (!draft) {
    pending.delete(key);
    removeKey(key);
    return;
  }
  pending.set(key, draft);
  timer ??= setTimeout(flushEmailDrafts, SAVE_DELAY);
}

/** Calls `listener` when another tab saves or removes a draft. */
export function onStoredEmailDraft(
  listener: (stored: StoredEmailDraft) => void
) {
  addEventListener("storage", (event) => {
    if (event.storageArea !== localStorage || !event.key) return;
    const stored = parseKey(event.key);
    if (!stored) return;
    const draft = event.newValue
      ? parseValue(event.newValue)?.draft
      : undefined;
    listener({ ...stored, draft });
  });
}

export function flushEmailDrafts() {
  clearTimeout(timer);
  timer = undefined;
  for (const [key, draft] of pending) {
    try {
      localStorage.setItem(key, JSON.stringify({ savedAt: Date.now(), draft }));
    } catch {
      removeKey(key);
    }
  }
  pending.clear();
}

function storageKeys(): string[] {
  try {
    const keys = Array.from({ length: localStorage.length }, (_, i) =>
      localStorage.key(i)
    );
    return keys.filter((key): key is string =>
      Boolean(key?.startsWith(PREFIX))
    );
  } catch {
    return [];
  }
}

function readKey(key: string) {
  const record = parseKey(key);
  if (!record) return undefined;
  let value: string | null;
  try {
    value = localStorage.getItem(key);
  } catch {
    return undefined;
  }
  const stored = value ? parseValue(value) : undefined;
  return { ...record, draft: stored?.draft, savedAt: stored?.savedAt ?? 0 };
}

function removeKey(key: string) {
  try {
    localStorage.removeItem(key);
  } catch {
    // Blocked storage holds nothing to remove.
  }
}

function parseKey(key: string) {
  if (!key.startsWith(PREFIX)) return undefined;
  const parts = parseJson(key.slice(PREFIX.length));
  const valid =
    Array.isArray(parts) &&
    parts.length === 3 &&
    parts.every((part) => typeof part === "string");
  return valid
    ? { user: parts[0], doctype: parts[1], name: parts[2] }
    : undefined;
}

function parseValue(value: string) {
  const stored = parseJson(value);
  const valid =
    typeof stored?.savedAt === "number" &&
    typeof stored.draft === "object" &&
    stored.draft !== null;
  return valid
    ? (stored as { savedAt: number; draft: Partial<EmailDraft> })
    : undefined;
}

function parseJson(text: string): any {
  try {
    return JSON.parse(text);
  } catch {
    return undefined;
  }
}
