<!-- The countries of a Phone below 640px: a search row and the list in a bottom sheet. The list keeps
     its height while the search narrows it. -->
<template>
	<BottomSheet v-model:open="open" :title="__('Country')">
		<div class="flex flex-col pb-6">
			<div
				data-slot="search"
				class="flex items-center gap-2 border-b border-outline-gray-1 px-4"
			>
				<span class="lucide-search size-4 shrink-0 text-ink-gray-5" aria-hidden="true" />
				<input
					v-model="query"
					type="text"
					autocomplete="off"
					:placeholder="__('Search country')"
					:aria-label="__('Search country')"
					class="min-w-0 flex-1 border-0 bg-transparent px-0 py-2 text-base text-ink-gray-8 outline-none placeholder:text-ink-gray-4 focus:ring-0"
				/>
			</div>
			<div class="h-[60vh] overflow-y-auto overscroll-contain px-2 pt-2">
				<button
					v-for="country in shown"
					:key="country.code"
					type="button"
					data-slot="item"
					class="block w-full rounded-4 text-start outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3"
					:aria-pressed="country.code === value"
					@click="pick(country.code)"
				>
					<ItemListRow size="lg" :selected="country.code === value">
						<template #prefix>
							<CountryFlag :country="country" loading="lazy" />
						</template>
						<span class="block truncate text-ink-gray-8">{{ country.name }}</span>
						<template #suffix>
							<span class="text-ink-gray-5">{{ country.isd }}</span>
						</template>
					</ItemListRow>
				</button>
				<p v-if="!shown.length" class="px-3 py-6 text-center text-base text-ink-gray-5">
					{{ __("No country found") }}
				</p>
			</div>
		</div>
	</BottomSheet>
</template>

<script setup lang="ts">
import { BottomSheet, ItemListRow } from "frappe-ui";
import { computed, ref, watch } from "vue";
import { translate as __ } from "../../utils/translate";
import CountryFlag from "./CountryFlag.vue";
import { countries } from "./utils";

defineProps<{ value?: string }>();
const emit = defineEmits<{ pick: [code: string] }>();
const open = defineModel<boolean>("open", { default: false });

const query = ref("");
const shown = computed(() => {
	const search = query.value.trim().toLowerCase();
	return countries.filter((c) => `${c.name} ${c.isd}`.toLowerCase().includes(search));
});

watch(open, (isOpen) => {
	if (isOpen) query.value = "";
});

function pick(code: string) {
	open.value = false;
	emit("pick", code);
}
</script>
