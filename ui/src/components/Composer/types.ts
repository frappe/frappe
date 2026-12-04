import type { Extension } from "@tiptap/core";
import type { MenuItem, UploadedMedia } from "frappe-ui/editor";

export interface Recipient {
  email: string;
  label?: string;
  image?: string;
}

/** Host-supplied recipient lookup, called as the user types (and once with ""). */
export type RecipientSearch = (query: string) => Promise<Recipient[]>;

/** A file as returned by FileUploader's `success` event. */
export interface UploadedFile {
  name: string;
  file_name: string;
  file_url: string;
  file_type: string;
  file_size?: number;
}

/** An @-mention option: `label` is shown, `value` is the inserted id. */
export interface MentionOption {
  label: string;
  value: string;
}

/** Inline-image upload handler passed to the editor; returns the editor's file shape. */
export type UploadFunction = (file: File) => Promise<UploadedMedia>;

// --- Editing core (ComposerEditor.vue, private) -----------------------------

export interface CoreSubmitPayload {
  body: string;
  attachments: UploadedFile[];
}

interface BaseComposerProps {
  placeholder?: string;
  submitLabel?: string;
  uploadFunction?: UploadFunction;
  /** Extra tiptap extensions, appended after the built-in RichTextKit. Read once at mount. */
  extensions?: Extension[];
  /** Maximum number of attachments. Defaults to 10. */
  maxAttachments?: number;
  /** Attachment types, as extensions (".pdf") or MIME globs ("image/*"), like FileUpload's `allowed_file_types`. Empty allows any. */
  allowedFileTypes?: string[];
  /** Host is performing the send: the submit button shows a spinner and ignores clicks. */
  submitting?: boolean;
  /**
   * Formatting tools in the utilities row. Defaults to `fullToolbar`; pass
   * `compactToolbar`, or a list built from editor items, `ListGroup` and `menuButton`.
   */
  toolbar?: MenuItem[];
}

export interface ComposerEditorProps extends BaseComposerProps {
  mentions?: MentionOption[];
}

/**
 * Helpers the footer `actions` slot receives to drive a custom uploader.
 * Don't call `addAttachment` if the composer was reset mid-upload.
 */
export interface ComposerActionsSlotProps {
  addAttachment: (file: UploadedFile) => void;
  setUploading: (value: boolean) => void;
}

/** What the `attachments` slot receives to render its own chips. */
export interface ComposerAttachmentsSlotProps {
  attachments: UploadedFile[];
  remove: (file: UploadedFile) => void;
}

interface BaseComposerEmits<Payload> {
  /** Fires with the built payload; the host performs the send, then `reset()`. */
  submit: [payload: Payload];
  /** Only on explicit chip removal (so the host can delete server-side). */
  "remove-attachment": [file: UploadedFile];
}

// --- EmailComposer ----------------------------------------------------------

export interface EmailPayload extends CoreSubmitPayload {
  from: string;
  subject: string;
  to: Recipient[];
  cc: Recipient[];
  bcc: Recipient[];
}

/** v-models: body (default), from, to, cc, bcc, subject, quoted. */
export interface EmailComposerProps extends BaseComposerProps {
  /** Header rows. To/Cc/Bcc default on; From/Subject default off. */
  showTo?: boolean;
  showCc?: boolean;
  showBcc?: boolean;
  showFrom?: boolean;
  showSubject?: boolean;
  /** Sender identities for the From row (shown with `showFrom`). */
  senders?: Recipient[];
  /** Recipient lookup; omit for a plain creatable-email field. */
  searchRecipients?: RecipientSearch;
}

export type EmailComposerEmits = BaseComposerEmits<EmailPayload>;

export interface EmailComposerSlots {
  /** Replaces the built-in header rows; an empty template renders no header. */
  header?: () => any;
  /** Extra footer actions, beside the built-in attach button. */
  actions?: (props: ComposerActionsSlotProps) => any;
  /** Replaces the built-in attachment chips. */
  attachments?: (props: ComposerAttachmentsSlotProps) => any;
  /** Pinned between the body (and attachments) and the utilities row, for notices such as staged actions. */
  footer?: () => any;
}

// --- CommentComposer ---------------------------------------------------------

export type CommentPayload = CoreSubmitPayload;

export type CommentComposerProps = ComposerEditorProps;

export type CommentComposerEmits = BaseComposerEmits<CommentPayload>;

export interface CommentComposerSlots {
  /** Extra footer actions, beside the built-in attach button. */
  actions?: (props: ComposerActionsSlotProps) => any;
  /** Replaces the built-in attachment chips. */
  attachments?: (props: ComposerAttachmentsSlotProps) => any;
  /** Pinned between the body (and attachments) and the utilities row, for notices such as staged actions. */
  footer?: () => any;
}
