<!-- One side panel row that draws the registry's control for its field: the value at rest, the
     control while open. It reads and writes the record through `DocKey`, `UpdateKey` and `CommitKey`. -->
<template>
	<div v-if="!hidden" ref="wrapper" @pointerdown.capture="press">
		<FieldDescription
			v-if="field.description"
			:id="descriptionId"
			:html="field.description"
			class="sr-only"
		/>
		<component
			:is="kind.bare ? SidePanelBareRow : SidePanelField"
			:label="field.label ?? field.fieldname"
			:required="field.reqd"
			:description="field.description"
			:error="!!message"
			:read-only="!interactive || !!missingType"
			:href="showsRest && !summary ? recordLink.href.value : null"
			:href-label="openLabel"
			@open="recordLink.open"
		>
			<div
				v-if="editing || kind.inPlace"
				ref="cell"
				class="field min-w-0"
				:style="restHeight ? { '--panel-rest-h': `${restHeight}px` } : undefined"
				:data-fieldname="field.fieldname"
				@focusin="describe"
				@focusout="onFocusout"
				@keydown.capture="onCellKey"
				@keydown.escape="cancel"
			>
				<!-- `ui.props` binds first so it cannot clobber `field` or `modelValue`; Vue merges
				     duplicate listeners, so `ui.on.change` and the close-on-commit both fire. -->
				<component
					:is="field.ui?.component ?? control"
					v-bind="controlProps"
					:field="controlField"
					:modelValue="doc[field.fieldname]"
					:error="kind.drawsErrorText ? undefined : error"
					@update:modelValue="edit"
					@change="commit"
					v-on="field.ui?.on ?? {}"
				/>
			</div>
			<Tooltip v-else :text="missingType" :disabled="!missingType">
				<SidePanelRowRest
					ref="restView"
					:field="field"
					:value="value"
					:display="display"
					:placeholder="placeholder"
					:interactive="interactive"
					:pickable="pickable"
					:blocked="missingType"
					:chips="kind.chips"
					:multiline="kind.multiline"
					:image-url="imageUrl"
					:error="!!error"
					:focusable="interactive && pickable"
					:described-by="field.description ? descriptionId : undefined"
					@click="open"
					@focus="onRestFocus"
					@keydown.self="onRestKey"
				>
					<template v-if="slots.rest" #default="restProps">
						<slot name="rest" v-bind="restProps" />
					</template>
				</SidePanelRowRest>
			</Tooltip>
			<template v-if="showsRest && hasActions" #actions>
				<span
					v-if="summary"
					class="lucide-arrow-up-right size-3.5 shrink-0 cursor-pointer text-ink-gray-5"
					aria-hidden="true"
					@click="open"
				/>
				<DataOpenLink
					v-else-if="opensAddress"
					:address="address!"
					class="grid shrink-0 opacity-0 focus-visible:opacity-100 group-focus-within/field:opacity-100 group-hover/field:opacity-100"
				/>
				<!-- Shown on hover where the open input draws it, so opening the row does not move it. -->
				<span
					v-else-if="barcode"
					class="flex opacity-0 group-focus-within/field:opacity-100 group-hover/field:opacity-100"
					@click="open"
				>
					<BarcodeMark :code="display" :options="field.options" />
				</span>
				<span v-if="phone || email" class="-my-1 flex shrink-0 items-center">
					<FieldActionButtons
						:field="field"
						:value="doc[field.fieldname]"
						:record="actionRecord"
					/>
				</span>
			</template>
		</component>
		<ImagePreview
			v-if="imageUrl"
			v-model:open="previewing"
			:url="imageUrl"
			:title="field.label ?? ''"
		/>
		<span
			v-if="message"
			:id="messageId"
			class="ms-[138px] line-clamp-2 px-2 text-sm text-ink-red-6"
			:title="message"
		>
			{{ message }}
		</span>
	</div>
</template>

<script setup lang="ts">
import { computed, inject, ref, useId } from "vue";
import { Tooltip } from "frappe-ui";
import { CommitKey, DocKey, NO_COMMIT, UpdateKey, ResolveFieldKey } from "../FormLayout/types";
import type { FieldNode } from "../FormLayout/types";
import {
	FieldErrorsKey,
	LinkTitlesKey,
	fieldErrorKey,
	isEmailField,
	isPhoneField,
} from "../Fields/types";
import { getFieldComponent } from "../Fields/fieldTypes";
import { dataHref } from "../Fields/dataOptions";
import { useDynamicLinkType } from "../Fields/useDynamicLinkType";
import { useRecordLink } from "../Fields/useRecordLink";
import BarcodeMark from "../Fields/BarcodeMark.vue";
import DataOpenLink from "../Fields/DataOpenLink.vue";
import FieldActionButtons from "../Fields/FieldActionButtons.vue";
import FieldDescription from "../Fields/FieldDescription.vue";
import { useFieldDisplay } from "../FormLayout/useFieldDisplay";
import { htmlToText, isEmptyHtml } from "../RichText/html";
import { translate as __ } from "../../utils/translate";
import { usePhone } from "../../composables/usePhone";
import ImagePreview from "./ImagePreview.vue";
import SidePanelBareRow from "./SidePanelBareRow.vue";
import SidePanelField from "./SidePanelField.vue";
import SidePanelRowRest from "./SidePanelRowRest.vue";
import { withoutOwnRecordPrefix } from "./ownRecordPrefix";
import { rowKind } from "./rowKinds";
import { useSidePanelRow } from "./useSidePanelRow";

const props = defineProps<{
	field: FieldNode;
	/** The record the row sits on, named to the field actions on a Phone or Email row. */
	record?: { doctype: string; name: string };
	/** Draws nothing, such as an Image row whose Attach Image the panel already draws. */
	hidden?: boolean;
	/** Whether the host's Details draws a heavy field (JSON, Table…): its row then opens there with `expand`; else it edits in place. */
	summaryOpensDetails?: (fieldname: string) => boolean;
	/** The host's email action already writes to an Email row's address, so the row drops its mailto arrow. */
	suppressMailto?: boolean;
}>();
const emit = defineEmits<{ expand: [field: FieldNode] }>();
const slots = defineSlots<{
	/** The value while the field is not being edited; without it the row draws the kit's read view.
	 *  An in-place row (Check, Rating…) always draws its control, so it never shows this. */
	rest?: (props: {
		field: FieldNode;
		value: unknown;
		display: string;
		placeholder: string;
	}) => any;
}>();

const doc = inject(DocKey) ?? missing("DocKey");
const update = inject(UpdateKey) ?? missing("UpdateKey");
const channel = inject(CommitKey, NO_COMMIT);
const resolveField = inject(ResolveFieldKey, getFieldComponent);
const titles = inject(LinkTitlesKey, null);
const errors = inject(FieldErrorsKey, null);
const displayField = useFieldDisplay();

const kind = computed(() => rowKind(props.field));
const summary = computed(
	() => kind.value.heavy && !!props.summaryOpensDetails?.(props.field.fieldname)
);
const control = computed(() => resolveField(props.field.fieldtype));
const value = computed(() => doc.value[props.field.fieldname]);
const messageId = useId();
const descriptionId = useId();

const {
	editing,
	pointerOpen,
	restHeight,
	wrapper,
	cell,
	open,
	edit,
	commit,
	cancel,
	press,
	onRestFocus,
	onRestKey,
	onCellKey,
	onFocusout,
} = useSidePanelRow({
	value: () => value.value,
	update: (next) => {
		update(props.field.fieldname, next);
		channel.pending(props.field.fieldname, next);
	},
	commit: (next) => channel.commit(props.field.fieldname, next),
	restore: (opening) => {
		channel.discard?.(props.field.fieldname);
		update(props.field.fieldname, opening);
	},
	canEdit: () => !props.field.readOnly && pickable.value && !missingType.value,
	opensElsewhere: () => summary.value || props.field.fieldtype === "Image",
	openElsewhere: () => {
		if (props.field.fieldtype !== "Image") return emit("expand", props.field);
		previewing.value = !!imageUrl.value;
	},
	multiline: () => kind.value.multiline,
	richText: () => props.field.fieldtype === "Text Editor",
	shownText: () => display.value,
	restElement: () => restView.value?.root ?? null,
	restText: () => restView.value?.clamped ?? null,
});
const showsRest = computed(() => !editing.value && !kind.value.inPlace);

const restView = ref<InstanceType<typeof SidePanelRowRest> | null>(null);

const error = computed(() => errors?.value[fieldErrorKey(props.field.fieldname)]);
const message = computed(() => {
	const { doctype, name } = doc.value;
	return [error.value ?? []]
		.flat()
		.map((one) =>
			withoutOwnRecordPrefix(String(one), [doctype, doctype ? __(doctype) : undefined], name)
		)
		.join(" ");
});

// Without the child table's Link field there is nothing to pick from, so the row stays closed.
const pickable = computed(
	() =>
		!kind.value.chips ||
		!!props.field.childFields?.find((f) => f.fieldtype === "Link")?.options
);
const imageUrl = computed(() =>
	props.field.fieldtype === "Image" ? doc.value[props.field.options ?? ""] || "" : ""
);
const previewing = ref(false);
const interactive = computed(() => summary.value || !props.field.readOnly || !!imageUrl.value);

// An editable Dynamic Link with no type stays shut too, and says which field to set.
const isPhone = usePhone();
const dynamicLink = useDynamicLinkType(() => props.field);
const missingType = computed(() => (props.field.readOnly ? "" : dynamicLink.missingType.value));

// The field's own placeholder shows at rest, on hover and in the editor; `Add <Label>...` only without one.
// A Geolocation row reads "Set location" when empty, as in Details.
const placeholder = computed(() => {
	if (missingType.value && isPhone.value) return missingType.value;
	return interactive.value &&
		!summary.value &&
		props.field.fieldtype !== "Image" &&
		props.field.fieldtype !== "Geolocation"
		? props.field.placeholder || __("Add {0}...", [props.field.label ?? props.field.fieldname])
		: "";
});

// Only a script's own control gets `ui.props` as they are; a stock control draws the row's ghost box,
// so a `variant` there does not apply.
const controlProps = computed(() => {
	const { variant: _variant, ...stockProps } = props.field.ui?.props ?? {};
	if (props.field.ui?.component) return props.field.ui.props ?? {};
	return {
		...stockProps,
		panel: !(kind.value.heavy && !summary.value),
		...(kind.value.drawsErrorText ? {} : { errorId: messageId }),
		openPicker: pointerOpen.value,
		...(phone.value || email.value ? { record: actionRecord.value } : {}),
	};
});
const controlField = computed(() => ({
	...props.field,
	label: undefined,
	description: undefined,
	placeholder: placeholder.value,
}));

// A Text Editor row shows the text of its HTML and a Markdown Editor row its source, over the
// lines the open editor shows; the summary read views show one line.
const display = computed(() => {
	if (props.field.masked) return displayField(props.field, value.value);
	if (props.field.fieldtype === "Text Editor") return richTextLine(value.value);
	if (props.field.fieldtype === "Markdown Editor") return String(value.value ?? "");
	return displayField(props.field, value.value, { doc: doc.value });
});

// A value of only an image has no text, yet is not empty.
function richTextLine(html: string | null | undefined) {
	const text = htmlToText(html);
	if (text || isEmptyHtml(html)) return text;
	return /<img\b/i.test(html ?? "") ? __("Image") : __("Media");
}

const phone = computed(() => !props.field.masked && isPhoneField(props.field));
const email = computed(() => !props.field.masked && isEmailField(props.field));
const actionRecord = computed(() =>
	props.record
		? { doctype: props.record.doctype, name: props.record.name, surface: "record" as const }
		: undefined
);
const address = computed(() => dataHref(props.field, value.value));
// An editable row's click opens its editor, so its address waits on the arrow.
const opensAddress = computed(
	() =>
		!!address.value &&
		(address.value.kind === "web" ||
			(interactive.value && !(email.value && props.suppressMailto)))
);
const barcode = computed(() => props.field.fieldtype === "Barcode" && !!display.value);
const hasActions = computed(
	() => summary.value || opensAddress.value || phone.value || email.value || barcode.value
);

// a masked Link holds a placeholder, which names no record
const recordLink = useRecordLink(linkedDoctype, () =>
	props.field.masked ? null : value.value || null
);
const openLabel = computed(() => {
	const title = titles?.value[`${linkedDoctype()}::${value.value}`];
	return __("Open {0}", [title ?? display.value]);
});

function linkedDoctype(): string {
	const { fieldtype, options } = props.field;
	if (fieldtype === "Link") return options ?? "";
	return dynamicLink.doctype.value;
}

function missing(key: string): never {
	throw new Error(`SidePanelFieldRow needs a ${key} provider: the record it reads and writes.`);
}

// A screen reader reads the label's description with the field that takes focus.
function describe(event: FocusEvent) {
	const target = event.target as HTMLElement;
	if (!props.field.description || cell.value?.contains(event.relatedTarget as Node)) return;
	const ids = new Set(target.getAttribute("aria-describedby")?.split(" "));
	target.setAttribute("aria-describedby", [...ids, descriptionId].join(" ").trim());
}
</script>
