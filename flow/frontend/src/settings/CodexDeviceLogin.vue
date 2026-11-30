<template>
	<div class="flex flex-col items-start gap-3">
		<p class="text-base text-ink-gray-5">
			{{ __("This ChatGPT account supplies inference for this site. Usage counts against its limits.") }}
		</p>
		<template v-if="attempt">
			<a :href="attempt.url" target="_blank" rel="noopener noreferrer" class="text-base underline">
				{{ __("Open the OpenAI verification page") }}
			</a>
			<p class="text-base text-ink-gray-5">{{ __("Sign in and enter this code. It expires in 15 minutes.") }}</p>
			<code class="text-lg font-semibold">{{ attempt.code }}</code>
			<p role="status" class="text-base text-ink-gray-5">{{ __("Waiting for authorization…") }}</p>
		</template>
		<Button
			v-else
			variant="solid"
			:loading="starting"
			:label="__('Get device code')"
			@click="start"
		/>
		<ErrorMessage v-if="error" :message="error" />
	</div>
</template>

<script setup>
import { __ } from "@flow/ui-core/translate.js";
import { Button, ErrorMessage } from "frappe-ui";
import { onUnmounted, ref } from "vue";

import { call } from "../api/frappe.js";

const emit = defineEmits(["connected"]);
const attempt = ref(null);
const starting = ref(false);
const error = ref("");
let timer;
let active = true;

async function start() {
	starting.value = true;
	error.value = "";
	try {
		attempt.value = await call("frappe.flow.api.codex.start");
		if (active) schedulePoll();
	} catch (failure) {
		error.value = failure.message;
	} finally {
		starting.value = false;
	}
}

function schedulePoll() {
	timer = setTimeout(poll, attempt.value.interval * 1000);
}

async function poll() {
	try {
		const result = await call("frappe.flow.api.codex.poll", { attempt_id: attempt.value.id });
		if (!active) return;

		if (result.status === "pending") {
			schedulePoll();
		} else if (result.status === "connected") {
			emit("connected");
		} else {
			attempt.value = null;
			error.value = __("The device code expired. Get a new code.");
		}
	} catch (failure) {
		attempt.value = null;
		error.value = failure.message;
	}
}

onUnmounted(() => {
	active = false;
	clearTimeout(timer);
});
</script>
