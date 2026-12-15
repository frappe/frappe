import type {
  Column,
  FieldMeta,
  FieldNode,
  FieldUI,
  FormLayoutSchema,
  RawMetaField,
  Section,
  Tab,
} from "./types";
import { holdsChildRows } from "../Fields/rowIdentity";

/**
 * Build a render-ready `FormLayoutSchema` from a doctype's flat meta `fields`,
 * splitting on layout breaks into the tabs → sections → columns → fields tree.
 * Pure (no Vue/backend). Static visibility only — carries `depends_on` verbatim
 * for Phase 4 rather than evaluating it. Statically-`hidden` data fields are kept
 * in the schema (filtered out at render time) so an override can target them;
 * `DROPPED_FIELDTYPES` are still dropped.
 */

const TAB_BREAK = "Tab Break";
const SECTION_BREAK = "Section Break";
const COLUMN_BREAK = "Column Break";
const TABLE = "Table";

/** Fieldtypes the form drops: the layout breaks, and two with no control. */
export const DROPPED_FIELDTYPES = new Set([
  TAB_BREAK,
  SECTION_BREAK,
  COLUMN_BREAK,
  "Fold",
  "Attachment Gallery",
]);

/**
 * App hook to attach per-field presentation/behavior during the build. Called
 * once per data field (and per grid column) with the field's resolved meta;
 * returns a `FieldUI` to overlay onto that node, or nothing to leave it plain.
 */
export type Decorator = (field: FieldMeta) => FieldUI | void;

/** A child doctype's meta, or only its fields. Only the meta carries `editable_grid`. */
type ChildMeta =
  | RawMetaField[]
  | {
      fields?: RawMetaField[];
      editable_grid?: boolean | 0 | 1;
      masked_fields?: string[];
    };

type ChildMetas = Record<string, ChildMeta>;

export interface BuildLayoutOptions {
  /** Child doctype name → its meta (or its flat `fields`), for resolving `Table` grids. */
  childMetas?: ChildMetas;
  /** Per-field UI overlay hook (see `Decorator`); inherited by nested grids. */
  decorate?: Decorator;
  /** Fieldnames the server masks for the reader: the meta's `masked_fields`. A child meta brings its own. */
  maskedFields?: string[];
}

/**
 * Compose several decorators into one. Each is run against the field meta and
 * their returned overlays are merged: `component` and `ownBox` are last-wins, `props` shallow-
 * merge, and `on` handlers **concat per event into an array so every handler
 * fires** (Vue's `v-on` accepts a handler array) — styling and scripting can
 * both contribute a `change`/`click` without one clobbering the other.
 */
export function compose(...decorators: Decorator[]): Decorator {
  return (field) => {
    let merged: FieldUI | undefined;
    for (const decorate of decorators) {
      const ui = decorate(field);
      if (!ui) continue;
      merged ??= {};
      if (ui.component) merged.component = ui.component;
      if (ui.ownBox !== undefined) merged.ownBox = ui.ownBox;
      if (ui.props) merged.props = { ...merged.props, ...ui.props };
      if (ui.on) {
        const on = (merged.on ??= {});
        for (const [event, handler] of Object.entries(ui.on)) {
          const existing = on[event];
          on[event] = existing
            ? ([] as ((...a: any[]) => void)[])
                .concat(existing as any)
                .concat(handler as any)
            : handler;
        }
      }
    }
    return merged;
  };
}

function newColumn(field?: RawMetaField): Column {
  return {
    name: field?.fieldname,
    label: field?.label,
    dependsOn: field?.depends_on,
    fields: [],
  };
}

function newSection(field?: RawMetaField): Section {
  if (!field) return { columns: [] };
  const collapsible = !!field.collapsible;
  return {
    name: field.fieldname,
    label: field.label,
    description: field.description,
    hideBorder: !!field.hide_border,
    collapsible,
    collapsibleDependsOn: field.collapsible_depends_on,
    // Open by default, collapsible or not. The stored-layout path
    // (`joinSection`) defaults `opened` to true and is the production path, so
    // both constructors agree rather than a section opening or closing
    // depending on which one built it. `collapsible` still lets the reader
    // close it; only the initial state differs from desk.
    opened: true,
    dependsOn: field.depends_on,
    columns: [],
  };
}

const READ_ONLY = "Read Only";

/** Meta `precision` may be a number, a numeric string, or blank → `undefined`. */
function coercePrecision(
  precision: number | string | undefined
): number | undefined {
  if (precision == null || precision === "") return undefined;
  const n = Number(precision);
  return Number.isFinite(n) ? n : undefined;
}

/**
 * Resolve a `Table` field's grid columns from the child meta's `in_list_view`
 * fields (desk convention), falling back to all visible data fields so the grid
 * is never empty. `undefined` when the child meta is absent.
 */
function resolveChildFields(
  field: RawMetaField,
  childMetas: ChildMetas,
  decorate?: Decorator
): FieldNode[] | undefined {
  const childFields = childFieldsOf(field, childMetas);
  if (!childFields) return undefined;

  const masked = childMaskedFields(field, childMetas);
  const dataFields = childFields.filter(
    (f) => !DROPPED_FIELDTYPES.has(f.fieldtype) && !f.hidden
  );
  const inListView = dataFields.filter((f) => f.in_list_view);
  const columns = inListView.length ? inListView : dataFields;
  return columns.map((f) => mapField(markMasked(f, masked), childMetas, decorate));
}

/**
 * Build the full child-doctype layout (every field) for the `Table` row-edit
 * dialog, which renders the whole child form (desk behaviour) rather than just
 * grid columns. `undefined` when the child meta is absent.
 */
function resolveChildLayout(
  field: RawMetaField,
  childMetas: ChildMetas,
  decorate?: Decorator
): FormLayoutSchema | undefined {
  const childFields = childFieldsOf(field, childMetas);
  if (!childFields) return undefined;
  return buildLayoutFromMeta(childFields, {
    childMetas,
    decorate,
    maskedFields: childMaskedFields(field, childMetas),
  });
}

function childMetaOf(field: RawMetaField, childMetas: ChildMetas): ChildMeta | undefined {
  return field.options ? childMetas[field.options] : undefined;
}

function childFieldsOf(
  field: RawMetaField,
  childMetas: ChildMetas
): RawMetaField[] | undefined {
  const meta = childMetaOf(field, childMetas);
  return Array.isArray(meta) ? meta : meta?.fields;
}

function childMaskedFields(field: RawMetaField, childMetas: ChildMetas): string[] {
  const meta = childMetaOf(field, childMetas);
  return (!Array.isArray(meta) && meta?.masked_fields) || [];
}

function markMasked(field: RawMetaField, maskedFields: string[]): RawMetaField {
  return maskedFields.includes(field.fieldname) ? { ...field, masked: 1 } : field;
}

/** `false` only when the child meta says Editable Grid is off; a bare field list cannot say. */
function isEditableGrid(field: RawMetaField, childMetas: ChildMetas): boolean {
  const meta = childMetaOf(field, childMetas);
  if (!meta || Array.isArray(meta) || meta.editable_grid == null) return true;
  return !!meta.editable_grid;
}

export function mapField(
  field: RawMetaField,
  childMetas: ChildMetas,
  decorate?: Decorator
): FieldNode {
  const meta: FieldMeta = {
    fieldname: field.fieldname,
    fieldtype: field.fieldtype,
    label: field.label,
    options: field.options,
    filters: field.filters,
    linkFilters: field.link_filters || undefined,
    reqd: !!field.reqd,
    default: field.default,
    precision: coercePrecision(field.precision),
    maxHeight: field.max_height || undefined,
    linkMark: field.link_mark,
    description: field.description,
    placeholder: field.placeholder || undefined,
    hidden: !!field.hidden,
    permlevel: field.permlevel,
    // Carried, not read here: `resolveLayout` needs it to tell a permlevel
    // denial (which arrives as a static `hidden`/`readOnly`) apart from a
    // meta-hidden field, so an override cannot lift the permission floor.
    // Absent unless something applied the gate — a layout built straight from
    // meta has no floor, so nothing here is refused.
    permDenied: !!field.perm_denied,
    // The value is the server's placeholder, so the field only reads it.
    masked: !!field.masked,
    // The `Read Only` fieldtype is always read-only; conditional read-only is
    // baked in `resolveLayout`.
    readOnly: !!field.read_only || !!field.masked || field.fieldtype === READ_ONLY,
    dependsOn: field.depends_on,
    mandatoryDependsOn: field.mandatory_depends_on,
    readOnlyDependsOn: field.read_only_depends_on,
    // Child-table columns. Nested grids aren't supported (no deeper childMetas).
    ...(holdsChildRows(field.fieldtype)
      ? { childFields: resolveChildFields(field, childMetas, decorate) }
      : {}),
    ...(field.columns ? { gridColumns: field.columns } : {}),
    ...(field.fieldtype === "Duration"
      ? { hideDays: !!field.hide_days, hideSeconds: !!field.hide_seconds }
      : {}),
    // The row-edit dialog renders the full child form; `Table MultiSelect` has
    // no row dialog, so only `Table` carries a `childLayout`.
    ...(field.fieldtype === TABLE
      ? {
          childLayout: resolveChildLayout(field, childMetas, decorate),
          cannotAddRows: !!field.cannot_add_rows,
          cannotDeleteRows: !!field.cannot_delete_rows,
          editableGrid: isEditableGrid(field, childMetas),
        }
      : {}),
  };
  // Attach the app's per-field overlay (presentation/behavior); plain when absent.
  const ui = decorate?.(meta);
  return ui ? { ...meta, ui } : meta;
}

export function buildLayoutFromMeta(
  fields: RawMetaField[],
  options: BuildLayoutOptions = {}
): FormLayoutSchema {
  const { childMetas = {}, decorate, maskedFields = [] } = options;
  if (!fields.length) return [];

  const tabs: Tab[] = [];

  // Lazy seeding: a field before its first break still lands somewhere, with no
  // empty leading containers when a break comes first.
  const ensureTab = (): Tab => {
    if (!tabs.length) tabs.push({ name: "first_tab", sections: [] });
    return tabs[tabs.length - 1];
  };
  const ensureSection = (): Section => {
    const tab = ensureTab();
    if (!tab.sections.length) tab.sections.push(newSection());
    return tab.sections[tab.sections.length - 1];
  };
  const ensureColumn = (): Column => {
    const section = ensureSection();
    if (!section.columns.length) section.columns.push(newColumn());
    return section.columns[section.columns.length - 1];
  };

  for (const field of fields) {
    if (field.fieldtype === TAB_BREAK) {
      tabs.push({
        name: field.fieldname,
        label: field.label,
        dependsOn: field.depends_on,
        sections: [],
      });
    } else if (field.fieldtype === SECTION_BREAK) {
      ensureTab().sections.push(newSection(field));
    } else if (field.fieldtype === COLUMN_BREAK) {
      ensureSection().columns.push(newColumn(field));
    } else if (!DROPPED_FIELDTYPES.has(field.fieldtype)) {
      // Keep statically-hidden data fields in the schema (`mapField` marks them
      // `hidden`, and `FormLayoutColumn` filters them out at render time) rather
      // than dropping them here — so a field-property override (`FieldNode`'s
      // `override.hidden`) can still target them instead of silently
      // no-op'ing on a field that was never in the schema.
      ensureColumn().fields.push(
        mapField(markMasked(field, maskedFields), childMetas, decorate)
      );
    }
  }

  return tabs;
}
