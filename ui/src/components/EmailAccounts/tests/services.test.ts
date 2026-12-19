import { describe, expect, it } from "vitest";
import {
  authKind,
  credentials,
  emptyForm,
  errorText,
  isConnectedResult,
  isReceiveOnlyResult,
  mailboxAddress,
  newAccount,
  oauthHelpLink,
  oauthMessage,
  reconnectable,
  saveErrorText,
  serviceOf,
  services,
  fieldErrors,
  validate,
} from "../services";
import type { AccountForm, EmailAccountDoc } from "../types";

const service = (name: string) => services.find((s) => s.service === name)!;
const form = (values: Partial<AccountForm> = {}): AccountForm => ({
  ...emptyForm(),
  email_account_name: "Support",
  email_id: "support@example.com",
  password: "secret",
  ...values,
});
const doc = (values: Partial<EmailAccountDoc> = {}) =>
  ({
    name: "Support",
    service: "GMail",
    auth_method: "Basic",
    enable_incoming: 1,
    enable_outgoing: 1,
    ...values,
  }) as EmailAccountDoc;

describe("newAccount", () => {
  it("fills in the provider's servers and routes the inbox to the host's doctype", () => {
    const account = newAccount(service("GMail"), form(), "HD Ticket");
    expect(account).toMatchObject({
      doctype: "Email Account",
      email_account_name: "Support",
      email_id: "support@example.com",
      service: "GMail",
      password: "secret",
      email_server: "imap.gmail.com",
      smtp_server: "smtp.gmail.com",
      use_imap: 1,
      enable_incoming: 1,
      imap_folder: [{ folder_name: "INBOX", append_to: "HD Ticket" }],
    });
  });

  it("never turns on incoming mail for a send-only provider", () => {
    const account = newAccount(
      service("Sendgrid"),
      form({ enable_incoming: true }),
      "ToDo",
    );
    expect(account).toMatchObject({
      enable_incoming: 0,
      use_imap: 0,
      imap_folder: [],
    });
  });

  it("gives Frappe Mail its API key and append_to, and no password", () => {
    const account = newAccount(
      service("Frappe Mail"),
      form({
        frappe_mail_site: "https://mail.example.com",
        api_key: "k",
        api_secret: "s",
      }),
      "ToDo",
    );
    expect(account).toMatchObject({
      api_key: "k",
      api_secret: "s",
      append_to: "ToDo",
      use_imap: 0,
    });
    expect(account).not.toHaveProperty("password");
  });

  it("stores a custom account's servers as Email Account values", () => {
    const account = newAccount(
      service(""),
      form({
        email_server: "imap.example.com",
        incoming_port: "993",
        use_ssl: true,
      }),
      "ToDo",
    );
    expect(account).toMatchObject({
      service: "",
      email_server: "imap.example.com",
      use_ssl: 1,
    });
    expect(account).not.toHaveProperty("append_to");
  });

  it("routes a domain account's mail to the host's doctype even if the domain uses POP", () => {
    const account = newAccount(
      service(""),
      form({ domain: "example.com" }),
      "ToDo",
    );
    expect(account).toMatchObject({
      domain: "example.com",
      append_to: "ToDo",
      imap_folder: [{ folder_name: "INBOX", append_to: "ToDo" }],
    });
  });
});

describe("emptyForm", () => {
  it("starts a new account on the usual ports and encryption, and keeps an existing one's", () => {
    expect(emptyForm()).toMatchObject({
      incoming_port: "993",
      smtp_port: "587",
      use_ssl: true,
      use_tls: true,
    });
    expect(
      emptyForm(
        doc({ incoming_port: 143, smtp_port: 25, use_ssl: 0, use_tls: 0 }),
      ),
    ).toMatchObject({
      incoming_port: "143",
      smtp_port: "25",
      use_ssl: false,
      use_tls: false,
    });
  });

  it("fills in a saved secret masked", () => {
    const account = doc({ password: "******", api_secret: "****" });
    expect(emptyForm(account)).toMatchObject({ password: "******", api_secret: "****" });
  });

  it("reads the host's extra Check fields off a saved account, and leaves a new one's unset", () => {
    const account = { ...doc(), create_lead_from_incoming_email: 1 } as EmailAccountDoc;
    expect(emptyForm(account, ["create_lead_from_incoming_email", "skip_spam"]).extra).toEqual({
      create_lead_from_incoming_email: true,
      skip_spam: false,
    });
    expect(emptyForm(undefined, ["create_lead_from_incoming_email"]).extra).toEqual({
      create_lead_from_incoming_email: null,
    });
    expect(emptyForm().extra).toEqual({});
  });
});

describe("credentials", () => {
  it("leaves out a secret left blank, so editing keeps the saved one", () => {
    expect(
      credentials(service("GMail"), form({ password: "" })),
    ).not.toHaveProperty("password");
    expect(credentials(service("Frappe Mail"), form())).not.toHaveProperty(
      "api_secret",
    );
  });

  it("saves the host's extra fields as Check values, for every kind of account", () => {
    const extra = { create_lead_from_incoming_email: true, skip_spam: false };
    expect(credentials(service("GMail"), form({ extra }))).toMatchObject({
      create_lead_from_incoming_email: 1,
      skip_spam: 0,
    });
    expect(credentials(service("Frappe Mail"), form({ extra }))).toMatchObject({
      create_lead_from_incoming_email: 1,
    });
  });

  it("leaves an extra field nobody set out of a new account, so the server applies its default", () => {
    const untouched = form({ extra: { create_lead_from_incoming_email: null } });
    expect(newAccount(service("GMail"), untouched, "")).not.toHaveProperty(
      "create_lead_from_incoming_email",
    );
  });
});

describe("fieldErrors", () => {
  it("names every missing field, in the order a submit reports them", () => {
    expect(
      fieldErrors(
        service("GMail"),
        form({ email_account_name: "", email_id: "nope", password: "" }),
      ).map((e) => e.field),
    ).toEqual(["email_account_name", "email_id", "password"]);
    expect(fieldErrors(service("GMail"), form())).toEqual([]);
  });
});

describe("validate", () => {
  it("names the first missing field", () => {
    expect(
      validate(service("GMail"), form({ email_account_name: " " })),
    ).toEqual({
      field: "email_account_name",
      message: "Account name is required",
    });
    expect(validate(service("GMail"), form({ email_id: "nope" }))).toEqual({
      field: "email_id",
      message: "Enter a valid email address",
    });
    expect(validate(service("GMail"), form({ password: "" }))).toEqual({
      field: "password",
      message: "App password is required",
    });
    expect(
      validate(service(""), form({ domain: "example.com", password: "" })),
    ).toEqual({ field: "password", message: "Password is required" });
    expect(
      validate(
        service("Frappe Mail"),
        form({ frappe_mail_site: "s", api_key: "k" }),
      ),
    ).toEqual({ field: "api_secret", message: "API secret is required" });
    expect(validate(service(""), form())).toEqual({
      field: "domain",
      message: "Pick an email domain or enter the server settings",
    });
    const servers = {
      email_server: "imap.example.com",
      smtp_server: "smtp.example.com",
    };
    expect(
      validate(service(""), form({ ...servers, email_server: "" })),
    ).toEqual({
      field: "email_server",
      message: "Incoming server is required",
    });
    expect(
      validate(service(""), form({ ...servers, smtp_server: "" })),
    ).toEqual({
      field: "smtp_server",
      message: "Outgoing server is required",
    });
    expect(
      validate(
        service(""),
        form({ ...servers, incoming_port: "", smtp_port: "" }),
      ),
    ).toBeUndefined();
  });

  it("asks a custom account only for the servers it uses", () => {
    expect(
      validate(
        service(""),
        form({ smtp_server: "smtp.example.com", enable_incoming: false }),
      ),
    ).toBeUndefined();
    expect(
      validate(
        service(""),
        form({ email_server: "imap.example.com", enable_outgoing: false }),
      ),
    ).toBeUndefined();
  });

  it("checks only the name and address of an OAuth account", () => {
    expect(
      validate(service("Frappe Mail"), form({ api_key: "" }), true, true),
    ).toBeUndefined();
    expect(
      validate(service(""), form({ email_account_name: " " }), true, true),
    ).toEqual({
      field: "email_account_name",
      message: "Account name is required",
    });
  });

  it("lets an edit keep its saved password", () => {
    expect(
      validate(service("GMail"), form({ password: "" }), true),
    ).toBeUndefined();
    expect(
      validate(
        service(""),
        form({ domain: "example.com", password: "" }),
        true,
      ),
    ).toBeUndefined();
  });
});

describe("account state", () => {
  it("tells a Frappe Cloud sign-in from an account's own OAuth app", () => {
    const oauth = (token_uri: string) =>
      doc({ auth_method: "OAuth", connected_app: "app", token_uri });
    expect(authKind(oauth("frappe-cloud-relay:microsoft"))).toBe("oauth");
    expect(authKind(oauth("https://login.example.com/token"))).toBe(
      "oauth-custom",
    );
    expect(authKind(doc())).toBe("password");
    expect(authKind(doc({ service: "Frappe Mail" }))).toBe("frappe-mail");
  });

  it("finds an account's provider, blank service being custom", () => {
    expect(serviceOf(doc({ service: "" })).kind).toBe("custom");
    expect(serviceOf(doc({ service: "Outlook.com" })).label).toBe("Outlook");
  });
});

describe("reconnectable", () => {
  it("reconnects a Frappe Cloud sign-in only while its service signs in in one click, an own OAuth app anywhere", () => {
    const outlook = { service: "Outlook.com" };
    expect(reconnectable({ ...outlook, authKind: "oauth" }, {})).toBe(false);
    expect(reconnectable({ ...outlook, authKind: "oauth-custom" }, {})).toBe(true);

    const oneClick = { "Outlook.com": { label: "Outlook", client_id: null } };
    expect(reconnectable({ ...outlook, authKind: "oauth" }, oneClick)).toBe(true);
    expect(reconnectable({ service: "GMail", authKind: "oauth" }, oneClick)).toBe(false);
    expect(reconnectable({ ...outlook, authKind: "password" }, oneClick)).toBe(false);
  });
});

describe("saveErrorText", () => {
  it("explains Microsoft's SMTP refusal, and passes other errors through", () => {
    const refused = { messages: ["Please check your email login credentials. 535 5.7.139 SmtpClientAuthentication is disabled for the Mailbox"] };
    const personal = { service: "Outlook.com", smtp_server: "smtp-mail.outlook.com" };
    expect(saveErrorText(personal, refused)).toBe(oauthMessage("smtp_disabled_personal", "microsoft"));
    expect(saveErrorText({ ...personal, smtp_server: "smtp.office365.com" }, refused)).toBe(
      oauthMessage("smtp_disabled", "microsoft"),
    );
    expect(saveErrorText({ service: "GMail", smtp_server: "smtp.gmail.com" }, refused)).toBe(refused.messages[0]);
    expect(saveErrorText(personal, { messages: ["Not permitted"] })).toBe("Not permitted");
  });
});

describe("errorText", () => {
  it("shows Frappe's server messages, else the error's own message", () => {
    expect(
      errorText(
        Object.assign(new Error("ValidationError"), {
          messages: ["Not permitted", "Ask your admin"],
        }),
      ),
    ).toBe("Not permitted Ask your admin");
    expect(
      errorText(Object.assign(new Error("Network error"), { messages: [] })),
    ).toBe("Network error");
    expect(errorText(undefined)).toBe("");
  });
});

describe("mailboxAddress", () => {
  it("keeps only an email address from the sign-in URL", () => {
    expect(mailboxAddress("sandeep@example.com")).toBe("sandeep@example.com");
    expect(mailboxAddress("<a href=x>y</a>")).toBeNull();
    expect(mailboxAddress("Click here sandeep@example.com")).toBeNull();
    expect(mailboxAddress(`${"a".repeat(243)}@example.com`)).toBeNull();
    expect(mailboxAddress(null)).toBeNull();
  });
});

describe("oauthMessage", () => {
  it("uses the provider's own words when it has them, else the general ones", () => {
    expect(oauthMessage("admin_approval", "microsoft")).toBe(
      "Your Microsoft 365 admin must approve Frappe first.",
    );
    expect(oauthMessage("admin_approval", "google")).toContain(
      "Google Workspace admin hasn't allowed Frappe yet",
    );
    expect(oauthMessage("imap_disabled", "yandex")).toContain(
      "Yandex Mail settings",
    );
    expect(oauthMessage("admin_approval", "yahoo")).toBe(
      "Your admin must approve Frappe first.",
    );
    expect(oauthMessage("missing_permission", "google")).toContain(
      "allow access to your mail",
    );
    expect(oauthMessage("admin_approval")).toBe(
      "Your admin must approve Frappe first.",
    );
    expect(oauthMessage("cancelled", "microsoft")).toBe("Sign-in was cancelled.");
    expect(oauthMessage("<b>x</b>", "microsoft")).toBe(
      "Couldn't connect. Please try again.",
    );
  });

  it("links to a help page only for the provider that has one", () => {
    expect(oauthHelpLink("smtp_disabled", "microsoft")).toContain(
      "learn.microsoft.com",
    );
    expect(oauthHelpLink("smtp_disabled", "google")).toBeUndefined();
    expect(oauthHelpLink("imap_disabled", "google")).toContain("mail.google.com");
    expect(oauthHelpLink("imap_disabled", "yandex")).toContain("mail.yandex.com");
    expect(oauthHelpLink("smtp_disabled")).toBeUndefined();
    expect(oauthHelpLink("cancelled", "microsoft")).toBeUndefined();
  });
});

describe("sign-in results", () => {
  it("counts only the results that added a mailbox as connected", () => {
    for (const result of ["connected", "connected_receive_only"]) {
      expect(isConnectedResult(result)).toBe(true);
    }
    for (const result of [
      "reconnected",
      "smtp_disabled",
      "cancelled",
      null,
      undefined,
    ]) {
      expect(isConnectedResult(result)).toBe(false);
    }
  });

  it("marks a mailbox added with sending off as receive-only", () => {
    expect(isReceiveOnlyResult("connected_receive_only")).toBe(true);
    expect(isReceiveOnlyResult("connected")).toBe(false);
  });
});
