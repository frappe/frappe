import { computed, ref, watch } from "vue";
import { upload as uploadFile } from "frappe-ui";
import type { Recipient, UploadedFile } from "../types";
import { isFreshEmailDraft, type EmailDraft } from "./emailDraft";
import {
  clearEmailDraft,
  saveEmailDraft,
  storedEmailDraft,
} from "./emailStore";

type UploadOptions = {
  signal?: AbortSignal;
  onProgress?: (progress: any) => void;
};

/** The writer's draft over the store: the record's draft, else `fresh`, saved as it changes. */
export function useEmailDraft(
  doctype: string,
  name: string,
  fresh: () => EmailDraft
) {
  const stored = { ...fresh(), ...storedEmailDraft(doctype, name) };
  const from = ref(stored.from);
  const to = ref(asRecipients(stored.to));
  const cc = ref(asRecipients(stored.cc));
  const bcc = ref(asRecipients(stored.bcc));
  const subject = ref(stored.subject);
  const content = ref(stored.content);
  const quoted = ref(stored.quoted);
  const attachments = ref<UploadedFile[]>([...stored.attachments]);
  const inReplyTo = stored.inReplyTo;
  const uploads = ref(0);
  /** A file, attached or inline, is still on its way up; the email cannot go without it. */
  const uploading = computed(() => uploads.value > 0);

  watch([from, to, cc, bcc, subject, content, attachments], save, {
    deep: true,
  });

  /** Uploads a file onto the record, privately, as the editor's inline media and the attach button do. */
  function upload(file: File, options?: UploadOptions) {
    uploads.value++;
    return uploadFile(file, {
      private: true,
      doctype,
      docname: name,
      signal: options?.signal,
      onProgress: options?.onProgress,
    }).finally(() => uploads.value--);
  }

  async function attach(file: File) {
    attachments.value = [
      ...attachments.value,
      asAttachment(await upload(file)),
    ];
  }

  function forget(file: UploadedFile) {
    attachments.value = attachments.value.filter(
      (one) => one.name !== file.name
    );
  }

  function draft(): EmailDraft {
    return {
      from: from.value,
      to: addresses(to.value),
      cc: addresses(cc.value),
      bcc: addresses(bcc.value),
      subject: subject.value,
      content: content.value,
      attachments: attachments.value,
      inReplyTo,
      quoted: quoted.value,
    };
  }

  // An untouched writer keeps nothing, so the next open starts fresh.
  function save() {
    const current = draft();
    if (isFreshEmailDraft(current, fresh())) clearEmailDraft(doctype, name);
    else saveEmailDraft(doctype, name, current);
  }

  return {
    from,
    to,
    cc,
    bcc,
    subject,
    content,
    quoted,
    attachments,
    upload,
    uploading,
    attach,
    forget,
    draft,
  };
}

function asAttachment(file: Record<string, any>): UploadedFile {
  return {
    name: file.name ?? file.file_url,
    file_name: file.file_name,
    file_url: file.file_url,
    file_type: file.file_type ?? "",
    file_size: file.file_size,
  };
}

function asRecipients(list: string[]): Recipient[] {
  return list.map((email) => ({ email }));
}

function addresses(list: Recipient[]) {
  return list.map((recipient) => recipient.email);
}
