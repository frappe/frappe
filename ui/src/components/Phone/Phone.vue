<template>
	<Combobox
		:id="inputId"
		v-model="countryCode"
		v-model:open="listOpen"
		:options="countryOptions"
		:disabled="disabled"
		:size="size"
		:label="label"
		:description="description"
		:error="error"
		:required="required"
		:class="attrs.class"
		:style="attrs.style"
		:placeholder="__('Search country')"
		:empty-text="__('No country found')"
		@keydown.esc="onSearchEscape"
	>
		<template v-if="$slots.label" #label="slotProps">
			<slot name="label" v-bind="slotProps" />
		</template>
		<template v-if="$slots.description" #description>
			<slot name="description" />
		</template>
		<template #trigger="{ open }">
			<!-- `trigger` is the slot a grid cell and a panel row strip the box of. -->
			<div
				data-slot="trigger"
				v-bind="dataAttrs"
				:class="[inputClasses, hasLabeling ? null : (attrs.class as any)]"
				:style="hasLabeling ? null : (attrs.style as any)"
				@focusout="onFocusout"
			>
				<!--
            Presses right of the selector must never toggle the popover, so
            this region and the suffix stop click/pointerdown (spec/combobox.md rule for
            interactive elements inside #trigger content).
          -->
				<div
					class="flex min-w-0 flex-1 items-center self-stretch"
					@click.stop
					@pointerdown.stop="onNumberPress"
				>
					<!-- Divider: one step darker on hover so it doesn't blend into
                 the shell's hover background (surface-gray-3 ≈ outline-gray-2). -->
					<div
						v-if="!isGhost"
						class="self-stretch border-l border-outline-gray-2"
						aria-hidden="true"
					/>
					<!-- ISD Code -->
					<span
						v-if="country"
						data-slot="isd"
						class="select-none leading-7"
						:class="[isdColor, isGhost ? null : 'ps-2', restingClass]"
					>
						{{ country.isd }}
					</span>
					<!-- Number Input -->
					<input
						:id="inputId"
						ref="numberInputRef"
						:value="number"
						data-slot="control"
						type="tel"
						inputmode="tel"
						autocomplete="tel"
						:class="numberInputClasses"
						:placeholder="placeholder"
						:disabled="disabled"
						:required="required"
						:aria-required="required || undefined"
						:aria-invalid="hasError || undefined"
						:aria-errormessage="hasError ? errorMessageId : undefined"
						:aria-describedby="describedBy"
						v-bind="attrsWithoutClassStyle"
						@input="onNumberInput"
						@change="onNumberChange"
						@focus="toCountry = null"
						@keydown.enter="commit"
						@keydown.tab.exact="toCountry = 'tab'"
					/>
				</div>

				<!-- Selector: the only region allowed to toggle the popover. After the number in the
				     DOM, so a label, autofocus and the grid reach the number first. -->
				<button
					type="button"
					data-slot="country"
					:data-state="open || countryPickerOpen ? 'open' : 'closed'"
					class="-order-1 flex shrink-0 items-center self-stretch focus:outline-none"
					:class="[
						isGhost
							? 'gap-0.5 pe-1 ps-2'
							: 'min-w-[50px] justify-center gap-1 rounded-l-4 px-2',
						disabled && 'cursor-not-allowed',
						restingClass,
					]"
					:disabled="disabled"
					:aria-label="
						country ? __('Country: {0}', [country.name]) : __('Select country')
					"
					:aria-haspopup="isPhone ? 'dialog' : 'listbox'"
					:aria-expanded="open || countryPickerOpen"
					@pointerdown="toCountry = 'press'"
				>
					<CountryFlag :country="country" />
					<span
						data-slot="chevron"
						class="lucide-chevron-down shrink-0 text-ink-gray-6 transition-transform duration-200 ease-[cubic-bezier(0.23,1,0.32,1)]"
						:class="[isGhost ? 'size-3' : 'size-4', open && 'rotate-180']"
					/>
				</button>

				<div
					v-if="$slots.suffix"
					class="flex items-center gap-2 self-stretch"
					:class="isGhost ? 'pe-2' : 'pe-[7px]'"
					@click.stop
					@pointerdown.stop="countryPickerOpen = false"
				>
					<slot name="suffix" />
				</div>
			</div>
		</template>

		<template #item="{ item, selected }">
			<div class="w-[max(calc(var(--reka-combobox-trigger-width)-0.5rem),16rem)]">
				<ItemListRow :size="size" :selected="selected">
					<template #prefix>
						<CountryFlag :country="item.country" loading="lazy" />
					</template>
					<template #label>
						<div class="truncate">{{ item.country.name }}</div>
					</template>
					<template #suffix>
						<span class="text-ink-gray-5">{{ item.country.isd }}</span>
					</template>
				</ItemListRow>
			</div>
		</template>
	</Combobox>
	<CountrySheet
		v-if="isPhone"
		v-model:open="countryPickerOpen"
		:value="country?.code"
		@pick="onCountryPick"
	/>
</template>

<script setup lang="ts">
import { Combobox, ItemListRow } from "frappe-ui";
import { inputFontSizeClasses, useInputLabeling } from "frappe-ui/experimental";
import { computed, nextTick, onBeforeUnmount, ref, useAttrs, useSlots, watch } from "vue";
import { usePhone } from "../../composables/usePhone";
import { translate as __ } from "../../utils/translate";
import CountryFlag from "./CountryFlag.vue";
import CountrySheet from "./CountrySheet.vue";
import type { PhoneEmits, PhoneProps, PhoneSlots } from "./types";
import { countries, getCountryFromCode } from "./utils";
import { usePhoneNumber } from "./usePhoneNumber";

defineOptions({
	inheritAttrs: false,
});

const props = withDefaults(defineProps<PhoneProps>(), {
	size: "sm",
	variant: "subtle",
});

const emit = defineEmits<PhoneEmits>();

const model = defineModel<string | null>({ default: "" });

defineSlots<PhoneSlots>();

const attrs = useAttrs();
const slots = useSlots();

const attrsWithoutClassStyle = computed(() => {
	return Object.fromEntries(
		Object.entries(attrs).filter(([key]) => key !== "class" && key !== "style")
	);
});

const { inputId, errorMessageId, describedBy, hasError, dataAttrs } = useInputLabeling(props, {
	size: () => props.size,
	variant: () => props.variant,
	disabled: () => props.disabled,
});

const hasLabeling = computed(() => {
	return Boolean(
		props.label || props.description || hasError.value || slots.label || slots.description
	);
});

const { country, number, type, pick, commit } = usePhoneNumber(model, (value) =>
	emit("change", value)
);

const numberInputRef = ref<HTMLInputElement | null>(null);

// Controlled because the whole shell is the popover anchor: presses on the
// number-input region count as "inside" for reka's outside-press dismiss,
// so the region closes the picker itself (see the template's pointerdown).
const countryPickerOpen = ref(false);

// Below 640px the countries open in a bottom sheet, and the Combobox never opens.
const isPhone = usePhone();
const listOpen = computed({
	get: () => !isPhone.value && countryPickerOpen.value,
	set: (open) => (countryPickerOpen.value = open),
});

// The ISD lives inside `label` so Combobox's built-in filtering matches
// country name and dial code alike; the slots render name and ISD apart.
const countryOptions = countries.map((country) => ({
	label: `${country.name} ${country.isd}`,
	value: country.code,
	country,
}));

const countryCode = computed<string | null>({
	get: () => country.value?.code ?? null,
	set: onCountryPick,
});

const isGhost = computed(() => props.variant === "ghost");

const textColor = computed(() => {
	return props.disabled ? "text-ink-gray-5" : "text-ink-gray-8";
});

// Beside an empty number the code is a hint, not a value.
const isdColor = computed(() => (number.value ? textColor.value : "text-ink-gray-4"));

// An empty number without a box stays blank until it is hovered or used, as other empty cells do.
const restingClass = computed(() =>
	isGhost.value && !number.value && !countryPickerOpen.value
		? "opacity-0 group-focus-within/phone:opacity-100 group-hover/phone:opacity-100"
		: null
);

const numberInputClasses = computed(() => [
	// The dial code is 4px before the number; without one the number starts where the code would.
	country.value ? "ps-1" : isGhost.value ? "ps-0" : "ps-2",
	"h-full min-w-0 flex-1 border-0 bg-transparent pe-2 outline-none focus:ring-0 focus-visible:ring-0 disabled:cursor-not-allowed",
	textColor.value,
	inputFontSizeClasses(props.size),
	props.disabled ? "placeholder-ink-gray-3" : "placeholder-ink-gray-4",
]);

const inputClasses = computed(() => {
	const sizeClasses = {
		sm: "h-7 rounded-4",
		md: "h-8 rounded-4",
		lg: "h-10 rounded-5",
	}[props.size];

	if (isGhost.value) {
		return [
			"group/phone flex w-full items-center border-0 bg-transparent",
			sizeClasses,
			inputFontSizeClasses(props.size),
		];
	}

	const variantClasses = props.disabled
		? [
				"cursor-not-allowed border bg-surface-gray-1",
				props.variant === "outline" ? "border-outline-gray-2" : "border-transparent",
		  ]
		: {
				subtle: "border border-[--surface-gray-2] bg-surface-gray-2 hover:border-outline-elevation-2 hover:bg-surface-gray-3 focus-within:bg-surface-base focus-within:border-outline-gray-4 focus-within:shadow-sm focus-within:hover:bg-surface-base focus-within:hover:border-outline-gray-4",
				outline:
					"border border-outline-gray-2 bg-surface-base hover:border-outline-gray-3 hover:shadow-sm focus-within:bg-surface-base focus-within:border-outline-gray-4 focus-within:shadow-sm focus-within:hover:border-outline-gray-4",
		  }[props.variant as "subtle" | "outline"];

	return [
		// The number focuses like a TextInput, by the shell's own look; the selector has no
		// look of its own, so the shell rings for it.
		"flex w-full items-center transition-colors has-[[data-slot=country]:focus-visible]:ring-2 has-[[data-slot=country]:focus-visible]:ring-outline-gray-3",
		sizeClasses,
		inputFontSizeClasses(props.size),
		variantClasses,
	];
});

// Focus is on its way to the selector, which belongs to the control: the edit goes on.
const toCountry = ref<"press" | "tab" | null>(null);
// The picker hands focus back to the number when it closes.
let returnsToNumber = false;
// Focus has left, and where it went is not known yet.
let leaving = false;

function onNumberInput(event: Event) {
	const input = event.target as HTMLInputElement;
	type(input.value);
	// The code of a pasted number moved to the selector, and Vue sees no change when the rest is as before.
	if (input.value !== number.value) input.value = number.value;
}

function onNumberChange() {
	if (!toCountry.value) commit();
}

function onNumberPress() {
	returnsToNumber = true;
	countryPickerOpen.value = false;
}

// `change` does not fire for a number the control rewrote, such as a pasted one, so leaving commits too.
async function onFocusout(event: FocusEvent) {
	const shell = event.currentTarget as HTMLElement;
	let next = event.relatedTarget as Node | null;
	if (!next) {
		// Safari does not focus a pressed button: the press is about to open the picker.
		if (toCountry.value === "press") return;
		// A Tooltip swaps its button on the first focus, which then takes the focus back.
		leaving = true;
		await new Promise((resolve) => setTimeout(resolve));
		leaving = false;
		next = document.activeElement;
	}
	if (!shell.contains(next) && !countryPickerOpen.value) commit();
}

function onCountryPick(code: string | null) {
	returnsToNumber = true;
	pick(getCountryFromCode(code));
}

function onSearchEscape() {
	returnsToNumber = true;
}

watch(countryPickerOpen, async (open) => {
	toCountry.value = null;
	if (open) {
		returnsToNumber = false;
		return;
	}
	if (!returnsToNumber) return commit();
	await nextTick();
	numberInputRef.value?.focus();
});

// A panel row can close while a left control still looks where focus went. A control removed in the
// middle of an edit commits nothing: its row in the grid may be gone.
onBeforeUnmount(() => leaving && commit());

defineExpose({ el: numberInputRef });
</script>

<style scoped>
/*
 * Same rule ComboboxResults applies to its default rows: the outer item
 * paints highlight / selected backgrounds (including the combined state),
 * so ItemListRow's own bg must stay transparent for it to show through.
 */
[data-slot="item"] [data-slot="item-list-row"] {
	background-color: transparent;
}

/*
 * Browsers force-paint autofilled inputs
 */
input:-webkit-autofill {
	-webkit-background-clip: text;
	background-clip: text;
}

input:autofill {
	-webkit-background-clip: text;
	background-clip: text;
}
</style>
