<template>
	<!-- shown once it knows what to offer, so no row arrives late and pushes the others down -->
	<div
		class="flex w-full flex-col text-left transition-opacity duration-200 ease-out"
		:class="[ready ? 'opacity-100' : 'opacity-0', !list && 'max-w-[360px]']"
	>
		<!-- the first run: the popular ones as rows of one list, its last row opening the rest and a
		     server of one's own in the same list -->
		<div v-if="!picked && !list" class="flex flex-col gap-3">
			<p class="text-base-medium text-ink-gray-8">{{ __("Choose a provider") }}</p>
			<ul class="-mx-2 flex flex-col gap-1">
				<li v-for="choice in shown" :key="choice.id">
					<!-- A native button around each row: an app that registers frappe-ui's Button globally
					     would turn ItemListRow's `as="button"` into that component. It stays live while
					     busy: the click checks busy -->
					<button
						type="button"
						:class="ROW_BUTTON"
						:aria-disabled="Boolean(busy) || undefined"
						@click="busy || choice.run()"
					>
						<ItemListRow
							size="md"
							:class="!busy && 'hover:bg-surface-gray-2'"
							:disabled="Boolean(busy)"
						>
							<template #prefix>
								<span
									v-if="choice.icon"
									:class="[choice.icon, 'size-[18px] text-ink-gray-6']"
									aria-hidden="true"
								/>
								<ProviderIcon v-else :provider-id="choice.id" :size="18" bare />
							</template>
							<span class="block truncate text-ink-gray-8">
								{{ choice.title }}
								<span class="text-ink-gray-5">{{
									busy === choice.id ? __("Connecting…") : choice.by
								}}</span>
							</span>
							<template #suffix>
								<span
									v-if="busy === choice.id"
									class="lucide-loader-circle size-4 animate-spin text-ink-gray-5"
									aria-hidden="true"
								/>
								<span
									v-else-if="choice.done"
									class="lucide-check size-4 text-ink-green-6"
									:aria-label="__('Connected')"
								/>
								<span
									v-else-if="choice.id !== 'more'"
									class="lucide-chevron-right size-4 text-ink-gray-4"
									aria-hidden="true"
								/>
							</template>
						</ItemListRow>
					</button>
				</li>
			</ul>
			<ErrorMessage :message="hint" />
		</div>

		<!-- settings: every provider a tile, as many to a row as fit, the ones connected already
		     ticked; a provider of one's own is the last tile -->
		<div v-else-if="!picked" class="flex flex-col gap-4">
			<div class="grid grid-cols-[repeat(auto-fill,minmax(13rem,1fr))] gap-2">
				<!-- a tile: the mark, the name, a tick once connected -->
				<button
					v-for="choice in all"
					:key="choice.id"
					type="button"
					:class="TILE"
					:disabled="Boolean(busy) || choice.done"
					@click="choice.run()"
				>
					<span
						v-if="busy === choice.id"
						class="lucide-loader-circle size-5 flex-none animate-spin text-ink-gray-5"
						aria-hidden="true"
					/>
					<ProviderIcon v-else :provider-id="choice.id" :size="20" bare />
					<span class="min-w-0 flex-1 truncate text-base text-ink-gray-8">
						{{ choice.title }}
						<span class="text-ink-gray-5">{{
							busy === choice.id ? __("Connecting…") : choice.by
						}}</span>
					</span>
					<span
						v-if="choice.done"
						class="lucide-check size-4 flex-none text-ink-green-6"
						:aria-label="__('Connected')"
					/>
				</button>
				<button
					type="button"
					:class="TILE"
					:disabled="Boolean(busy)"
					@click="pick(SERVER)"
				>
					<span
						class="lucide-server size-5 flex-none text-ink-gray-7"
						aria-hidden="true"
					/>
					<span class="min-w-0 flex-1 truncate text-base text-ink-gray-8">{{
						__("Custom provider")
					}}</span>
				</button>
			</div>
			<ErrorMessage :message="hint" />
		</div>

		<!-- the picked provider: where its key comes from, and the key -->
		<form
			v-else
			class="flex flex-col gap-4"
			:class="list && 'max-w-[400px]'"
			@submit.prevent="connect"
		>
			<!-- in settings the page's heading names it -->
			<div v-if="!list" class="flex items-center gap-2.5">
				<span
					v-if="picked.server"
					class="lucide-server size-[18px] text-ink-gray-6"
					aria-hidden="true"
				/>
				<ProviderIcon v-else :provider-id="picked.id" :size="18" bare />
				<p class="text-base-medium text-ink-gray-8">
					{{ picked.server ? picked.name : __("Connect {0}", [picked.name]) }}
				</p>
			</div>
			<!-- a server of one's own: its name, the API it speaks, its address, and a key only if it
			     asks for one -->
			<template v-if="picked.server">
				<p class="text-p-base text-ink-gray-5">
					{{ __("A server of your own, such as vLLM, LM Studio or a LiteLLM proxy.") }}
				</p>
				<FormControl
					v-model="name"
					type="text"
					:label="__('Name')"
					:description="
						__('Its models are named {0}/<model>.', [
							name.trim().toLowerCase() || 'name',
						])
					"
					placeholder="my-server"
					autocomplete="off"
					autofocus
					:disabled="Boolean(busy)"
				/>
				<FormControl
					v-model="api"
					type="select"
					:label="__('API')"
					:options="getApis()"
					:disabled="Boolean(busy)"
				/>
				<FormControl
					v-model="url"
					type="url"
					:label="__('Server URL')"
					placeholder="https://models.example.com/v1"
					autocomplete="off"
					:disabled="Boolean(busy)"
				/>
			</template>
			<!-- one sentence around its link, set tight so the spaces are the sentence's own -->
			<p v-else class="text-p-base text-ink-gray-5">
				{{ KEY_HELP[0]
				}}<a :href="picked.keys" target="_blank" rel="noopener" :class="LINK">
					{{ picked.console
					}}<span
						class="lucide-arrow-up-right ml-0.5 inline-block size-3"
						aria-hidden="true" /></a
				>{{ KEY_HELP[1] }}
			</p>
			<!-- a resource of one's own has an address of its own -->
			<FormControl
				v-if="picked.endpoint"
				v-model="url"
				type="url"
				:label="__('Endpoint')"
				:placeholder="picked.endpoint"
				autocomplete="off"
				:disabled="Boolean(busy)"
			/>
			<FormControl
				v-model="key"
				type="password"
				:label="picked.server ? __('API key (if it needs one)') : __('API key')"
				:placeholder="__('Paste the key')"
				autocomplete="off"
				:autofocus="!picked.server"
				:disabled="Boolean(busy)"
			/>
			<p v-if="error" class="-mt-2 flex flex-wrap items-center gap-x-2 text-sm">
				<span class="text-ink-red-5">{{ error.message }}</span>
				<a
					v-if="error.href"
					:href="error.href"
					target="_blank"
					rel="noopener"
					:class="LINK"
				>
					{{ error.link
					}}<span
						class="lucide-arrow-up-right ml-0.5 inline-block size-3"
						aria-hidden="true"
					/>
				</a>
			</p>
			<div class="flex items-center gap-2">
				<Button
					type="submit"
					variant="solid"
					:label="__('Connect')"
					:loading="Boolean(busy)"
					:disabled="!canSubmit"
				/>
				<Button
					v-if="showBack"
					variant="ghost"
					:label="__('Back')"
					:disabled="Boolean(busy)"
					@click="back"
				/>
			</div>
		</form>
	</div>
</template>

<script setup lang="ts">
import { computed, inject, onMounted, ref, watch } from "vue";
import { Button, ErrorMessage, FormControl, ItemListRow } from "frappe-ui";
import { translate as __ } from "../../utils/translate";
import { FLOW_SETTINGS_DIRTY, call } from "./host";
import ProviderIcon from "./ProviderIcon.vue";
import { OTHERS, PRODUCTS, detectService, getApis, serviceFor, type Service } from "./services";

// Connecting an AI provider: pick one and paste its key, which the server checks with it before
// saving; no model is added. Ollama running beside the site needs no key, and a server of one's
// own its name, API and address; Azure its resource's endpoint. Given a `service`, it starts on that
// one (a new key for it), and Back is `cancel`. A page with a Back of its own passes
// `showBack: false` and calls `back()` from it. Settings pass `list`: every provider, those
// `connected` already marked.
const props = withDefaults(
	defineProps<{
		service?: string | null;
		showBack?: boolean;
		list?: boolean;
		connected?: string[];
	}>(),
	{ service: null, showBack: true, list: false, connected: () => [] }
);
// `picked` tells a page with its own heading which provider the key is for
// `use`: the first run's pick of a provider connected already, which needs no key again
const emit = defineEmits<{
	connected: [event: { service: Pick<Service, "id" | "name"> }];
	cancel: [];
	picked: [service: Picked | null];
	use: [service: Pick<Service, "id" | "name">];
}>();

// a provider being connected: a listed one, Ollama, or a server of one's own
type Picked = Pick<Service, "id" | "name"> & Partial<Service> & { server?: boolean };
interface Choice {
	id: string;
	icon?: string;
	title: string;
	by: string;
	done?: boolean;
	run: () => void;
}
interface Refusal {
	message: string;
	href?: string;
	link?: string;
}

const picked = ref<Picked | null>(serviceFor(props.service));
const key = ref("");
const url = ref(""); // the address of a server of one's own, or of an Azure resource
const name = ref(""); // the name the models of a server of one's own go under
const api = ref("chat_completions"); // the API a server of one's own speaks
const busy = ref(""); // the provider being checked
const error = ref<Refusal | null>(null); // why the key was refused, with where to fix it
const hint = ref(""); // why Ollama, which has no key line, didn't connect
const ollama = ref<string[]>([]); // the models of an Ollama running beside the site
const ready = ref(false); // asked the server what it can offer
watch(picked, (now) => emit("picked", now), { immediate: true });
// a typed key, address or name is unsaved until it connects; Back clears them
const saved = ref(false);
const unsaved = computed(
	() => !saved.value && Boolean(key.value.trim() || url.value.trim() || name.value.trim())
);
inject(FLOW_SETTINGS_DIRTY, null)?.(unsaved);

// a key that names its own provider is connected to that one, whichever was picked
watch(key, (value) => {
	error.value = null;
	const named = detectService(value);
	if (named && named.id !== picked.value?.id && !picked.value?.server) picked.value = named;
});

const OLLAMA: Picked = { id: "ollama", name: "Ollama" };
const SERVER: Picked = { id: "custom", name: __("Custom provider"), server: true };
// Ollama is saved under LiteLLM's name for its chat endpoint
const taken = computed(
	() => new Set(props.connected.map((id) => (id === "ollama_chat" ? "ollama" : id)))
);
const choice = (service: Service): Choice => ({
	id: service.id,
	title: service.name,
	by: service.maker === service.name ? "" : __("by {0}", [service.maker]),
	done: taken.value.has(service.id),
	run: () => (taken.value.has(service.id) ? emit("use", service) : pick(service)),
});
const ollamaChoice = computed<Choice[]>(() =>
	ollama.value.length
		? [
				{
					id: "ollama",
					title: "Ollama",
					by: __("on this server"),
					done: taken.value.has("ollama"),
					run: () =>
						taken.value.has("ollama") ? emit("use", OLLAMA) : check(OLLAMA, null),
				},
		  ]
		: []
);
const all = computed(() => [
	...ollamaChoice.value,
	...PRODUCTS.map(choice),
	...OTHERS.map(choice),
]);
// the first run's list: the popular ones, then a row that opens the rest in place
const expanded = ref(false);
const shown = computed<Choice[]>(() => {
	const popular = [...ollamaChoice.value, ...PRODUCTS.map(choice)];
	const rest = [
		...OTHERS.map(choice),
		{
			id: "server",
			icon: "lucide-server",
			title: __("Custom provider"),
			by: "",
			run: () => pick(SERVER),
		},
	];
	const more: Choice = {
		id: "more",
		icon: "lucide-ellipsis",
		title: __("More providers"),
		by: "",
		run: () => (expanded.value = true),
	};
	return [...popular, ...(expanded.value ? rest : [more])];
});

function pick(service: Picked) {
	picked.value = service;
	error.value = null;
	hint.value = "";
}

// out of the picked provider to the list; from the list, or a provider given, out of setup
function back() {
	if (busy.value) return;
	if (props.service || !picked.value) return emit("cancel");
	picked.value = null;
	key.value = "";
	url.value = "";
	name.value = "";
	error.value = null;
}

// a server of one's own needs its name and address; a listed service its key, and its address
// when it has one of its own
const canSubmit = computed(() => {
	if (!picked.value) return false;
	if (picked.value.server) return Boolean(url.value.trim() && name.value.trim());
	return Boolean(key.value.trim() && (!picked.value.endpoint || url.value.trim()));
});

function connect() {
	if (!picked.value || !canSubmit.value) return;
	const address = picked.value.server || picked.value.endpoint ? url.value.trim() : undefined;
	check(picked.value, key.value.trim(), address);
}

// the server asks the provider, saves it when the key works, and says why when it doesn't
async function check(service: Picked, apiKey: string | null, baseUrl?: string) {
	busy.value = service.id;
	error.value = null;
	hint.value = "";
	// a server of one's own goes by the name it was given
	const provider = service.server ? name.value.trim().toLowerCase() : service.id;
	try {
		const result = await call<ConnectResult>("frappe.flow.api.setup.connect", {
			provider,
			api_key: apiKey,
			base_url: baseUrl,
			api: service.server ? api.value : undefined,
		});
		if (result.ok) {
			saved.value = true;
			const named = service.server ? { ...service, id: provider, name: provider } : service;
			return emit("connected", { service: named });
		}
		error.value = refusal(service, result);
	} catch (failure) {
		error.value = { message: (failure as Error).message };
	} finally {
		busy.value = "";
	}
	if (!apiKey && !baseUrl && error.value) hint.value = error.value.message;
}

interface ConnectResult {
	ok: boolean;
	reason?: string;
	message: string;
}

function refusal(service: Picked, { reason, message }: ConnectResult): Refusal {
	if (reason === "wrong_key")
		return { message, href: service.keys, link: __("Create a new key") };
	return { message };
}

onMounted(async () => {
	try {
		ollama.value =
			(await call<{ ollama?: string[] }>("frappe.flow.api.setup.setup_options")).ollama ??
			[];
	} catch {
		// the listed providers are offer enough
	}
	ready.value = true;
});
defineExpose({ back });

const ROW_BUTTON =
	"block w-full rounded-4 text-start outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3";
// settings' tiles: outlined, like the email provider picker
const TILE =
	"flex h-11 min-w-0 items-center gap-3 rounded-6 border border-outline-gray-2 px-3 text-left transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-outline-gray-3 enabled:hover:border-outline-gray-4 disabled:cursor-default";
// split where the console's link goes
const KEY_HELP = __("Create a key in the {0} and paste it here.").split("{0}");
const LINK =
	"inline-flex items-center text-ink-gray-7 underline decoration-outline-gray-3 underline-offset-4 hover:decoration-outline-gray-6";
</script>
