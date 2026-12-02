import { sessionUser } from "../../../utils/session";
import type { EmailDraft } from "./emailDraft";

type StoredDrafts = [string, Partial<EmailDraft>][];

/** Each user's unsent emails in the browser, so a reload loses none. Attachments keep only their File records. */
const KEY = `framework-ui-email-drafts:${sessionUser() ?? ""}`;

/** The drafts the browser kept; none when storage is blocked or holds something else. */
export function recallEmailDrafts(): StoredDrafts {
  try {
    const stored = JSON.parse(localStorage.getItem(KEY) ?? "[]");
    return Array.isArray(stored) ? stored.filter(isStoredDraft) : [];
  } catch {
    return [];
  }
}

/** A blocked or full storage keeps the drafts for this tab only. */
export function rememberEmailDrafts(drafts: Map<string, Partial<EmailDraft>>) {
  try {
    if (drafts.size) localStorage.setItem(KEY, JSON.stringify([...drafts]));
    else localStorage.removeItem(KEY);
  } catch {
    // The drafts stay in memory.
  }
}

function isStoredDraft(entry: unknown): entry is StoredDrafts[number] {
  return (
    Array.isArray(entry) &&
    typeof entry[0] === "string" &&
    typeof entry[1] === "object" &&
    entry[1] !== null
  );
}
