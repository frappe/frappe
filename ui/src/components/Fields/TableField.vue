<template>
	<TableCards
		v-if="isPhone"
		:rows="rows"
		:columns="columns"
		:cellField="cellField"
		:cellText="cardText"
		:rowInvalid="hasRowError"
		:label="field.label"
		:required="field.reqd"
		:error="error"
		:canAdd="canAddRows"
		@open="(row: Record<string, any>) => openEdit({ row })"
		@add="insertRow(rows.length, identify(newRow()))"
	>
		<template v-if="field.description && !error?.length" #description>
			<p class="text-p-sm text-ink-gray-6"><FieldDescription :html="field.description" /></p>
		</template>
	</TableCards>
	<Grid
		v-else
		v-model="rows"
		:columns="columns"
		:disabled="field.readOnly"
		:cannotAddRows="field.cannotAddRows"
		:cannotDeleteRows="field.cannotDeleteRows"
		:rowClickEdits="rowClickEdits"
		:label="field.label"
		:description="field.description"
		:required="field.reqd"
		:error="error"
		:cellError="cellError"
		:newRow="newRow"
		:parsePaste="pasteCell"
		@change="(r: Record<string, any>[]) => emit('change', r)"
		@commit="onCellCommit"
		@add="onRowAdd"
		@remove="onRowRemove"
		@edit="openEdit"
	>
		<template v-if="settings" #settings>
			<component :is="settings" :field="field" />
		</template>
		<template v-if="field.description && !error?.length" #description>
			<FieldDescription :html="field.description" />
		</template>
		<template #cell="{ row, column, value, update, commit }">
			<!-- Resolve conditionals against THIS row (so per-row conditions match the
			     row-edit dialog, and `row` lets a cell resolve `options`-to-sibling-field
			     like a Currency code against its own row). The single-item `v-for` binds
			     the resolved field to `f` once per cell: `cellField` re-runs
			     `resolveFieldConditionals` (potentially an `eval:` `new Function`), so
			     binding once avoids repeating that work for every `f.` reference below. -->
			<template v-for="f in [cellField(column.fieldname, row)]" :key="column.fieldname">
				<template v-if="!f.hidden">
					<!-- Fieldtypes whose editor can't fit a single-row cell (multi-line
					     code editors, nested grids, display-only blocks) render a compact
					     read-only summary here; the row-edit dialog renders the real
					     control. Button stays inline — it carries no value and its label
					     fits a cell. -->
					<span
						v-if="isSummaryField(f)"
						class="truncate px-2 py-1 text-sm text-ink-gray-5"
						:title="cellSummary(f, value, row)"
					>
						{{ cellSummary(f, value, row) }}
					</span>
					<div
						v-else-if="isCentered(column.fieldname)"
						class="flex w-full items-center justify-center"
					>
						<component
							:is="cellControl(f)"
							:field="f"
							:modelValue="value"
							:row="row"
							@update:modelValue="(v: any) => editCell(update, f, row, v)"
							@change="commit"
							v-bind="f.ui?.props"
							v-on="cellListeners(f, row)"
						/>
					</div>
					<div
						v-else-if="isTextarea(f)"
						class="grid-one-line w-full text-p-sm"
						:class="f.readOnly ? 'text-ink-gray-5' : 'text-ink-gray-8'"
						:data-preview="oneLine(value)"
					>
						<component
							:is="cellControl(f)"
							:field="f"
							:modelValue="value"
							:row="row"
							@update:modelValue="(v: any) => editCell(update, f, row, v)"
							@change="commit"
							v-bind="f.ui?.props"
							v-on="cellListeners(f, row)"
						/>
					</div>
					<component
						:is="cellControl(f)"
						v-else
						class="w-full"
						:field="f"
						:modelValue="value"
						:row="row"
						@update:modelValue="(v: any) => editCell(update, f, row, v)"
						@change="commit"
						v-bind="f.ui?.props"
						v-on="cellListeners(f, row)"
					/>
				</template>
				<template v-else>
					<!-- Empty vnode, not nothing: a comments-only slot makes Vue fall back to
					     Grid's default `#cell`, which prints the raw value. -->
					<span class="w-full" />
				</template>
			</template>
		</template>
	</Grid>

	<!-- Row-edit: render the full row as a FormLayout form (Grid only emits `edit`).
	     The row object itself is the model — the dialog writes through, the way a
	     grid cell already does. On a phone the same form sits in a sheet. -->
	<TableRowSheet
		v-if="isPhone"
		v-model:open="showEdit"
		:title="dialogTitle"
		:index="editIndex"
		:count="rows.length"
		:canAdd="canAddRows"
		:movable="!field.readOnly"
		:deletable="canDeleteRows"
		@insertBelow="insertRow(editIndex + 1, identify(newRow()))"
		@duplicate="insertRow(editIndex + 1, copyRow(rows[editIndex]))"
		@move="(to: number) => moveRow(editIndex, to)"
		@delete="removeRow(editIndex)"
	>
		<FormLayout
			v-if="editRow"
			v-model:doc="editRow"
			:layout="editLayout"
			:doctype="field.options"
		/>
	</TableRowSheet>
	<Dialog v-else v-model:open="showEdit" :title="dialogTitle" size="3xl">
		<FormLayout
			v-if="editRow"
			v-model:doc="editRow"
			:layout="editLayout"
			:doctype="field.options"
		/>
	</Dialog>
</template>

<script setup lang="ts">
import {
	computed,
	defineAsyncComponent,
	inject,
	nextTick,
	provide,
	ref,
	shallowRef,
	watch,
} from "vue";
import type { Component } from "vue";
import { Dialog } from "frappe-ui";
import { Grid } from "../Grid";
import TableCards from "./TableCards.vue";
import TableRowSheet from "./TableRowSheet.vue";
import TextareaField from "./TextareaField.vue";
import ReadOnlyField from "./ReadOnlyField.vue";
import { drawsReadValue } from "./readView";
import { gridColumnWidth } from "./gridColumnWidth";
import type { GridColumn } from "../Grid";
import { htmlToText } from "../RichText/html";
import { fieldsToLayout } from "../FormLayout/fieldsToLayout";
import { NUMBER_FIELDTYPES } from "../FormLayout/formatNumber";
import { resolveFieldConditionals } from "../FormLayout/resolveLayout";
import { layoutFields, newRowValues } from "../FormLayout/newRowValues";
import {
	CommitKey,
	DocKey,
	FieldErrorsKey,
	FieldLabelKey,
	NO_COMMIT,
	ParentDocKey,
	TableSettingsKey,
	fieldErrorKey,
} from "./types";
import { copyRow, identify, rowKey } from "./rowIdentity";
import { parsePastedText } from "./parseText";
import { ResolveFieldKey } from "../FormLayout/types";
import type { CommitChannel, FieldError, RowAddress } from "./types";
import type { FieldComponentEmits, FieldComponentProps } from "./types";
import type { FieldNode, FormLayoutSchema } from "../FormLayout/types";
import FieldDescription from "./FieldDescription.vue";
import { useFieldDisplay } from "../FormLayout/useFieldDisplay";
import { usePhone } from "../../composables/usePhone";

// Async to break the module cycle (fieldTypes → TableField → FormLayout → fieldTypes).
const FormLayout = defineAsyncComponent(() => import("../FormLayout/FormLayout.vue"));

const props = defineProps<FieldComponentProps>();
const emit = defineEmits<FieldComponentEmits>();

// Reuse the form's fieldtype registry so each cell uses the registered (app-overridable) component.
const resolveField = inject(ResolveFieldKey)!;

// Expose this table's doc as the *parent* for its rows so rows resolve parent-scoped
// options. Without it, the dialog's nested FormLayout shadows `DocKey`, desyncing
// currency formatting from the grid. Null at the top level.
const parentDoc = inject(DocKey, null);
provide(ParentDocKey, parentDoc);

// A cell names its row's fields; one on the parent is the provider's above.
const parentLabel = inject(FieldLabelKey, null);
provide(FieldLabelKey, (fieldname) => {
	const { childFields = [], childLayout = [] } = props.field;
	const fields = [...childFields, ...layoutFields(childLayout)];
	return fields.find((f) => f.fieldname === fieldname)?.label ?? parentLabel?.(fieldname);
});

const commit = inject(CommitKey, NO_COMMIT);

// The row-edit dialog's FormLayout would otherwise commit the child's fieldnames
// as if they were the parent's, so its commits are re-addressed to the open row.
// Without an address the channel would fall back to the bare fieldname, firing
// the PARENT's handler for a child field — the misfire this wrapper exists to
// prevent — so a commit arriving with no open row is dropped instead.
const rowChannel: CommitChannel = {
	pending: (fieldname, value) => withAddress((row) => commit.pending(fieldname, value, row)),
	commit: (fieldname, value) => withAddress((row) => commit.commit(fieldname, value, row)),
	discard: (fieldname) => withAddress((row) => commit.discard?.(fieldname, row)),
	rowChanged: (row, change) => commit.rowChanged(row, change),
};
provide(CommitKey, rowChannel);

const errors = inject(FieldErrorsKey, null);

const settings = inject(TableSettingsKey, null);

function cellError(row: Record<string, any>, column: GridColumn): FieldError | undefined {
	const key = rowKey(row);
	if (!errors || !key) return undefined;
	const { fieldname } = column;
	const error =
		errors.value[fieldErrorKey({ parentfield: props.field.fieldname, key, fieldname })];
	return error && !cellField(fieldname, row).hidden ? error : undefined;
}

// The dialog's fields are addressed by their bare fieldname, so its errors are the open row's.
const rowErrors = computed<Record<string, FieldError>>(() => {
	const row = editAddress();
	if (!errors || !row) return {};
	const found = layoutFields(editLayout.value).map((f): [string, FieldError | undefined] => [
		f.fieldname,
		errors.value[fieldErrorKey({ ...row, fieldname: f.fieldname })],
	]);
	return Object.fromEntries(found.filter(([, error]) => error));
});
provide(FieldErrorsKey, errors && rowErrors);

function withAddress(dispatch: (row: RowAddress) => void) {
	const row = editAddress();
	if (row) dispatch(row);
}

function editAddress(): RowAddress | undefined {
	return editKey.value === null
		? undefined
		: { parentfield: props.field.fieldname, key: editKey.value };
}

function addressOf(row: Record<string, any>): RowAddress {
	return { parentfield: props.field.fieldname, key: rowKey(identify(row))! };
}

function newRow(): Record<string, any> {
	const fields = props.field.childLayout
		? layoutFields(props.field.childLayout)
		: props.field.childFields ?? [];
	return newRowValues(fields);
}

// A pasted cell takes only what its control would: never a cell the reader cannot edit.
function pasteCell(row: Record<string, any>, column: GridColumn, text: string) {
	const f = cellField(column.fieldname, row);
	if (f.hidden || f.readOnly || f.permDenied || isSummaryField(f) || f.fieldtype === "Button") {
		return null;
	}
	const options = typeof f.options === "string" ? f.options : undefined;
	return { value: parsePastedText(f.fieldtype, text, options) };
}

// A cell being typed owes a commit too: a save mid-edit must fire its handler.
function editCell(
	update: (value: any) => void,
	field: FieldNode,
	row: Record<string, any>,
	value: any
) {
	update(value);
	commit.pending(field.fieldname, value, addressOf(row));
}

function onCellCommit({
	row,
	column,
	pasted,
}: {
	row: Record<string, any>;
	column: GridColumn;
	pasted?: boolean;
}) {
	const value = row[column.fieldname];
	commit.commit(column.fieldname, value, addressOf(row));
	// A typed value reaches `ui.on.change` through its control; a pasted one has none.
	if (pasted) cellListeners(cellField(column.fieldname, row), row).change?.(value);
}

function onRowAdd({ row }: { row: Record<string, any> }) {
	commit.rowChanged(addressOf(row), "add");
	// A new row's cells only read here, so its dialog opens to fill it (as desk v1 does).
	if (rowClickEdits.value) openEdit({ row });
}

function onRowRemove({ rows: removed }: { rows: Record<string, any>[] }) {
	for (const row of removed) commit.rowChanged(addressOf(row), "remove");
}

// Per-fieldtype alignment, applied to header + cells so they agree. Numeric
// right-aligns (desk); checkbox/rating center.
const CENTERED_FIELDTYPES = new Set(["Check", "Rating"]);

// Fieldtypes whose editor can't live in a 34px cell; the row-edit dialog draws the control.
// Button is not here: it carries no value and its label fits a cell.
const SUMMARY_FIELDTYPES = new Set([
	"Code",
	"JSON",
	"Markdown Editor",
	"HTML Editor",
	"Text Editor",
	"Table",
	"Table MultiSelect",
	"Image",
	"Heading",
	"HTML",
]);

// Cells normally drop their label (the header carries it), but a couple of
// fieldtypes render the label as content: Button labels its action, and a
// Heading's summary echoes it.
const KEEP_CELL_LABEL = new Set(["Button", "Heading"]);

function alignFor(fieldtype: string): GridColumn["align"] {
	if (NUMBER_FIELDTYPES.includes(fieldtype)) return "right";
	if (CENTERED_FIELDTYPES.has(fieldtype)) return "center";
	return undefined;
}

const columns = computed<(FieldNode & Pick<GridColumn, "align" | "minWidth">)[]>(() =>
	(props.field.childFields ?? [])
		.filter((c) => !c.override?.hidden)
		.map((c) => ({ ...c, align: alignFor(c.fieldtype), minWidth: gridColumnWidth(c) }))
);

// Label-less copies keyed by fieldname: the header already shows the label, so cells
// drop it (else every control repeats the heading) — except the few fieldtypes whose
// label IS their content (`KEEP_CELL_LABEL`). Keyed because the Grid slot hands back a
// minimal column shape, not the full FieldMeta.
const cellFields = computed<Record<string, FieldNode>>(() =>
	Object.fromEntries(
		columns.value.map((c) => [
			c.fieldname,
			{
				...c,
				label: KEEP_CELL_LABEL.has(c.fieldtype) ? c.label : undefined,
				description: undefined,
			},
		])
	)
);

// Editable Grid off: cells only read, and a row click opens the (editable) row dialog.
const rowClickEdits = computed(() => props.field.editableGrid === false);

// Resolve the cell's conditionals against `row` (doc) and the table's doc (parent, so
// `eval:parent.x` reaches it). Reactive, so the cell re-resolves on in-place edits.
// A read-only table, or one edited in the dialog, forces every cell read-only (only ever
// adds, never lifts it).
function cellField(fieldname: string, row: Record<string, any>): FieldNode {
	const f = resolveFieldConditionals(cellFields.value[fieldname], row, parentDoc?.value ?? row);
	return props.field.readOnly || rowClickEdits.value ? { ...f, readOnly: true } : f;
}

// Bind the node's `ui.on` handlers onto the cell, injecting the row as a trailing
// arg (`on.click(event, row)` / `on.change(value, row)`) — top-level fields get no
// row, so the convention is back-compatible. Composed handler arrays all fire.
// Returned alongside the grid's own `@change`/`@update:modelValue`; Vue merges
// same-event listeners so both the row-write and any `ui.on.change` run.
function cellListeners(
	field: FieldNode,
	row: Record<string, any>
): Record<string, (...args: any[]) => void> {
	const on = field.ui?.on;
	if (!on) return {};
	const bound: Record<string, (...args: any[]) => void> = {};
	for (const [event, handler] of Object.entries(on)) {
		const handlers = Array.isArray(handler) ? handler : [handler];
		bound[event] = (...args: any[]) => handlers.forEach((h) => h(...args, row));
	}
	return bound;
}

// Center compact controls at natural size (a full-width checkbox/rating looks broken).
function isCentered(fieldname: string): boolean {
	return CENTERED_FIELDTYPES.has(cellFields.value[fieldname].fieldtype);
}

function isSummaryField(field: FieldNode): boolean {
	return SUMMARY_FIELDTYPES.has(field.fieldtype);
}

// A textarea cannot cut its text with an ellipsis, so an idle cell shows its value on one line.
function isTextarea(field: FieldNode): boolean {
	return cellControl(field) === TextareaField;
}

function cellControl(field: FieldNode): Component {
	if (drawsReadValue(field)) return ReadOnlyField;
	return field.ui?.component ?? resolveField(field.fieldtype);
}

// One line of read-only text for a summary cell: a count, presence, a label, or the text.
function cellSummary(field: FieldNode, value: any, row: Record<string, any>): string {
	switch (field.fieldtype) {
		case "Table": {
			const n = Array.isArray(value) ? value.length : 0;
			return n ? `${n} row${n === 1 ? "" : "s"}` : "—";
		}
		case "Table MultiSelect": {
			const n = Array.isArray(value) ? value.length : 0;
			return n ? `${n} selected` : "—";
		}
		case "Image": {
			// Image mirrors the sibling field named in `options` (else its own value).
			const url = field.options ? row?.[field.options] : value;
			return url ? "Image" : "—";
		}
		case "Heading":
			return field.label ?? "";
		case "Text Editor":
			return oneLine(htmlToText(value)) || "—";
		case "HTML":
			return oneLine(htmlToText(field.options)) || "HTML";
		default:
			// Code / JSON / Markdown Editor / HTML Editor — collapse to a single line.
			return oneLine(value) || "—";
	}
}

function oneLine(value: any): string {
	return value == null ? "" : String(value).replace(/\s+/g, " ").trim();
}

const rows = computed<Record<string, any>[]>({
	get: () => (Array.isArray(props.modelValue) ? props.modelValue : []),
	set: (v) => emit("update:modelValue", v),
});

// --- Row-edit dialog ---------------------------------------------------------

// The dialog holds an ADDRESS, not a row reference: a save replaces every row
// object (`paintSaved`) and the parent may reorder the array underneath, so the
// row is re-found by `name ?? __row_id` on every access — the shape `page.rows`'
// handles use. `editKey` null = dialog closed.
const editKey = ref<string | null>(null);
// The row object the reader clicked. Only a tiebreak, never the address: a
// script that duplicates a saved row (`{ ...products[0] }`) copies its `name`,
// so two rows can answer to one key and a bare first-match would open on the
// wrong one. Deliberately NOT a position — a reorder leaves the index pointing
// at the other row while its key still matches, which is the same wrong answer
// arrived at more confidently. A save replaces every row object, so this goes
// stale by design; the key is what survives it.
let openedRow: Record<string, any> | null = null;
// The row as it opened: a layout chosen against the live row would swap while a condition's field is typed.
const openedValues = shallowRef<Record<string, any> | null>(null);

const editIndex = computed(() => {
	if (editKey.value === null) return -1;
	const matching = answering();
	if (matching.length <= 1) return matching[0] ?? -1;
	const clicked = openedRow ? rows.value.indexOf(openedRow) : -1;
	// The clicked row still has to answer to the address: a script can rename a
	// row under the dialog, and then it is no longer the row that was opened.
	if (clicked !== -1 && rowKey(rows.value[clicked]) === editKey.value) return clicked;
	// Two rows answer to this address and the object that told them apart is gone
	// (a save replaces every row object). There is no answer left, only a guess —
	// and guessing is how the reader silently edits the other row, so the dialog
	// closes on the same rule as a row that has vanished.
	return -1;
});

/** Every row currently answering to the open address, by index. */
function answering(): number[] {
	const found: number[] = [];
	rows.value.forEach((row, index) => {
		if (rowKey(row) === editKey.value) found.push(index);
	});
	return found;
}

// Writable, though `FormLayout` only ever mutates it: a getter-only computed
// would swallow a reassignment in production and warn only in dev.
const editRow = computed<Record<string, any> | null>({
	get: () => (editIndex.value === -1 ? null : rows.value[editIndex.value]),
	set: (row) => {
		if (row && editIndex.value !== -1) rows.value[editIndex.value] = row;
	},
});

// Open exactly while the address resolves. When it stops — the row is removed,
// reordered out by the parent, or detached by a save (the server strips
// `__row_id`, so a row added this session has neither identifier afterwards) —
// the dialog closes, rather than staying open with every keystroke going nowhere.
const showEdit = computed({
	get: () => editRow.value !== null,
	set: (open) => {
		if (!open) closeEdit();
	},
});

// Closing is a WRITE, not a derivation: leaving `editKey` set would re-open the
// dialog by itself the moment a row answering to that key came back — which the
// save-conflict path does routinely (it repaints the server's rows, then
// re-applies the reader's).
watch(editRow, (row) => {
	if (row) return;
	// An ambiguous close looks identical to a removal from the outside, so say so:
	// the rows are still there, and the reader's edits stopped landing.
	if (import.meta.env?.DEV && answering().length > 1) {
		console.warn(
			`[TableField] closed the row-edit dialog for "${props.field.fieldname}": ` +
				`${answering().length} rows answer to ${editKey.value}, and the row that was ` +
				`opened is no longer among them. Rows that share a name cannot be told apart ` +
				`once a save replaces them — give a copied row a fresh identity instead of ` +
				`reusing its name.`
		);
	}
	closeEdit();
});

function closeEdit() {
	editKey.value = null;
	openedRow = null;
	openedValues.value = null;
}

const dialogTitle = computed(() =>
	editIndex.value === -1 ? "" : `${props.field.label ?? "Row"} — Row ${editIndex.value + 1}`
);

// Dialog renders the row's layout, else the child's full form via `childLayout`; fall back
// to a flat form of the visible columns when absent. A read-only table forces every field read-only.
const editLayout = computed(() => {
	const opened = openedValues.value;
	const base =
		(opened && props.field.rowLayout?.(opened)) ??
		props.field.childLayout ??
		fieldsToLayout(columns.value);
	return props.field.readOnly ? readOnlyLayout(base) : base;
});

// Force every field read-only, returning a fresh tree (never mutates the shared layout).
function readOnlyLayout(schema: FormLayoutSchema): FormLayoutSchema {
	return schema.map((tab) => ({
		...tab,
		sections: tab.sections.map((section) => ({
			...section,
			columns: section.columns.map((column) => ({
				...column,
				fields: column.fields.map((f) => ({ ...f, readOnly: true })),
			})),
		})),
	}));
}

function openEdit({ row }: { row: Record<string, any> }) {
	// `identify` covers a row that reached the table with neither a name nor an id
	// (a script's own `push({})`), which would otherwise have no address at all.
	// The stamp is safe to write: such a row can only have been pushed this
	// session, so the document is already dirty, and `__row_id` never reaches the
	// server (`rowIdentity.ts`).
	editKey.value = addressOf(row).key;
	openedRow = row;
	openedValues.value = { ...row };
}

// --- Phone: cards and the row sheet --------------------------------------------

const isPhone = usePhone();
const display = useFieldDisplay();

const canAddRows = computed(
	() => !props.field.readOnly && !props.field.cannotAddRows && columns.value.length > 0
);
const canDeleteRows = computed(() => !props.field.readOnly && !props.field.cannotDeleteRows);

// A card's text for a cell, as a read-only grid cell would show it.
function cardText(field: FieldNode, row: Record<string, any>): string {
	const value = row[field.fieldname];
	if (isSummaryField(field)) return cellSummary(field, value, row);
	const unset = value == null || value === "";
	const zero = unset && !field.masked && NUMBER_FIELDTYPES.includes(field.fieldtype);
	const shown = zero ? 0 : value;
	return display(field, shown, { doc: parentDoc?.value, row, parentDoc: parentDoc?.value });
}

function hasRowError(row: Record<string, any>): boolean {
	const key = rowKey(row);
	if (!errors || !key) return false;
	const parentfield = props.field.fieldname;
	// A field hidden for this row has nothing to fix in its sheet, as `cellError` says.
	return (props.field.childFields ?? []).some(
		(f) =>
			!!errors.value[fieldErrorKey({ parentfield, key, fieldname: f.fieldname })] &&
			!resolveFieldConditionals(f, row, parentDoc?.value ?? row).hidden
	);
}

// As the grid does: the rows move, then the commit channel hears of the row
// change, so its handler finds an added row in the rows; `change` comes last.
function insertRow(index: number, row: Record<string, any>) {
	const next = [...rows.value];
	next.splice(index, 0, row);
	rows.value = next;
	commit.rowChanged(addressOf(row), "add");
	emit("change", next);
	// The sheet moves to the new row once the parent hands the rows back.
	nextTick(() => openEdit({ row }));
}

function moveRow(from: number, to: number) {
	const next = [...rows.value];
	next.splice(to, 0, ...next.splice(from, 1));
	rows.value = next;
	emit("change", next);
}

// The sheet closes by itself: its row no longer answers.
function removeRow(index: number) {
	const removed = rows.value[index];
	const next = rows.value.filter((_, i) => i !== index);
	rows.value = next;
	onRowRemove({ rows: [removed] });
	emit("change", next);
}

// There is no write-back: `FormLayout` mutates `doc.value[fieldname]` and never
// reassigns `doc.value` (FormLayout.vue:88-90), so binding the row object edits
// the row in the parent's array directly — the same in-place write the grid cells
// have always done. Nothing here reassigns the array either, so the dialog emits
// no `update:modelValue`/`change` for the whole table; `change` still fires from
// the Grid on cell commit, add, remove and reorder, so it keeps its meaning.
</script>

<style scoped>
/* The preview sits over the textarea, whose own text hides until it takes focus. */
.grid-one-line {
	position: relative;
}

.grid-one-line::after {
	content: attr(data-preview);
	content: attr(data-preview) / "";
	position: absolute;
	inset: 0;
	@apply px-2;
	line-height: 34px;
	overflow: hidden;
	white-space: nowrap;
	text-overflow: ellipsis;
	pointer-events: none;
}

.grid-one-line:focus-within::after {
	content: none;
}

.grid-one-line:not(:focus-within) :deep(textarea) {
	color: transparent;
}

/* Forced colours repaint the hidden text, so the preview steps aside. */
@media (forced-colors: active) {
	.grid-one-line::after {
		content: none;
	}
}
</style>
