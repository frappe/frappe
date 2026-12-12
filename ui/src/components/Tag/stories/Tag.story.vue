<!--
  Tag chips in every colour, the empty / few / many states of the chip row, and a
  live TagPicker against a real document. Switch "Dark" to check the dark tokens.
-->
<template>
	<div :data-theme="dark ? 'dark' : 'light'" class="flex flex-col gap-6 bg-surface-base p-6">
		<div class="flex items-center gap-2">
			<span class="text-p-sm text-ink-gray-6">Dark</span>
			<Switch v-model="dark" />
		</div>

		<section class="flex flex-col gap-2">
			<h3 class="text-sm text-ink-gray-6">Colours</h3>
			<div class="flex flex-wrap gap-1.5">
				<Tag v-for="color in TAG_COLOR_NAMES" :key="color" :label="color" :color="color" />
				<Tag label="No colour" />
				<Tag label="A tag with a very long name that truncates" color="Teal" />
			</div>
		</section>

		<section class="flex flex-col gap-2">
			<h3 class="text-sm text-ink-gray-6">Live picker</h3>
			<div class="flex flex-wrap items-end gap-2">
				<TextInput v-model="doctype" label="Doctype" />
				<TextInput v-model="docname" label="Document" />
				<TextInput v-model="app" label="App" />
				<Button label="Open" @click="open = true" />
			</div>
			<div v-if="doctype && docname && app" class="w-72">
				<TagPicker
					:key="`${doctype}/${docname}/${app}`"
					v-model:open="open"
					:doctype="doctype"
					:docname="docname"
					:app="app"
					@change="lastChange = $event"
				/>
			</div>
			<div class="text-xs text-ink-gray-6">change = {{ lastChange }}</div>
		</section>
	</div>
</template>

<script setup lang="ts">
import { Button, Switch, TextInput } from "frappe-ui";
import { ref } from "vue";
import { TAG_COLOR_NAMES, Tag, TagPicker } from "../index";

const dark = ref(false);
const doctype = ref("ToDo");
const docname = ref("");
const app = ref("frappe");
const open = ref(false);
const lastChange = ref<string[] | null>(null);
</script>
