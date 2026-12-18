export type AuthKind = "password" | "frappe-mail" | "oauth" | "oauth-custom";

/** An account's state, shown on its card in the list. */
export type AccountStatus = "active" | "needs-reconnect";

export interface EmailAccountDoc {
  name: string;
  email_account_name: string;
  email_id: string;
  service: string;
  auth_method: "Basic" | "OAuth";
  connected_app?: string;
  /** The Connected App's, read through `connected_app`. */
  token_uri?: string | null;
  connected_user?: string;
  backend_app_flow?: 0 | 1;
  enable_incoming: 0 | 1;
  enable_outgoing: 0 | 1;
  default_incoming: 0 | 1;
  default_outgoing: 0 | 1;
  domain?: string;
  email_server?: string;
  incoming_port?: string | number;
  smtp_server?: string;
  smtp_port?: string | number;
  use_ssl?: 0 | 1;
  use_starttls?: 0 | 1;
  use_tls?: 0 | 1;
  use_ssl_for_outgoing?: 0 | 1;
  frappe_mail_site?: string;
  api_key?: string;
  /** The saved secret masked as asterisks, one per character. */
  password?: string;
  api_secret?: string;
}

export interface EmailAccount extends EmailAccountDoc {
  authKind: AuthKind;
  status: AccountStatus;
}

export interface EmailService {
  /** Email Account `service` value; `""` is a custom IMAP/SMTP account. */
  service: string;
  label: string;
  logo?: string;
  kind: "password" | "frappe-mail" | "custom";
  /** Sends only, so incoming mail can't be turned on. */
  outgoingOnly?: boolean;
  help?: string;
  helpLink?: string;
}

/** The add/edit form; empty strings are fields the user left blank. */
export interface AccountForm {
  email_account_name: string;
  email_id: string;
  password: string;
  frappe_mail_site: string;
  api_key: string;
  api_secret: string;
  domain: string;
  email_server: string;
  incoming_port: string;
  smtp_server: string;
  smtp_port: string;
  use_ssl: boolean;
  use_starttls: boolean;
  use_tls: boolean;
  use_ssl_for_outgoing: boolean;
  enable_incoming: boolean;
  enable_outgoing: boolean;
  /** The host's own Check fields (`extraFields`), by fieldname; null on a new account until set. */
  extra: Record<string, boolean | null>;
}

export interface FieldError {
  field: keyof AccountForm;
  message: string;
}

/** A service `get_one_click_services` says this site signs in in one click now. */
export interface OneClickService {
  label: string;
  /** Google's, for a Google Workspace admin to allow the app; null for the others. */
  client_id: string | null;
}

/** A one-click sign-in this page landed back from, read from its URL. */
export interface SignInReturn {
  /** `email_oauth`: `connected`, `reconnected`, or the code of why it failed. */
  result: string;
  /** `email_oauth_mailbox`, when it is an email address. */
  mailbox: string | null;
  /** `email_oauth_provider`, the provider that picks the wording of a failure. */
  provider: string | null;
  /** The new mailbox's account, once the list holds it after a `connected` sign-in. */
  account?: EmailAccount;
  /** Why making that account the default failed. */
  error?: unknown;
  /** Whether this tab left to add a new mailbox, rather than to reconnect one. */
  started?: boolean;
}

export interface EmailAccountsController {
  accounts: EmailAccount[];
  /** The host's own Email Account Check fields the forms show. */
  extraFields: string[];
  /**
   * The sign-in this page landed back from, or null. Reading it takes the result out of the URL;
   * a new mailbox becomes the default incoming and outgoing account where none is.
   */
  signIn: SignInReturn | null;
  loading: boolean;
  /** Why the last `load()` failed, until one succeeds. */
  error: unknown;
  load(): Promise<void>;
  /** Resolves to the saved Email Account. */
  create(service: EmailService, form: AccountForm): Promise<EmailAccountDoc>;
  /** Saves `changes` on `account`, then renames it when `newName` differs. */
  update(
    account: EmailAccount,
    changes: Partial<EmailAccountDoc> & { password?: string },
    newName?: string,
  ): Promise<void>;
  /** Makes `name` the default incoming/outgoing account, or clears it with `null`. */
  setDefault(kind: "incoming" | "outgoing", name: string | null): Promise<void>;
  /**
   * Leaves the page for a new `service` mailbox's one-click sign-in; false, staying on the page,
   * when Frappe Cloud can't sign it in right now, so the form is the way to add it. With `email`,
   * the provider is asked to sign in with that address, and another one is not added.
   */
  connect(service: string, email?: string): Promise<boolean>;
  /**
   * Signs `account` in again and leaves the page: one-click sign-in for a Frappe Cloud one, its
   * own Connected App's flow, as `connected_user`, for any other OAuth account.
   */
  reconnect(account: EmailAccount): Promise<void>;
  pull(name: string): Promise<void>;
}
