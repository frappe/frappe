<template>
	<!-- a model's form, for what the list leaves out (its title, extra params, who may use it) -->
	<DocForm
		v-if="view === 'model'"
		:spec="specs.models"
		:name="editing"
		:title="__('Edit model')"
		:back="__('Back to models')"
		:menu-items="editingMenu"
		@saved="(doc) => ((editing = doc.name), load())"
		@deleted="leave"
		@close="leave"
	/>
	<!-- a provider's form: a server or gateway's address, or removing one -->
	<DocForm
		v-else-if="view === 'provider'"
		:spec="specs.providers"
		:name="editing"
		:title="__('Edit provider')"
		:back="__('Back to models')"
		@saved="(doc) => (editing = doc.name)"
		@deleted="leave"
		@close="leave"
	/>
	<SettingsPage
		v-else-if="view === 'connect'"
		:title="connectTitle"
		:description="connecting ? '' : __('Pick one, then add the models chats can use.')"
		:back="__('Back')"
		@back="setup?.back()"
	>
		<!-- headed like a record's page: its title is the way back -->
		<template #title="{ headerBack }">
			<BackHeader
				v-if="!headerBack"
				:title="connectTitle"
				class="-my-1.5 min-w-0"
				@back="setup?.back()"
			/>
			<h2 v-else class="truncate text-lg font-semibold text-ink-gray-8">
				{{ connectTitle }}
			</h2>
		</template>
		<ConnectSetup
			ref="setup"
			:service="editing"
			:connected="services.map((service) => service.name)"
			:show-back="false"
			list
			@picked="(service) => (connecting = service)"
			@connected="connected"
			@cancel="leave"
		/>
	</SettingsPage>

	<SettingsPage
		v-else
		:title="title || __('Models')"
		:description="__('Providers and their models.')"
	>
		<template v-if="canConnect && (services.length || other.length)" #actions>
			<Button
				variant="solid"
				icon-left="lucide-plus"
				:label="__('Connect provider')"
				@click="connect(null)"
			/>
		</template>
		<template v-if="!loaded || (!services.length && !other.length)" #center>
			<LoadingText v-if="!loaded" class="flow-late-reveal" :text="__('Loading…')" />
			<!-- nothing connected: DocPanel's badge empty state, with the one way in below it -->
			<div
				v-else-if="!services.length && !other.length"
				data-empty-state
				class="flex flex-col items-center gap-4 text-center"
			>
				<div
					class="flex size-14.5 items-center justify-center rounded-full bg-surface-gray-1 dark:bg-surface-gray-2"
				>
					<span class="lucide-server size-6 text-ink-gray-6" aria-hidden="true" />
				</div>
				<div class="flex flex-col items-center gap-1">
					<p class="text-base-medium text-ink-gray-6">{{ __("No providers yet") }}</p>
					<p class="max-w-60 text-p-sm text-ink-gray-5">
						{{
							canConnect
								? __("Connect a provider, then add the models chats can use.")
								: __("An admin needs to connect a provider first.")
						}}
					</p>
				</div>
				<!-- as in Helpdesk, an empty state's button is the default, not solid -->
				<Button
					v-if="canConnect"
					class="pointer-events-auto"
					:label="__('Connect provider')"
					icon-left="lucide-plus"
					@click="connect(null)"
				/>
			</div>
		</template>
		<div v-if="loaded && (services.length || other.length)" class="flex flex-col gap-8">
			<section v-for="service in services" :key="service.name" class="flex flex-col">
				<!-- the provider: its mark, name and count, adding a model and its menu on the right;
				     ruled like a list's column header -->
				<div class="flex min-h-9 items-center gap-2 border-b border-outline-gray-2 pb-1.5">
					<ProviderIcon
						:provider-id="iconOf(service.name)"
						:size="18"
						bare
						class="flex-none"
					/>
					<span class="min-w-0 truncate text-base-semibold text-ink-gray-8">{{
						service.label
					}}</span>
					<span class="flex-none text-sm text-ink-gray-5">{{
						countOf(service.models)
					}}</span>
					<Badge v-if="!service.enabled" :label="__('Off')" theme="gray" />
					<span class="flex-1" />
					<!-- one more model, picked off the provider's own list -->
					<Combobox
						v-if="canCreateModel && service.enabled"
						trigger="button"
						:options="addable(service)"
						:loading="listing === service.name"
						:disabled="Boolean(adding[service.name])"
						:model-value="null"
						:placeholder="__('Search or type a model id')"
						:empty-text="__('No other models from {0}', [service.label])"
						align="end"
						data-add-model
						@update:open="(open) => open && opened(service.name)"
						@update:model-value="(id) => id && add(service, id as string)"
					>
						<template #item-label="{ item }">
							<div class="truncate" :title="item.label">{{ item.label }}</div>
						</template>
						<template #trigger>
							<Button
								variant="ghost"
								icon-left="lucide-plus"
								:label="__('Add model')"
								:aria-label="__('Add a model from {0}', [service.label])"
							/>
						</template>
						<template #item-typed="{ query }">{{
							__("Use “{0}”", [query.trim()])
						}}</template>
					</Combobox>
					<Dropdown
						v-if="providerMenu(service).length"
						:options="providerMenu(service)"
						align="end"
					>
						<Button
							variant="ghost"
							icon="lucide-ellipsis"
							:aria-label="__('{0} settings', [service.label])"
						/>
					</Dropdown>
				</div>
				<!-- the model picked is asked first, and listed only once it answers; one that didn't
				     isn't added, and why shows until Add model opens again -->
				<p
					v-if="adding[service.name]"
					class="flex items-center gap-1.5 pt-2 text-sm text-ink-gray-5"
				>
					<span class="lucide-loader-circle size-3.5 animate-spin" aria-hidden="true" />
					{{ __("Checking {0}…", [adding[service.name]]) }}
				</p>
				<ErrorMessage
					v-else-if="modelErrors[service.name]"
					class="break-words pt-2"
					:message="modelErrors[service.name]"
				/>
				<!-- it stays while its name is checked, so a wrong one can be corrected -->
				<DeploymentName
					v-if="modelNeedingDeployment[service.name]"
					class="max-w-[400px] pt-2"
					:model="modelNeedingDeployment[service.name].slice(service.name.length + 1)"
					:disabled="Boolean(adding[service.name])"
					@add="
						(deployment) =>
							add(service, modelNeedingDeployment[service.name], deployment)
					"
				/>
				<p v-if="!service.models.length" class="py-3 text-sm text-ink-gray-5">
					{{ __("No models yet.") }}
				</p>
				<!-- text and dividers keep the page's edges; only the hover reaches past them -->
				<ul v-else class="-mx-2">
					<ModelRow
						v-for="model in service.models"
						:key="model.name"
						:model="model"
						:paused="!service.enabled"
						:can-write="canWriteModel"
						:menu="rowMenu(model, !service.enabled)"
						@toggle="(on) => toggle(model, on, service.name)"
						@open="openModel(model.name)"
					/>
				</ul>
			</section>
			<!-- models that carry a key of their own, set up without a provider -->
			<section v-if="other.length" class="flex flex-col">
				<div class="flex min-h-9 items-center gap-2 border-b border-outline-gray-2 pb-1.5">
					<span class="text-base-semibold text-ink-gray-8">{{
						__("With their own key")
					}}</span>
					<span class="text-sm text-ink-gray-5">{{ countOf(other) }}</span>
				</div>
				<ul class="-mx-2">
					<ModelRow
						v-for="model in other"
						:key="model.name"
						:model="model"
						:can-write="canWriteModel"
						:menu="rowMenu(model)"
						@toggle="(on) => toggle(model, on)"
						@open="openModel(model.name)"
					/>
				</ul>
				<ErrorMessage class="break-words pt-2" :message="modelErrors['']" />
			</section>
		</div>
		<ErrorMessage :message="error" class="mt-3" />
	</SettingsPage>
</template>

<script setup lang="ts">
import { computed, defineAsyncComponent, onMounted, reactive, ref } from "vue";
import {
	Badge,
	Button,
	Combobox,
	Dropdown,
	ErrorMessage,
	LoadingText,
	dialog,
	toast,
} from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import BackHeader from "../Settings/BackHeader.vue";
import DeploymentName from "./DeploymentName.vue";
import DocForm from "./DocForm.vue";
import { call, useFlowSettingsHost } from "./host";
import ModelRow from "./ModelRow.vue";
import { confirmTurnOff } from "./records";
import ProviderIcon from "./ProviderIcon.vue";
import {
	addableModels,
	lacksDeployment,
	serviceFor,
	type Model,
	type ProviderGroup,
	type Service,
} from "./services";
import SettingsPage from "./SettingsPage.vue";
import { defaultOffMessage, getSpecs } from "./specs";

// the provider setup is only needed once Connect is pressed
const ConnectSetup = defineAsyncComponent(() => import("./ConnectSetup.vue"));

// Models, by the provider they come from, on one tab. Connecting a provider adds no model: Add
// model picks each from the provider's own list, and a switch takes one out of use. A model is asked
// one message before it's added, so one that doesn't work is never listed.
defineProps<{ title?: string }>();
// recomputed when the host's messages change, so a late or new language shows
const specs = computed(getSpecs);
const page = useFlowSettingsHost();

const view = ref<"list" | "connect" | "model" | "provider">("list");
const editing = ref<string | null>(null); // the model or provider a page is about
const services = ref<ProviderGroup[]>([]);
const other = ref<Model[]>([]);
const loaded = ref(false);
const error = ref("");
const listing = ref<string | null>(null);
const known = ref<Record<string, string[]>>({}); // provider → its model ids, asked once
const adding = reactive<Record<string, string>>({}); // provider → the model being checked before it's added
const modelErrors = reactive<Record<string, string>>({}); // provider → why the model last picked wasn't added, or can't be used by Knowledge ("" for models with a key of their own)
const modelNeedingDeployment = reactive<Record<string, string>>({}); // provider → the model id Azure has under another name, if any
const setup = ref<{ back: () => void } | null>(null);
const connecting = ref<Pick<Service, "id" | "name"> | null>(null); // the provider the key is for, named in the page's heading
const connectTitle = computed(() => {
	if (!connecting.value) return __("Connect a provider");
	return editing.value
		? __("New key for {0}", [connecting.value.name])
		: __("Connect {0}", [connecting.value.name]);
});

const canConnect = computed(
	() => page.can("Flow Provider", "create") && page.can("Flow Model", "create")
);
const canWriteProvider = computed(() => page.can("Flow Provider", "write"));
const canDeleteProvider = computed(
	() => page.can("Flow Provider", "delete") && page.can("Flow Model", "delete")
);
const canWriteModel = computed(() => page.can("Flow Model", "write"));
const canCreateModel = computed(() => page.can("Flow Model", "create"));

// Ollama is saved under LiteLLM's name for its chat endpoint
const iconOf = (provider: string) => (provider === "ollama_chat" ? "ollama" : provider);
const countOf = (models: Model[]) =>
	models.length === 1 ? __("1 model") : models.length ? __("{0} models", [models.length]) : "";

async function load() {
	try {
		const result = await call<{ services: ProviderGroup[]; other: Model[] }>(
			"frappe.flow.api.setup.services"
		);
		services.value = result.services;
		other.value = result.other;
		error.value = "";
	} catch (failure) {
		error.value = (failure as Error).message;
	}
	loaded.value = true;
}
onMounted(load);

function leave() {
	view.value = "list";
	editing.value = null;
	connecting.value = null;
	load();
}

function connect(provider: string | null) {
	editing.value = provider;
	view.value = "connect";
}

function openModel(name: string) {
	editing.value = name;
	view.value = "model";
}

function openProvider(name: string) {
	editing.value = name;
	view.value = "provider";
}

// connected, the provider shows with no models, its Add model ready
function connected({ service }: { service: Pick<Service, "name"> }) {
	page.changed("Flow Provider");
	toast.success(__("{0} is connected", [service.name]));
	leave();
}

const saving = new Set<string>();
// the switch moves once the save may go; a failed save puts it back; a click while the
// row still saves is ignored, so two saves never race
async function toggle(model: Model, on: boolean, provider = "") {
	if (saving.has(model.name)) return;
	const offMessage =
		model.name === page.state.boot.default_model
			? defaultOffMessage()
			: specs.value.models.offMessage;
	if (!on && !(await confirmTurnOff(model.title, offMessage))) return;
	const was = model.enabled;
	model.enabled = on ? 1 : 0;
	saving.add(model.name);
	modelErrors[provider] = "";
	try {
		await call(
			"frappe.client.set_value",
			{
				doctype: "Flow Model",
				name: model.name,
				fieldname: "enabled",
				value: on ? 1 : 0,
			},
			(text) => (modelErrors[provider] = text)
		);
		page.changed("Flow Model");
	} catch (failure) {
		model.enabled = was;
		return toast.error((failure as Error).message);
	} finally {
		saving.delete(model.name);
	}
}

const editingMenu = computed(() => {
	for (const service of services.value) {
		const model = service.models.find((m) => m.name === editing.value);
		if (model) return modelMenu(model, !service.enabled);
	}
	const model = other.value.find((m) => m.name === editing.value);
	return model ? modelMenu(model) : [];
});
function modelMenu(model: Model, paused = false) {
	const settable =
		page.can("Flow Settings", "write") &&
		!model.embedding &&
		model.enabled &&
		!paused &&
		model.name !== page.state.boot.default_model;
	return settable
		? [{ label: __("Set as default"), icon: "lucide-check", onClick: () => setDefault(model) }]
		: [];
}
function rowMenu(model: Model, paused = false) {
	return [
		...modelMenu(model, paused),
		{ label: __("Edit"), icon: "lucide-pencil", onClick: () => openModel(model.name) },
	];
}
async function setDefault(model: Model) {
	try {
		await call("frappe.client.set_value", {
			doctype: "Flow Settings",
			name: "Flow Settings",
			fieldname: "default_model",
			value: model.name,
		});
	} catch (failure) {
		return toast.error((failure as Error).message);
	}
	page.changed("Flow Settings");
	toast.success(__("{0} is the default model", [model.title]));
}

// Add model opening: the last one's failure goes, and the provider's list is asked for
function opened(provider: string) {
	modelErrors[provider] = "";
	modelNeedingDeployment[provider] = "";
	list(provider);
}

// the provider's list, asked once; the models it has already are left out
async function list(provider: string) {
	if (known.value[provider]) return;
	listing.value = provider;
	known.value[provider] = await call<string[]>(
		"frappe.flow.doctype.flow_model.flow_model.get_provider_models",
		{
			provider,
		}
	).catch(() => []);
	listing.value = null;
}
function addable(service: ProviderGroup) {
	const saved = new Set(service.models.map((model) => model.model_id));
	return addableModels(service.name, known.value[service.name] ?? [], saved, (id) =>
		add(service, id)
	);
}
// the server asks it one message and saves it only if it answers; its row comes then
async function add(service: ProviderGroup, id: string, deployment?: string) {
	adding[service.name] = id.slice(service.name.length + 1);
	modelErrors[service.name] = "";
	try {
		const model = await call<
			Model & { check: { ok: boolean; reason?: string; message?: string } }
		>(
			"frappe.flow.api.setup.add_model",
			{
				provider: service.name,
				model_id: id,
				...(deployment && { deployment }),
			},
			(text) => (modelErrors[service.name] = text)
		);
		// a name that was asked stays to be corrected, whatever refused it
		const needsName =
			!model.check.ok && (deployment || lacksDeployment(service.name, model.check));
		modelNeedingDeployment[service.name] = needsName ? id : "";
		if (!model.check.ok) return (modelErrors[service.name] = model.check.message ?? "");
		service.models.push(model);
		page.changed("Flow Model");
	} catch (failure) {
		modelErrors[service.name] = (failure as Error).message;
	} finally {
		adding[service.name] = "";
	}
}

// a provider's own settings: its key or address, and turning it off
function providerMenu(service: ProviderGroup) {
	return [
		// one with an address of its own is edited, so its key isn't checked against the public service
		canConnect.value && serviceFor(service.name) && !service.base_url
			? {
					label: __("Change key"),
					icon: "lucide-key-round",
					onClick: () => connect(service.name),
			  }
			: canWriteProvider.value && {
					label: __("Edit"),
					icon: "lucide-pencil",
					onClick: () => openProvider(service.name),
			  },
		canWriteProvider.value && {
			label: service.enabled ? __("Turn off") : __("Turn on"),
			icon: service.enabled ? "lucide-power-off" : "lucide-power",
			onClick: () => setEnabled(service, !service.enabled),
		},
		// a provider goes with its models
		canDeleteProvider.value && {
			label: __("Delete"),
			icon: "lucide-trash-2",
			theme: "red" as const,
			onClick: () => removeProvider(service),
		},
	].filter((item) => item !== false);
}
function removeProvider(service: ProviderGroup) {
	const count = service.models.length;
	const label = service.label;
	let message = __("“{0}” will be permanently removed.", [label]);
	if (count === 1) message = __("“{0}” and its 1 model will be permanently removed.", [label]);
	else if (count)
		message = __("“{0}” and its {1} models will be permanently removed.", [label, count]);
	dialog.danger({
		title: __("Delete this provider?"),
		size: "lg",
		message,
		onConfirm: async ({ close }: { close: () => void }) => {
			try {
				await call("frappe.flow.api.setup.remove_provider", { provider: service.name });
				page.changed("Flow Provider");
				if (count) page.changed("Flow Model");
			} catch (failure) {
				toast.error((failure as Error).message);
			}
			close();
			load();
		},
	});
}
async function setEnabled(service: ProviderGroup, on: boolean) {
	const hasDefault = service.models.some(
		(model) => model.name === page.state.boot.default_model && model.enabled
	);
	const offMessage = hasDefault
		? __(
				"Its models stop answering until you turn it on again. One of them is the default model, so agents without their own model stop answering too."
		  )
		: specs.value.providers.offMessage;
	if (!on && !(await confirmTurnOff(service.label, offMessage))) return;
	try {
		await call("frappe.client.set_value", {
			doctype: "Flow Provider",
			name: service.name,
			fieldname: "enabled",
			value: on ? 1 : 0,
		});
		page.changed("Flow Provider");
		await load();
	} catch (failure) {
		toast.error((failure as Error).message);
	}
}
</script>
