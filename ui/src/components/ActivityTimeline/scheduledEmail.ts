import { call, dayjsLocal, dialog, toast } from "frappe-ui";
import { computed, ref, type Ref } from "vue";
import { translate as __ } from "../../utils/translate";
import type { ActionMenuGroup } from "../ActionMenu/types";
import { hasEmailDraft, openEmail } from "../Composer/RecordEmail/emailStore";
import type { EmailActivity } from "./types";

const API = "frappe.core.doctype.communication.scheduled_email";

interface ScheduledEmailRow {
  email: EmailActivity;
  doctype: string;
  name: string;
}

/** What `cancel_scheduled_email` returns: the email as a draft to write again. */
interface CancelledEmail {
  subject?: string;
  content?: string;
  recipients?: string;
  cc?: string;
  bcc?: string;
  in_reply_to?: string;
  attachments?: unknown[];
}

/** Send now, Edit and Delete for a scheduled email; the server lets only the user who scheduled it. `changed` runs after each. */
export function useScheduledEmailActions(row: Ref<ScheduledEmailRow>, changed: () => void) {
  const busy = ref(false);

  const groups = computed<ActionMenuGroup[]>(() =>
    row.value.email.data.deliveryStatus === "Scheduled" && !row.value.email.pending
      ? [
          {
            items: [
              { label: __("Send now"), icon: "lucide-send", onClick: sendNow },
              { label: __("Edit"), icon: "lucide-pencil", onClick: edit },
              { label: __("Delete"), icon: "lucide-trash-2", theme: "red", onClick: remove },
            ],
          },
        ]
      : []
  );

  async function run<T>(method: string, success: string): Promise<T> {
    const result = await call<T>(`${API}.${method}`, { name: row.value.email.data.name });
    toast.success(success);
    changed();
    return result;
  }

  async function sendNow() {
    // the feed's rows do not carry the time it is scheduled for
    const { send_after } = await call<{ send_after: string }>("frappe.client.get_value", {
      doctype: "Communication",
      filters: row.value.email.data.name,
      fieldname: "send_after",
    }).catch(() => ({ send_after: "" }));
    if (!send_after) {
      toast.error(__("This email is no longer scheduled"));
      changed();
      return;
    }
    dialog.confirm({
      title: __("Send now?"),
      message: __("It will be sent right away instead of on {0}.", [
        dayjsLocal(send_after).format("ddd, D MMM, h:mm A"),
      ]),
      size: "sm",
      confirmLabel: __("Send now"),
      onConfirm: () => run("send_scheduled_email_now", __("Email sent")),
    });
  }

  // editing moves the email back into the writer, so it must not overwrite a draft
  async function edit() {
    const { doctype, name } = row.value;
    if (hasEmailDraft(doctype, name)) {
      toast.error(__("Send or discard the email you are writing first"));
      return;
    }
    busy.value = true;
    try {
      const draft = await run<CancelledEmail>(
        "cancel_scheduled_email",
        __("Moved to the writer. Schedule it again when ready.")
      );
      openEmail(doctype, name, {
        to: draft.recipients ?? "",
        cc: draft.cc ?? "",
        bcc: draft.bcc ?? "",
        subject: draft.subject ?? "",
        content: draft.content ?? "",
        inReplyTo: draft.in_reply_to ?? undefined,
        attachments: draft.attachments ?? [],
      });
    } catch (error) {
      const messages = (error as { messages?: string[] })?.messages;
      toast.error(messages?.[0] || __("Could not edit the scheduled email"));
    } finally {
      busy.value = false;
    }
  }

  function remove() {
    dialog.danger({
      title: __("Delete scheduled email?"),
      message: __("It won't be sent. This can't be undone."),
      size: "sm",
      confirmLabel: __("Delete"),
      onConfirm: () => run("cancel_scheduled_email", __("Scheduled email deleted")),
    });
  }

  return { groups, busy };
}
