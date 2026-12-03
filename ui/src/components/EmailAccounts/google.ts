import { toast } from "frappe-ui";
import { translate as __ } from "../../utils/translate";

export const ADMIN_CONSOLE =
  "https://admin.google.com/ac/owl/list?tab=configuredApps";
export const APP_PASSWORD_HELP =
  "https://support.google.com/accounts/answer/185833";

type AdminStep = {
  title: string;
  description: string;
  /** The page the step happens on. */
  link?: string;
  /** The client ID to search for, when Frappe Cloud sent it. */
  clientId?: string | null;
};

/** What a Google Workspace admin does to trust Frappe, as shown on screen and in the copied text. */
export function adminSteps(clientId?: string | null): AdminStep[] {
  return [
    {
      title: __("Open API controls"),
      link: ADMIN_CONSOLE,
      description: __(
        "Security → Access and data control → API controls → Manage third-party app access.",
      ),
    },
    {
      title: __("Configure a new app"),
      description: clientId
        ? __("Click Configure new app, then search for this client ID.")
        : __("Click Configure new app, then search for Frappe."),
      clientId,
    },
    {
      title: __("Choose who can connect"),
      description: __("All users, or the group that has the support mailbox."),
    },
    {
      title: __("Set access to Trusted"),
      description: __("Select Trusted, click Continue, then Finish."),
    },
  ];
}

/** The admin's steps as text to send them, with the console link and client ID. */
export function adminRequest(clientId?: string | null): string {
  const lines = adminSteps(clientId).flatMap((step, i) => [
    `${i + 1}. ${step.title}: ${step.description}`,
    ...[step.link, step.clientId].filter(Boolean).map((extra) => `   ${extra}`),
  ]);
  return [
    __(
      "Please allow Frappe to access Gmail for our team (one-time, about 2 minutes):",
    ),
    ...lines,
  ].join("\n");
}

export async function copyText(text: string, done: string) {
  try {
    await navigator.clipboard.writeText(text);
    toast.success(done);
  } catch {
    toast.error(__("Couldn't copy. Select the text and copy it yourself."));
  }
}
