<template>
	<!-- the first run's last step: a connected provider, and the model to start with -->
	<div class="flex w-full max-w-[360px] flex-col gap-3 text-left">
		<div class="flex items-center gap-2.5">
			<ProviderIcon
				:provider-id="provider === 'ollama_chat' ? 'ollama' : provider"
				:size="18"
				bare
			/>
			<p class="text-base-medium text-ink-gray-8">
				{{ name ? __("Pick a {0} model", [name]) : __("Pick a model") }}
			</p>
		</div>
		<Combobox
			:options="options"
			:loading="!listed"
			:disabled="Boolean(adding)"
			:model-value="null"
			:placeholder="__('Search or type a model id')"
			@update:model-value="(id) => id && add(id)"
		>
			<template #item-label="{ item }">
				<div data-pick-model class="truncate" :title="item.label">{{ item.label }}</div>
			</template>
			<template #item-typed="{ query }">
				<div data-pick-model class="truncate">{{ __("Use “{0}”", [query.trim()]) }}</div>
			</template>
		</Combobox>
		<p v-if="adding" class="flex items-center gap-1.5 text-sm text-ink-gray-5">
			<span class="lucide-loader-circle size-3.5 animate-spin" aria-hidden="true" />
			{{ __("Checking {0}…", [adding]) }}
		</p>
		<ErrorMessage v-else class="break-words" :message="error" />
<<<<<<< HEAD
<<<<<<< HEAD:ui/src/components/FlowSettings/PickModel.vue
=======
		<!-- it stays while its name is checked, so a wrong one can be corrected -->
		<DeploymentName
			v-if="modelNeedingDeployment"
			:model="modelNeedingDeployment.slice(provider.length + 1)"
			:disabled="Boolean(adding)"
			@add="(deployment) => add(modelNeedingDeployment, deployment)"
		/>
>>>>>>> afdd7ea (fix(flow): fit the LiteLLM removal to develop's moved settings and embedding checks)
		<Button
			class="-ml-2 self-start"
			variant="ghost"
			:label="__('Use another provider')"
			:disabled="Boolean(adding)"
			@click="emit('switch')"
		/>
=======
		<!-- it stays while its name is checked, so a wrong one can be corrected -->
		<DeploymentName
			v-if="modelNeedingDeployment"
			:model="modelNeedingDeployment.slice(provider.length + 1)"
			:disabled="Boolean(adding)"
			@add="(deployment) => add(modelNeedingDeployment, deployment)"
		/>
		<Button class="-ml-2 self-start" variant="ghost" :label="__('Use another provider')" :disabled="Boolean(adding)" @click="emit('switch')" />
>>>>>>> 860d078 (feat(flow): connect Azure in Frappe's Flow):flow/frontend/src/chat/setup/PickModel.vue
	</div>
</template>

<script setup lang="ts">
import { computed, onMounted, ref } from "vue";
import { Button, Combobox, ErrorMessage } from "frappe-ui";
<<<<<<< HEAD:ui/src/components/FlowSettings/PickModel.vue
import { translate as __ } from "../../utils/translate";
import DeploymentName from "./DeploymentName.vue";
import { call } from "./host";
import ProviderIcon from "./ProviderIcon.vue";
<<<<<<< HEAD
import { addableModels, serviceFor } from "./services";
=======
import ProviderIcon from "@flow/ui-core/components/ProviderIcon.vue";
import { __ } from "@flow/ui-core/translate.js";

import { call } from "../../api/frappe.js";
import DeploymentName from "./DeploymentName.vue";
import { addableModels, lacksDeployment, serviceFor } from "./services.js";
>>>>>>> 860d078 (feat(flow): connect Azure in Frappe's Flow):flow/frontend/src/chat/setup/PickModel.vue
=======
import { addableModels, lacksDeployment, serviceFor } from "./services";
>>>>>>> afdd7ea (fix(flow): fit the LiteLLM removal to develop's moved settings and embedding checks)

// The model the first chat starts with, from the connected `provider`'s list or typed. It is
// asked one message as it's added; one that answers emits `added`, one that doesn't says why and
// another can be picked. `switch` asks to connect another provider.
const props = defineProps<{ provider: string }>();
const emit = defineEmits<{ added: [model: unknown]; switch: [] }>();

const name = computed(
	() => serviceFor(props.provider)?.name ?? (props.provider === "ollama_chat" ? "Ollama" : "")
);
const listed = ref<string[] | null>(null);
const adding = ref(""); // the model being added and checked
const error = ref("");
const modelNeedingDeployment = ref(""); // the model id Azure has under another name, if any
const options = computed(() => addableModels(props.provider, listed.value ?? [], new Set(), add));

onMounted(async () => {
	listed.value = await call<string[]>(
		"frappe.flow.doctype.flow_model.flow_model.get_provider_models",
		{
			provider: props.provider,
		}
	).catch(() => []);
});

<<<<<<< HEAD:ui/src/components/FlowSettings/PickModel.vue
interface Added {
	check: { ok: boolean; reason?: string; message?: string };
}

<<<<<<< HEAD
async function add(id: string) {
=======
async function add(id, deployment) {
>>>>>>> 860d078 (feat(flow): connect Azure in Frappe's Flow):flow/frontend/src/chat/setup/PickModel.vue
=======
async function add(id: string, deployment?: string) {
>>>>>>> afdd7ea (fix(flow): fit the LiteLLM removal to develop's moved settings and embedding checks)
	adding.value = id.slice(props.provider.length + 1);
	error.value = "";
	if (id !== modelNeedingDeployment.value) modelNeedingDeployment.value = "";
	try {
<<<<<<< HEAD:ui/src/components/FlowSettings/PickModel.vue
		const model = await call<Added>("frappe.flow.api.setup.add_model", {
			provider: props.provider,
			model_id: id,
			for_chat: 1,
			...(deployment && { deployment }),
		});
		if (model.check.ok) return emit("added", model);
		// a name that was asked stays to be corrected, whatever refused it
		modelNeedingDeployment.value =
			deployment || lacksDeployment(props.provider, model.check) ? id : "";
		error.value = model.check.message ?? "";
=======
		const model = await call("frappe.flow.api.setup.add_model", {
			provider: props.provider,
			model_id: id,
			for_chat: 1,
			...(deployment && { deployment }),
		});
		if (model.check.ok) return emit("added", model);
		// a name that was asked stays to be corrected, whatever refused it
		modelNeedingDeployment.value = deployment || lacksDeployment(props.provider, model.check) ? id : "";
		error.value = model.check.message;
>>>>>>> 860d078 (feat(flow): connect Azure in Frappe's Flow):flow/frontend/src/chat/setup/PickModel.vue
	} catch (failure) {
		error.value = (failure as Error).message;
	} finally {
		adding.value = "";
	}
}
</script>
