import type { Component, ComputedRef, InjectionKey, MaybeRefOrGetter, Ref } from "vue";
// Type-only (erased at build) — `FieldMeta`'s Table fields carry FormLayout's
// richer node/schema, while `FieldNode extends FieldMeta`. The cycle is purely
// at the type level, so it disappears in the compiled output.
import type { FieldNode, FormLayoutSchema } from "../FormLayout/types";

/**
 * The portable meta a value-input reads. A subset of a Frappe DocField, shared by
 * both `FormLayout` (form fields) and the ListView `Filter` / `Quick Filter`
 * controls. `FieldNode` (FormLayout's layout node) extends this with a `ui` overlay.
 */
/** One choice of a `Select` or `Autocomplete`: the stored value and what the reader sees. */
export interface OptionChoice {
  value: string;
  label: string;
}

export interface LinkMarkSource {
  kind: "color" | "image";
  field: string;
}

export interface FieldMeta {
  fieldname: string;
  fieldtype: string;
  label?: string;
  /** Target doctype for `Link` fields, or child doctype for `Table` (Frappe `options`). */
  options?: string;
  /** What a `Link` value's mark is read from on its target: a `color` field or an `image_field`. */
  linkMark?: LinkMarkSource;
  /** A `Select` or `Autocomplete`'s choices with labels, when a script set them; `options` then holds their values. */
  choices?: OptionChoice[];
  /** Link search filters. */
  filters?: Record<string, unknown>;
  /** Splits the Link's list into labelled sections, in this order. */
  groups?: Array<{
    label: string;
    /** Records matching these, on top of the field's own filters. Leave out for "everything else". */
    filters?: Record<string, unknown>;
  }>;
  /** The DocField's own `link_filters`, resolved against the record into `filters` on each render. */
  linkFilters?: string | unknown[];
  /**
   * Child-table columns from the child's `in_list_view` fields. Used by `Table`
   * (grid columns) and `Table MultiSelect` (its single `Link` field gives the
   * target doctype + per-row value key). Typed `FieldNode[]` so grid columns
   * carry a `ui` overlay too — back-compatible since `FieldNode extends FieldMeta`.
   */
  childFields?: FieldNode[];
  /** Every child field from the meta; the row dialog draws it without a `rowLayout`, and a new row takes its defaults. */
  childLayout?: FormLayoutSchema;
  /** The row dialog's layout for one row, from the child doctype's Details layouts; absent when it has none. */
  rowLayout?: (row: Record<string, any>) => FormLayoutSchema;
  /** Whether the field is mandatory. */
  reqd?: boolean;
  /** Raw DocField default, carried verbatim; `newRowValues` resolves it. */
  default?: string;
  /** Decimal places for numeric fields (Float/Currency/Percent); from meta. */
  precision?: number;
  /** The height a tall control grows to before it scrolls; a CSS length, or pixels when bare. */
  maxHeight?: string;
  /** A `Duration` that folds days into hours. */
  hideDays?: boolean;
  /** A `Duration` that rounds to the minute. */
  hideSeconds?: boolean;
  /** Initial grid-column width in px for a child-table column; omit for flexible. */
  width?: number;
  /** The DocField's `columns`: its width as a grid column, 1–10 on desk v1's map; omit for Auto. */
  gridColumns?: number;
  description?: string;
  placeholder?: string;
  /** Static visibility; `resolveLayout` may flip this from `dependsOn`. */
  hidden?: boolean;
  /** Field-level permission level, carried through from the DocField. Read for
   *  reporting only — on its own it does not mean the reader was denied. */
  permlevel?: number;
  /**
   * Whether the permlevel gate actually denied this reader. The denial is
   * expressed as a static `hidden` / `readOnly`, indistinguishable from a
   * meta-hidden or meta-read-only field, so this flag is what marks the
   * permission floor `resolveLayout` will not let an override lift.
   *
   * Only whoever applied the gate can set it — a `permlevel` alone is not a
   * denial (a reader who has the level is left untouched), and a layout built
   * without any gate has no floor to defend.
   */
  permDenied?: boolean;
  /**
   * The server masks this field for the reader (DocField `mask`): the value is a
   * placeholder such as `XXXXXXXX`. The field reads as that plain text, never
   * through its fieldtype's control or format, and no override makes it editable.
   */
  masked?: boolean;
  /** Static read-only; `resolveLayout` may flip this from `readOnlyDependsOn`. */
  readOnly?: boolean;
  /** A `Table` field whose grid offers no way to add a row. */
  cannotAddRows?: boolean;
  /** A `Table` field whose grid offers no way to delete a row. */
  cannotDeleteRows?: boolean;
  /**
   * `false` for a `Table` whose child DocType has Editable Grid off: cells read,
   * and a row click opens the row dialog. Absent means editable.
   */
  editableGrid?: boolean;
  /**
   * Raw Frappe conditional expressions, carried verbatim. Not evaluated here —
   * `resolveLayout` bakes them into `hidden` / `reqd` / `readOnly` (Phase 4).
   */
  dependsOn?: string;
  mandatoryDependsOn?: string;
  readOnlyDependsOn?: string;
}

/**
 * Contract every registered field component satisfies: it takes the field's
 * meta plus the current value, and emits value changes.
 */
export interface FieldComponentProps {
  field: FieldMeta;
  modelValue: any;
  row?: Record<string, any>;
  /** Drawn under the input. Only the host sets it; a control never does. */
  error?: FieldError;
  /** Drawn in a panel row: ghost, no label, description or error text; the row draws them. */
  panel?: boolean;
  /** The id of the row's error message, so a panel control can point at it with `aria-describedby`. */
  errorId?: string;
  /** A picker in a panel row opens its popover when it mounts: the row was opened by a pointer. */
  openPicker?: boolean;
  /** The record the control sits on, for the actions an app placed on a Phone or Email field. */
  record?: FieldRecord;
}

export type FieldError = string | string[];

export type FieldComponentEmits = {
  /** Live value on every change — keeps `doc` reactive while editing. */
  "update:modelValue": [value: any];
  /** Commit (blur for typed inputs, selection for pickers); only the field knows
   *  which event means commit. Caught by the node's `ui.on.change` when one is
   *  attached, otherwise a harmless no-op (the value is already synced into `doc`
   *  via `update:modelValue`). `FormLayout` itself emits nothing. */
  change: [value: any];
};

/** The doc object fields read/write, provided from the root. */
export const DocKey: InjectionKey<Ref<Record<string, any>>> =
  Symbol("FormLayoutDoc");

/**
 * Parent doc, provided by `TableField` into a row's edit dialog. The row's
 * nested `FormLayout` shadows `DocKey` with the row clone, so parent-scoped
 * resolution (e.g. a `Currency` `options` naming a parent field) needs this.
 * Absent at the top level — injectors must treat it as optional.
 */
export const ParentDocKey: InjectionKey<Ref<Record<string, any>> | null> =
  Symbol("FormLayoutParentDoc");

/** Titles a `Link` value shows before its options load, keyed `Doctype::name`. */
export const LinkTitlesKey: InjectionKey<Ref<Record<string, string>>> =
  Symbol("FormLayoutLinkTitles");

/**
 * A field's label by its fieldname, for a control that names a sibling field. `FormLayout` and
 * `TableField` provide their own fields and ask the provider above for the rest; a host that
 * draws side panel rows provides its record's.
 */
export const FieldLabelKey: InjectionKey<((fieldname: string) => string | undefined) | null> =
  Symbol("FieldLabel");

/** The mark values a `Link` value shows before it, keyed `Doctype::name`: a colour or an image address. */
export const LinkMarksKey: InjectionKey<Ref<Record<string, string>>> = Symbol("FormLayoutLinkMarks");

/** The host's Create, which a Link, Dynamic Link or Table MultiSelect field offers; absent or null, it offers none. */
export interface CreateRecord {
  /** Resolves with the saved record, or `null` when nothing was saved here. */
  open: (
    doctype: string,
    options: { values: Record<string, unknown> }
  ) => Promise<Record<string, any> | null>;
  /** Whether the person may create the doctype's records; false while its meta loads. */
  useRight: (doctype: MaybeRefOrGetter<string>) => ComputedRef<boolean>;
}

export const CreateRecordKey: InjectionKey<CreateRecord | null> = Symbol("CreateRecord");

/** The host's record pages, which a Link or Dynamic Link field opens; absent or null, it opens none. */
export interface RecordLink {
  /** The record's address, or `null` when its doctype has none. */
  href: (doctype: string, name: string) => string | null;
  open: (doctype: string, name: string) => void;
}

export const RecordLinkKey: InjectionKey<RecordLink | null> = Symbol("RecordLink");

/** A button a host places on a field's value, such as Email on an address or Call on a number. */
export interface FieldAction {
  label: string;
  /** A `lucide-*` icon class; defaults to `lucide-zap`. */
  icon?: string;
  /**
   * Why the action cannot run now (no permission, email or calling not set up).
   * Set, the button still shows, disabled, with this as its tooltip.
   */
  unavailable?: string;
  run: () => void;
}

/**
 * The record a field sits on, and where the value is drawn. `surface` lets one host act by
 * place: Email on a record's page can open the page's own composer, Email in a list row
 * the floating writer (`openEmailAway`).
 */
export interface FieldRecord {
  doctype: string;
  name: string;
  surface: "record" | "list";
}

/**
 * The host's field actions; with no provider, `FieldActionButtons` draws none. An action that
 * applies to the field is returned even when it cannot run, with `unavailable` set.
 */
export interface FieldActions {
  /** The actions for this field and value, in the order the host gives them. */
  for: (
    field: FieldMeta,
    value: unknown,
    record?: FieldRecord
  ) => FieldAction[];
}

export const FieldActionsKey: InjectionKey<FieldActions | null> =
  Symbol("FieldActions");

/** A Data field whose options say Email. */
export function isEmailField(field: FieldMeta): boolean {
  return field.fieldtype === "Data" && field.options === "Email";
}

export function isPhoneField(field: FieldMeta): boolean {
  return field.fieldtype === "Phone" || (field.fieldtype === "Data" && field.options === "Phone");
}

/** Writes a field's live value into the doc on every change. Pure state sync. */
export const UpdateKey: InjectionKey<(fieldname: string, value: any) => void> =
  Symbol("FormLayoutUpdate");

/** A compile error in a Code field's text; line and column count from 1. */
export interface CodeError {
  field: string;
  line: number;
  column: number;
  message: string;
}

/** Compile errors a host marks in its top-level Code fields, by fieldname; null cuts them off. */
export const CodeErrorsKey: InjectionKey<Ref<readonly CodeError[]> | null> =
  Symbol("CodeErrors");

/** Where a child row sits: its table's fieldname plus `name ?? __row_id`. */
export interface RowAddress {
  parentfield: string;
  key: string;
}

export type RowChange = "add" | "remove";

/** A top-level field by its fieldname, or one cell of a child row. */
export type FieldAddress = string | (RowAddress & { fieldname: string });

export function fieldErrorKey(address: FieldAddress): string {
  if (typeof address === "string") return address;
  return JSON.stringify([address.parentfield, address.key, address.fieldname]);
}

/** The top-level field a `fieldErrorKey` belongs to: a row cell's is its table. */
export function fieldnameOfErrorKey(key: string): string {
  return key.startsWith("[") ? JSON.parse(key)[0] : key;
}

/** The top-level fields that hold an error; a row cell's error counts for its table. */
export function markedFieldnames(errors: Readonly<Record<string, unknown>>): Set<string> {
  return new Set(Object.keys(errors).map(fieldnameOfErrorKey));
}

/**
 * What a host draws in a Table field's header corner, above the row menus, such as a
 * column settings button. It gets the table's `field`; absent or null, the corner stays empty.
 */
export const TableSettingsKey: InjectionKey<Component | null> = Symbol("TableSettings");

/** The host's field errors by `fieldErrorKey`; display-only, and null where there is no form. */
export const FieldErrorsKey: InjectionKey<Ref<Readonly<Record<string, FieldError>>> | null> =
  Symbol("FieldErrors");

/**
 * Carries a field's *commit* (blur for typed inputs, selection for pickers) and
 * a child table's structural edits out to whoever owns events, so they are
 * dispatched at the mutation site instead of diffed out of the document.
 *
 * The value travels even though the doc already holds it: a control that
 * re-emits its value on commit (frappe-ui's `TextInput` binds `@input` and
 * `@change` to the same handler) would otherwise leave an edit looking pending
 * forever, and the next save would fire the handler a second time.
 */
export interface CommitChannel {
  /** A live edit whose commit has not arrived yet; `flush` fires it on save. */
  pending(fieldname: string, value: any, row?: RowAddress): void;
  commit(fieldname: string, value: any, row?: RowAddress): void;
  /** Drops a field's live edit that was cancelled. Optional: callers use `discard?.()`. */
  discard?(fieldname: string, row?: RowAddress): void;
  rowChanged(row: RowAddress, change: RowChange): void;
}

/** For a form whose document nothing scripts — a create dialog, a story. */
export const NO_COMMIT: CommitChannel = {
  pending: () => {},
  commit: () => {},
  discard: () => {},
  rowChanged: () => {},
};

/**
 * Provided by whoever owns the document's events, above the layout. Mandatory:
 * a form with no provider silently drops every commit, so the absence is a
 * DEV error and `NO_COMMIT` is how a form says it meant it.
 */
export const CommitKey: InjectionKey<CommitChannel> = Symbol("FormLayoutCommit");
