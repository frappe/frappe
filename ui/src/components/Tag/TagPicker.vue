<template>
	<TagColorPicker
		v-model:open="colorPickerOpen"
		:tag="pendingTag"
		:side="side"
		@select="pickColor"
	>
		<!-- plain div anchor: MultiSelect's root is display:contents, which
		     would give the PopoverAnchor a zero rect -->
		<div>
			<MultiSelect
				v-model="localTags"
				v-model:open="tagPickerOpen"
				v-model:query="queryText"
				:options="tagOptions"
				:loading="loadingTags"
				:disabled="disabled"
				:placeholder="__('Search or create tags')"
				:side="side"
			>
				<template #trigger>
					<!-- reka turns TagColorPicker's whole wrapper into a trigger, so a
					     click here would open the colour picker as well -->
					<div
						class="flex min-w-0 flex-1 flex-wrap items-center gap-1.5"
						data-testid="tag-picker"
						@click.stop
					>
						<Tag
							v-for="tag in headTags"
							:key="tag"
							:label="tag"
							:color="tagColor(tag)"
						/>
						<!-- last chip + trailing control form one flex item so neither
						     wraps onto a line of its own -->
						<div class="flex min-w-0 max-w-full items-center gap-1.5">
							<Transition name="tag-chip">
								<Tag
									v-if="lastTag"
									:key="lastTag"
									:label="lastTag"
									:color="tagColor(lastTag)"
								/>
							</Transition>
							<Tooltip v-if="!hiddenTags.length && !disabled" :text="__('Add')">
								<button
									v-if="!localTags.length"
									class="inline-flex items-center text-base text-ink-gray-6 transition-[color,transform] duration-150 hover:text-ink-gray-8 active:scale-[0.96]"
								>
									+ {{ __("Add") }}
								</button>
								<button
									v-else
									:aria-label="__('Add')"
									class="inline-flex size-6 items-center justify-center rounded-full text-ink-gray-5 transition-[color,background-color,transform] duration-150 hover:bg-surface-gray-2 hover:text-ink-gray-7 active:scale-[0.96]"
								>
									<span class="lucide-plus size-3.5" aria-hidden="true" />
								</button>
							</Tooltip>
						</div>
						<!-- own wrap item: grouped with the last chip it would inflate
						     the row's min-content width past the panel edge -->
						<!-- a button, not a bare Badge: collapsed, it is the only Tab stop -->
						<Tooltip v-if="hiddenTags.length" :text="hiddenTags.join(', ')">
							<button
								type="button"
								:disabled="disabled"
								:aria-label="__('Show all tags, {0} more', [hiddenTags.length])"
								class="shrink-0 rounded"
							>
								<Badge
									theme="gray"
									variant="outline"
									size="lg"
									class="text-ink-gray-7 transition-colors duration-150 hover:bg-surface-gray-2"
								>
									{{ __("+{0} more", [hiddenTags.length]) }}
								</Badge>
							</button>
						</Tooltip>
					</div>
				</template>
				<template v-if="$slots['search-suffix']" #search-suffix>
					<slot name="search-suffix" :query="queryText" />
				</template>
				<template #item-prefix="{ item }">
					<span class="size-2.5 shrink-0 rounded-full" :class="colorToken(item.color)" />
				</template>
				<template #empty>
					<span class="text-p-sm">{{ __("No tags yet, type to create one") }}</span>
				</template>
				<!-- marker scopes the style overrides below: the popover is
				     portaled, so scoped styles can't reach it -->
				<template #footer>
					<span class="tag-picker-marker hidden" aria-hidden="true" />
				</template>
			</MultiSelect>
		</div>
	</TagColorPicker>
</template>

<script setup lang="ts">
import { useEventListener, useMediaQuery, watchDebounced } from "@vueuse/core";
import { Badge, call, createResource, MultiSelect, Tooltip } from "frappe-ui";
import { computed, h, ref, watch } from "vue";
import { translate as __ } from "../../utils/translate";
import { colorToken } from "./colors";
import Tag from "./Tag.vue";
import TagColorPicker from "./TagColorPicker.vue";
import type { TagPickerEmits, TagPickerProps, TagRecord } from "./types";
import { useTagSession } from "./useTagSession";

const API = "frappe.desk.doctype.tag.tag";
// sentinel option value: picking it starts tag creation instead of a toggle
const CREATE_VALUE = "__create__";
// collapse only past VISIBLE_TAGS + 1 so "+1 more" never replaces the one chip it hides
const VISIBLE_TAGS = 3;
const SEARCH_LIMIT = 30;

const props = defineProps<TagPickerProps>();
const emit = defineEmits<TagPickerEmits>();
const tagPickerOpen = defineModel<boolean>("open", { default: false });

const tagList = createResource({ url: `${API}.get_tags_for_app`, method: "GET" });
const appTags = ref<TagRecord[]>([]);
const loadingTags = ref(false);
let searchedText: string | undefined;
let searchSeq = 0;

// a phone has no room beside the chips, so the popovers open below them
const wide = useMediaQuery("(min-width: 640px)");
const side = computed(() => (wide.value ? "left" : "bottom"));
const colorPickerOpen = ref(false);
const queryText = ref("");

const pendingTag = ref("");
const { localTags, appliedAtOpen, pendingColors, appliedColors, acceptsTagName } = useTagSession(
	props,
	tagPickerOpen,
	colorPickerOpen,
	(tags) => emit("change", tags)
);

const visibleTags = computed(() =>
	localTags.value.length > VISIBLE_TAGS + 1
		? localTags.value.slice(0, VISIBLE_TAGS)
		: localTags.value
);
const hiddenTags = computed(() => localTags.value.slice(visibleTags.value.length));
const headTags = computed(() => visibleTags.value.slice(0, -1));
const lastTag = computed(() => visibleTags.value.at(-1));

const existingTagOptions = computed(() => {
	const applied = new Set(appliedAtOpen.value);
	const tags = [...appTags.value];
	// applied tags of other apps are listed too, so they can be removed
	const known = new Set(tags.map((tag) => tag.name));
	for (const name of new Set([...appliedAtOpen.value, ...localTags.value])) {
		if (!known.has(name)) tags.push({ name, color: appliedColors.value[name] });
	}
	return tags
		.sort(
			(a, b) =>
				Number(applied.has(b.name)) - Number(applied.has(a.name)) ||
				a.name.localeCompare(b.name)
		)
		.map((tag) => ({ label: tag.name, value: tag.name, color: tag.color }));
});

const showCreateOption = computed(() => {
	const text = queryText.value.trim().toLowerCase();
	if (!text) return false;
	return ![...existingTagOptions.value.map((o) => o.value), ...localTags.value].some(
		(name) => name.toLowerCase() === text
	);
});

const queryMatchesExistingTag = computed(() => {
	const text = queryText.value.trim().toLowerCase();
	return existingTagOptions.value.some((o) => o.value.toLowerCase().includes(text));
});

// the create row's label ends with the *raw* query: the list matcher tests it
// untrimmed, so a trailing space would otherwise filter the row out
const tagOptions = computed(() => {
	const options: Record<string, unknown>[] = [...existingTagOptions.value];
	if (showCreateOption.value) {
		const text = queryText.value.trim();
		options.push({
			label: `${__("Create")} ${queryText.value}`,
			value: CREATE_VALUE,
			slots: {
				item: () =>
					h(
						"span",
						{
							class: "flex min-h-7 w-full min-w-0 items-center gap-2 px-2 py-1.5 text-base text-ink-gray-7",
						},
						[
							h("span", {
								class: "lucide-plus size-3.5 shrink-0 text-ink-gray-5",
								"aria-hidden": "true",
							}),
							h("span", { class: "min-w-0 truncate" }, __('Create "{0}"', [text])),
						]
					),
			},
		});
	}
	return options;
});

function tagColor(tag: string) {
	return appTags.value.find((t) => t.name === tag)?.color ?? appliedColors.value[tag];
}

async function startCreate() {
	const tag = queryText.value.trim();
	if (colorPickerOpen.value || !tag || localTags.value.includes(tag)) return;
	if (!acceptsTagName(tag)) return;
	// a Tag of another app is not in tagList and keeps its stored colour
	const [existing] = await call<TagRecord[]>("frappe.client.get_list", {
		doctype: "Tag",
		filters: { name: tag },
		fields: ["name", "color"],
		limit_page_length: 1,
	});
	if (!tagPickerOpen.value || colorPickerOpen.value) return;
	if (existing) {
		addExistingTag(existing);
		return;
	}
	pendingTag.value = tag;
	tagPickerOpen.value = false;
	colorPickerOpen.value = true;
}

// closing the popover ends the session, so the tag must be added synchronously
// here: the watcher that syncs only runs on the next flush
function pickColor(color: string) {
	const tag = pendingTag.value;
	colorPickerOpen.value = false;
	if (!tag || localTags.value.includes(tag)) return;
	pendingColors.value[tag] = color;
	// colours the dot until the save reloads the stored colour
	appliedColors.value[tag] = color;
	localTags.value = [...localTags.value, tag];
}

function addExistingTag({ name, color }: TagRecord) {
	queryText.value = "";
	if (localTags.value.includes(name)) return;
	if (color) appliedColors.value[name] = color;
	localTags.value = [...localTags.value, name];
}

// capture: pre-empts reka's Enter handler and host shortcuts, and stops
// TagColorPicker, opened by this keypress, from picking a colour on it too
useEventListener(
	document,
	"keydown",
	(event: KeyboardEvent) => {
		if (!tagPickerOpen.value || event.key !== "Enter") return;
		// the list still shows the previous search, so Enter could create a tag that exists
		if (loadingTags.value || queryText.value.trim() !== searchedText) {
			event.preventDefault();
			event.stopImmediatePropagation();
			if (!loadingTags.value) loadTags(queryText.value.trim());
			return;
		}
		if (queryMatchesExistingTag.value || !showCreateOption.value) return;
		event.preventDefault();
		event.stopImmediatePropagation();
		startCreate();
	},
	{ capture: true }
);

watch(localTags, (next) => {
	// a ticked tag keeps its colour once a new search drops it from appTags
	for (const name of next) {
		const color = appTags.value.find((tag) => tag.name === name)?.color;
		if (color && !appliedColors.value[name]) appliedColors.value[name] = color;
	}
	// selecting the create row is a model change; divert it to the colour step
	if (next.includes(CREATE_VALUE)) {
		localTags.value = next.filter((tag) => tag !== CREATE_VALUE);
		startCreate();
	}
});

// searches can answer out of order; only the newest lands
async function loadTags(txt: string) {
	const seq = ++searchSeq;
	searchedText = txt;
	loadingTags.value = true;
	try {
		const rows = await tagList.submit({ app: props.app, txt, limit: SEARCH_LIMIT });
		if (seq === searchSeq) appTags.value = rows || [];
	} catch {
		if (seq === searchSeq) searchedText = undefined;
	} finally {
		if (seq === searchSeq) loadingTags.value = false;
	}
}

watch(tagPickerOpen, (open) => {
	queryText.value = "";
	if (open) loadTags("");
});

watchDebounced(
	queryText,
	(text) => {
		if (tagPickerOpen.value && text.trim() !== searchedText) loadTags(text.trim());
	},
	{ debounce: 200 }
);

watch(colorPickerOpen, (open) => {
	if (!open) pendingTag.value = "";
});
</script>

<style>
/* Checked rows stay plain; the checkbox alone carries the state. */
[data-slot="content"][data-selection]:has(.tag-picker-marker)
	[role="option"][data-state="checked"] {
	background: transparent;
}
[data-slot="content"][data-selection]:has(.tag-picker-marker) [role="option"][data-highlighted] {
	background: var(--surface-alpha-gray-2);
}
/* fixed width so the popover doesn't track the chips row */
[data-slot="content"][data-selection]:has(.tag-picker-marker) {
	width: 13rem;
}
[data-slot="content"][data-selection]:has(.tag-picker-marker) [data-slot="item-label"] {
	overflow: hidden;
	text-overflow: ellipsis;
	white-space: nowrap;
}
/* outline-gray-1 vanishes on the dark elevation-2 surface */
[data-slot="content"][data-selection]:has(.tag-picker-marker) [data-slot="search"] {
	border-color: var(--outline-gray-2);
}
</style>

<style scoped>
/* enter only: a chip moving between the head list and the tail group must not
   play a leave animation, or it would briefly render twice */
.tag-chip-enter-active {
	transition: opacity 180ms cubic-bezier(0.23, 1, 0.32, 1),
		transform 180ms cubic-bezier(0.23, 1, 0.32, 1);
}
.tag-chip-enter-from {
	opacity: 0;
	transform: scale(0.96);
}
.tag-chip-leave-active {
	display: none;
}

@media (prefers-reduced-motion: reduce) {
	.tag-chip-enter-active {
		transition-duration: 0ms;
	}
}
</style>
