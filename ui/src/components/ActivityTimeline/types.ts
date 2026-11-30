import type { Component } from "vue";
import type { UploadedMedia } from "frappe-ui/editor";
import type { ActionMenuGroup } from "../ActionMenu/types";

export interface ActivityTimelineProps {
  /** Rows in display order. Custom types render via the `#item-{type}` slot. */
  activities: Array<Activity | CustomActivity>;
  /** First-load spinner; only shown while there are no activities yet. */
  loading?: boolean;
  /** Enables Load More; same object useActivityTimeline returns. */
  paginate?: Pagination;
}

export interface Pagination {
  hasNextPage: boolean;
  isFetchingNextPage: boolean;
  fetchNextPage: () => void;
  /**
   * Rows the next page extends, which is where an inline `load_more` row sits.
   * Defaults to email rows.
   */
  isPagedRow?: (activity: Activity | CustomActivity) => boolean;
  /** Load More affordance; omit for a default "Load more" button at the top. */
  loadMore?: {
    /** Placement. "inline" injects a `load_more` row above the oldest paged row. */
    position?: "top" | "bottom" | "inline";
    /** Button copy; default "Load more" / "lucide-refresh-cw". */
    label?: string;
    /** lucide-* string or a component — same as `Button`'s icon. */
    icon?: string | Component;
  };
}

export interface UserInfo {
  email?: string;
  fullname?: string;
  image?: string;
  name?: string;
}

export interface EmailAttachment {
  file_url: string;
  is_private?: 0 | 1;
  file_name?: string;
}

export interface BaseActivity<TType extends string, TData> {
  /** discriminant → picks the renderer/slot */
  type: TType;
  /** v-for key + scroll target; prefix by type (e.g. `sla_breach:1`) */
  key: string;
  timestamp?: string;
  author?: UserInfo;
  /** lucide name or component; per-type default when absent */
  icon?: string | Component;
  /** set by addPendingActivity: not confirmed by the server yet, rendered muted */
  pending?: boolean;
  /** the record this row comes from when another record's feed lends it, e.g. a converted lead's row on its deal; paging skips it */
  from_record?: { doctype: string; name: string };
  data: TData;
}

export type EmailActivity = BaseActivity<
  "email",
  {
    name: string;
    subject?: string;
    sender: string;
    to?: string;
    cc?: string;
    bcc?: string;
    content: string;
    deliveryStatus?: string;
    attachments?: EmailAttachment[];
  }
>;

export type CommentActivity = BaseActivity<
  "comment",
  {
    name: string;
    content: string;
    attachments?: EmailAttachment[];
  }
>;

export type AttachmentLogActivity = BaseActivity<
  "attachment_log",
  {
    name: string;
    action: "added" | "removed";
    fileName: string;
    fileUrl?: string;
    isPrivate: boolean;
  }
>;

export interface TagLogTag {
  tag: string;
  /** Tag colour name (e.g. "Blue"); absent when the Tag was deleted, drawn gray */
  color?: string | null;
}

export type TagLogActivity = BaseActivity<
  "tag_log",
  TagLogTag & {
    name: string;
    action: "added" | "removed";
    /** set when consecutive same-author, same-action rows fold into one */
    tags?: TagLogTag[];
  }
>;

export type LogActivity = BaseActivity<
  "log",
  {
    name: string;
    subtype:
      | "like"
      | "assigned"
      | "assignment_completed"
      | "workflow"
      | "info"
      | "view"
      | "created"
      | "edited"
      | "shared"
      | "milestone";
    text: string;
    /** assignee on assignment logs; bolded alongside the actor (backend-supplied) */
    assignee?: string;
    /** set when consecutive assignment logs fold into one row; all bolded */
    assignees?: string[];
  }
>;

interface VersionChangeBase {
  name: string;
  /** field changes carry it (enables same-field collapse); doc-level rows don't */
  fieldname?: string | null;
  /** when this net change last happened; shown per-row inside a folded group */
  timestamp?: string;
}

/** One field change: old → new value (empty `from` ⇒ set-from-blank). */
export interface FieldChange {
  from: string;
  to: string;
  timestamp: string;
}

/** A shown field change; the frontend lays out the values. */
export interface DiffChange extends VersionChangeBase {
  type: "diff";
  /** translated lead phrase, e.g. "changed Status" / "set Priority to" */
  prefix: string;
  /** old value (frontend-truncated); absent ⇒ set-from-blank, no arrow */
  from?: string;
  to: string;
  /** every field change across merged saves; absent/length-1 ⇒ no chevron */
  history?: FieldChange[];
}

/** A value-less change described in words (long-text edits, clears, submit/cancel). */
export interface PhraseChange extends VersionChangeBase {
  type: "phrase";
  /** full translated line, e.g. "updated Description" / "submitted this document" */
  text: string;
}

/** One change in a version; `type` picks the layout: diff (from→to) or phrase (value-less). */
export type VersionChange = DiffChange | PhraseChange;

export type VersionActivity = BaseActivity<
  "version",
  VersionChange & {
    /** set when a sequence folds into >1 change */
    group?: VersionChange[];
  }
>;

export type Activity =
  | EmailActivity
  | CommentActivity
  | AttachmentLogActivity
  | TagLogActivity
  | LogActivity
  | VersionActivity;

/** Consumer-defined activity; render via the `#item-{type}` slot. */
export type CustomActivity = Omit<BaseActivity<string, unknown>, "key"> & {
  /** Omit for static lists; reorderable rows need a key for stable v-for/scroll. */
  key?: string;
};

/** e.g. ["email", "comment", { version: ["status", "priority"] }] */
export type VisibleTypes = Array<Activity["type"] | { version: string[] }>;

export interface PendingActivity {
  /** tell the row which key the server gave it; it retires when that row arrives */
  resolve: (key: string) => void;
  /** take the row back, e.g. the request failed */
  drop: () => void;
}

// —— Per-activity-row components (rendered by ActivityTimeline via its type slots) ——

export interface EmailItemProps {
  email: EmailActivity;
  /** For threads where every email shares the subject, e.g. tickets. */
  hideSubject?: boolean;
}
export interface EmailItemSlots {
  /** Replaces the row header (sender, subject, timestamp). */
  header?: (props: { email: EmailActivity }) => any;
  /** Trailing actions in the header. */
  actions?: () => any;
  /** Replaces the row footer. */
  footer?: (props: { email: EmailActivity }) => any;
}

export interface CommentItemProps {
  comment: CommentActivity;
  editable?: boolean;
  /** classes on the editor content; default "prose-sm max-w-none" */
  editorClass?: string;
  /** image upload handler passed through to the editor while editing */
  uploadFunction?: (file: File) => Promise<UploadedMedia>;
}
/** A record's email row with Reply and Reply all. */
export interface RecordEmailItemProps extends EmailItemProps {
  /** The record the email belongs to: a reply opens its email writer. */
  doctype: string;
  name: string;
  /** The session user's email address, so a reply to their own email goes to its recipients. */
  user: string;
  /** The app's own actions: a ⋯ after Reply and Reply all, and in the right-click menu. */
  menu?: ActionMenuGroup[];
  /** The ⋯ spins while the app's action runs. */
  busy?: boolean;
}
export interface RecordEmailItemSlots {
  /** The app's own buttons, after Reply and Reply all. */
  actions?: (props: { email: EmailActivity }) => any;
}
/** A record's comment row: its author edits or deletes it from a ⋯ menu. */
export interface RecordCommentItemProps
  extends Omit<CommentItemProps, "editable"> {
  /** The session user's id or email address, matched against the comment's author. */
  user: string;
}
export interface CommentItemSlots {
  /** Replaces the row header (author, timestamp). */
  header?: (props: { comment: CommentActivity }) => any;
  /** Trailing actions in the header. */
  actions?: () => any;
  /** Replaces the row footer. */
  footer?: (props: { comment: CommentActivity }) => any;
}

export interface LogItemProps {
  activity: LogActivity | AttachmentLogActivity;
}

export interface TagLogItemProps {
  activity: TagLogActivity;
}

export interface VersionItemProps {
  activity: VersionActivity;
}
