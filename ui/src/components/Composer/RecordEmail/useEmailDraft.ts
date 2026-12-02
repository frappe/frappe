import { computed, ref, watch } from "vue";
import { call, upload as uploadFile } from "frappe-ui";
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
  let discarded = false;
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
    const uploaded = asAttachment(await upload(file));
    if (discarded) return deleteFile(uploaded);
    attachments.value = [...attachments.value, uploaded];
  }

  /** Takes the file off the email and deletes it from the record. */
  function forget(file: UploadedFile) {
    attachments.value = attachments.value.filter(
      (one) => one.name !== file.name
    );
    deleteFile(file);
  }

  /** Drops the draft and deletes its attachments, as well as any upload still on its way. */
  function discard() {
    discarded = true;
    attachments.value.forEach(deleteFile);
    clearEmailDraft(doctype, name);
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
    discard,
    draft,
  };
}

// The upload made the File private on the record; one left behind is harmless.
function deleteFile(file: UploadedFile) {
  call("frappe.client.delete", { doctype: "File", name: file.name }).catch(
    () => {}
  );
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
