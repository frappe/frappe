<template>
	<!-- Azure serves a model under the name its deployment was given: one it has not under the
	     model's own name is asked again under the deployment's -->
	<form class="flex flex-col gap-2" @submit.prevent="name.trim() && emit('add', name.trim())">
		<p class="text-sm text-ink-gray-5">
			{{ __("If your deployment of {0} has another name, enter it.", [model]) }}
		</p>
		<div class="flex items-center gap-2">
			<FormControl
				v-model="name"
				class="min-w-0 flex-1"
				type="text"
				:aria-label="__('Deployment name')"
				:placeholder="__('Deployment name')"
				autocomplete="off"
				:disabled="disabled"
			/>
			<Button type="submit" :label="__('Add')" :disabled="disabled || !name.trim()" />
		</div>
	</form>
</template>

<script setup lang="ts">
import { ref } from "vue";
import { Button, FormControl } from "frappe-ui";
import { translate as __ } from "../../utils/translate";

// `model` is the model's own name; `add` carries the deployment's. `disabled` while that is checked.
withDefaults(defineProps<{ model: string; disabled?: boolean }>(), { disabled: false });
const emit = defineEmits<{ add: [deployment: string] }>();

const name = ref("");
</script>
