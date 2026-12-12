// Two inline composers on a shared editing core: EmailComposer (header rows,
// quoted reply) and CommentComposer (@-mentions). Both emit a payload on
// submit — the host runs the send. For a floating reply window, wrap either
// in frappe-ui's FloatingWindow.
export { default as EmailComposer } from "./EmailComposer/EmailComposer.vue";
export { default as CommentComposer } from "./CommentComposer/CommentComposer.vue";
// A record's email writer, drawn by `EmailComposerHost` (mount it once); `openEmailAway`
// floats it on any record, such as a list row's, and each record keeps its own draft. A record
// page that mounts `RecordEmailDock` gets it docked there by `openEmail`. The CSS variable
// `--email-pill-bottom` lifts the minimized writer's pill over a page's own bottom bar. A page
// reads and seeds a record's draft with `getEmailDraft`, `setEmailDraft` and `emailDraftPreview`.
// `openEmailTemplates` opens the writer with its template picker showing.
export { default as EmailComposerHost } from "./RecordEmail/EmailComposerHost.vue";
export { default as RecordEmailDock } from "./RecordEmail/RecordEmailDock.vue";
export {
  addRecipients,
  closeEmail,
  emailDraftPreview,
  emailWriterState,
  getEmailDraft,
  hasEmailDraft,
  openEmail,
  openEmailAway,
  openEmailTemplates,
  setEmailDraft,
} from "./RecordEmail/emailStore";
export { replyDraft } from "./RecordEmail/emailReply";
export type { EmailDraft } from "./RecordEmail/emailDraft";
export type {
  EmailComposerHostOptions,
  EmailSent,
  EmailWriterUser,
} from "./RecordEmail/hostOptions";
export {
  ClearFormatting,
  compactToolbar,
  fullToolbar,
  ListGroup,
  menuButton,
} from "./toolbar";
export type {
  CommentComposerEmits,
  CommentComposerProps,
  CommentComposerSlots,
  CommentPayload,
  EmailComposerEmits,
  EmailComposerProps,
  EmailComposerSlots,
  EmailPayload,
  MentionOption,
  Recipient,
  RecipientSearch,
  UploadedFile,
  UploadFunction,
} from "./types";
