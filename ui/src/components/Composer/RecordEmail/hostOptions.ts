import type { InjectionKey } from "vue";
import type { Recipient, RecipientSearch } from "../types";

/** What a sent (or scheduled) email hands to `onSent`. */
export interface EmailSent {
  doctype: string;
  name: string;
  /** The Communication the server made. */
  communication: string;
  /** Set for a scheduled email: when it goes, on the site's clock. */
  sendAfter?: string;
}

/** The person writing, as the minimized writer's avatar shows them. */
export interface EmailWriterUser {
  name: string;
  full_name?: string;
  user_image?: string | null;
}

/**
 * The app's hooks into the floating email writer; every one is optional.
 *
 * Schedule send needs the site's time zone, as the server reads `send_after` on the site's
 * clock: set frappe-ui's `setConfig("systemTimezone", …)` (and `localTimezone` for the user's
 * own), or run on a Frappe page whose `frappe.boot` has it. Without one, the writer offers
 * Send only.
 */
export interface EmailComposerHostOptions {
  /** The subject a new email starts with; an empty string or no hook falls back to the record's subject or title field, else its name. */
  subject?: (doctype: string, doc: Record<string, any>) => string;
  /** After the server took the email. */
  onSent?: (sent: EmailSent) => void;
  /** With it, the writer's header has an Open record button. */
  openRecord?: (doctype: string, name: string) => void;
  /** With it, the sent toast has a View action. */
  viewSent?: (doctype: string, name: string) => void;
  /** The accounts the user may send as, `label` being the account's name; two or more show a From row. Without it, the server picks. */
  senders?: () => Promise<Recipient[]> | Recipient[];
  /**
   * HTML a new email's body starts with; start it with an empty paragraph, such as
   * `<p></p><p>-- Ann</p>`, so the user writes above it. Found by its text, the signature never
   * counts as a draft or shows in a draft's preview. Read when the host mounts and on each open.
   */
  signature?: () => Promise<string> | string;
  /** The person writing; without it, the session user by id. */
  user?: () => EmailWriterUser;
  /** The To, Cc and Bcc lookup; without it, Frappe's contact list. */
  searchRecipients?: RecipientSearch;
  /** With it, the template picker has Create, which closes the picker and calls it with the doctype. */
  createTemplate?: (doctype: string) => void;
  /**
   * The given addresses that opted out of the record's emails. The writer names them under the
   * body and holds Send until they are removed. A failed read, an answer that is not a list, or
   * no answer in 10 seconds lets the email go.
   */
  unsubscribed?: (
    doctype: string,
    name: string,
    emails: string[]
  ) => Promise<string[]> | string[];
}

export const EmailComposerHostKey: InjectionKey<EmailComposerHostOptions> =
  Symbol("EmailComposerHost");
