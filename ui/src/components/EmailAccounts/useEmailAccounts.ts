import { reactive, watch } from "vue";
import { call, createListResource, createResource } from "frappe-ui";
import {
  authKind,
  isConnectedResult,
  mailboxAddress,
  markSignInStarted,
  missingDefaults,
  newAccount,
  takeSignInStarted,
} from "./services";
import type {
  EmailAccount,
  EmailAccountDoc,
  EmailAccountsController,
  SignInReturn,
} from "./types";

const SIGN_IN_PARAMS = ["email_oauth", "email_oauth_mailbox", "email_oauth_provider"];

const FIELDS = [
  "name",
  "email_account_name",
  "email_id",
  "service",
  "auth_method",
  "connected_app",
  "connected_app.token_uri as token_uri",
  "connected_user",
  "backend_app_flow",
  "enable_incoming",
  "enable_outgoing",
  "default_incoming",
  "default_outgoing",
  "domain",
  "email_server",
  "incoming_port",
  "smtp_server",
  "smtp_port",
  "use_ssl",
  "use_starttls",
  "use_tls",
  "use_ssl_for_outgoing",
  "frappe_mail_site",
  "api_key",
  "password",
  "api_secret",
];

/**
 * The services this site signs in in one click now, as `OneClickService`s; empty off Frappe Cloud V2.
 * Every caller shares one resource, refetched on each call.
 */
export function useOneClick() {
  return createResource({
    url: "frappe.integrations.frappe_providers.email_oauth.get_one_click_services",
    cache: "one_click_email_services",
    auto: true,
    initialData: {},
  });
}

/**
 * Data behind `EmailAccounts`: reads and writes Email Account through a list resource.
 * `doctype` is what incoming mail is appended to; `extraFields` are the host's own Check fields.
 */
export function useEmailAccounts(
  doctype: string,
  extraFields: string[] = [],
): EmailAccountsController {
  // the panel shows failures itself, so none reach the host's fallback error handler
  const list = createListResource({
    doctype: "Email Account",
    fields: [...FIELDS, ...extraFields],
    orderBy: "creation desc",
    onError() {},
    insert: { onError() {} },
    setValue: { onError() {} },
  });
  // `pageLength: 0` falls back to 20 when passed in; set here, it lists every account
  list.update({ pageLength: 0 });
  let seq = 0;

  function here() {
    const url = new URL(window.location.href);
    SIGN_IN_PARAMS.forEach((param) => url.searchParams.delete(param));
    return url.pathname + url.search;
  }

  function takeSignIn(): SignInReturn | null {
    const url = new URL(window.location.href);
    const result = url.searchParams.get("email_oauth");
    if (!result) return null;
    const signIn = {
      result,
      mailbox: mailboxAddress(url.searchParams.get("email_oauth_mailbox")),
      provider: url.searchParams.get("email_oauth_provider"),
    };
    SIGN_IN_PARAMS.forEach((param) => url.searchParams.delete(param));
    window.history.replaceState(window.history.state, "", url);
    return signIn;
  }

  function initiate(args: Record<string, string>): Promise<string | null> {
    return call(
      "frappe.integrations.frappe_providers.email_oauth.initiate_mailbox_connect",
      {
        ...args,
        redirect_to: here(),
        target_doctype: doctype,
      },
    );
  }

  async function load() {
    const mine = ++seq;
    controller.loading = true;
    try {
      await list.reload();
      const docs: EmailAccountDoc[] = list.data ?? [];
      const accounts = await Promise.all(
        docs.map(async (doc): Promise<EmailAccount> => {
          const hasToken =
            doc.auth_method === "OAuth" &&
            doc.connected_app &&
            !doc.backend_app_flow
              ? await call(
                  "frappe.integrations.doctype.connected_app.connected_app.has_token",
                  {
                    connected_app: doc.connected_app,
                    connected_user: doc.connected_user,
                  },
                )
              : true;
          return {
            ...doc,
            authKind: authKind(doc),
            status: hasToken ? "active" : "needs-reconnect",
          };
        }),
      );
      if (mine !== seq) return;
      // newest first, with accounts that neither receive nor send at the end
      const off = (a: EmailAccount) => Number(!a.enable_incoming && !a.enable_outgoing);
      controller.accounts = accounts.sort((a, b) => off(a) - off(b));
      controller.error = null;
    } catch (e) {
      if (mine === seq) controller.error = e;
    } finally {
      if (mine === seq) controller.loading = false;
    }
  }

  const controller: EmailAccountsController = reactive({
    accounts: [] as EmailAccount[],
    extraFields,
    signIn: takeSignIn(),
    loading: true,
    error: null,
    load,

    async create(service, form) {
      const doc = newAccount(service, form, doctype);
      const saved: EmailAccountDoc = await list.insert.submit({
        ...doc,
        ...Object.fromEntries(
          missingDefaults(controller.accounts, doc).map((kind) => [
            `default_${kind}`,
            1,
          ]),
        ),
      });
      await load();
      return saved;
    },

    async update(account, changes, newName) {
      try {
        if (Object.keys(changes).length) {
          await list.setValue.submit({ name: account.name, ...changes });
        }
        if (newName && newName !== account.name) {
          await call("frappe.client.rename_doc", {
            doctype: "Email Account",
            old_name: account.name,
            new_name: newName,
          });
        }
      } finally {
        await load();
      }
    },

    async setDefault(kind, name) {
      const field = `default_${kind}` as const;
      const current = controller.accounts.find((a) => a[field])?.name ?? null;
      // making one account default un-defaults the others when it saves
      await list.setValue.submit({
        name: name ?? current,
        [field]: name ? 1 : 0,
      });
      await load();
    },

    async connect(service, email) {
      const url = await initiate({ service, ...(email && { email }) });
      if (!url) return false;
      markSignInStarted();
      window.location.assign(url);
      return true;
    },

    async reconnect(account) {
      if (account.authKind === "oauth") {
        const url = await initiate({ email_account: account.name });
        window.location.assign(url!);
        return;
      }
      // run_doc_method also returns the doc, so `call` hands back the whole response
      const { message } = await call<{ message: string }>(
        "frappe.handler.run_doc_method",
        {
          dt: "Connected App",
          dn: account.connected_app,
          method: "initiate_web_application_flow",
          args: { success_uri: here(), user: account.connected_user },
        },
      );
      window.location.assign(message);
    },

    async pull(name) {
      await call(
        "frappe.email.doctype.email_account.email_account.pull_emails",
        {
          email_account: name,
        },
      );
    },
  });

  const started = Boolean(controller.signIn) && takeSignInStarted();
  if (controller.signIn) controller.signIn.started = started;
  if (isConnectedResult(controller.signIn?.result)) {
    const signIn = controller.signIn;
    const stop = watch(
      () => controller.accounts,
      async (accounts) => {
        const account = accounts.find(
          (a) => a.email_id.toLowerCase() === signIn.mailbox?.toLowerCase(),
        );
        if (!account) return;
        stop();
        signIn.account = account;
        if (!started) return;
        try {
          for (const kind of missingDefaults(accounts, account)) {
            await controller.setDefault(kind, account.name);
          }
        } catch (e) {
          signIn.error = e;
        }
      },
    );
  }

  return controller;
}
