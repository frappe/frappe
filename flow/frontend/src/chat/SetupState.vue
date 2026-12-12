<template>
	<!-- the first run inside the chat itself: a greeting, then the one thing missing and who can
	     add it. Hung from the top while connecting, so what changes below (a picked provider, an
	     error) never moves the greeting; centred when there is only a message -->
	<div
		class="flex w-full flex-1 flex-col items-center self-stretch pb-10"
		:class="[canConnect ? 'pt-[min(18vh,160px)]' : 'justify-center', siteKey ? 'gap-1.5' : 'gap-8']"
	>
		<div class="flex flex-col items-center gap-4 text-center">
			<BrandMark line :size="28" />
			<div class="flex flex-col gap-1.5">
				<h1 class="text-2xl-semibold text-ink-gray-9">{{ greeting }}</h1>
				<p v-if="!siteKey" class="max-w-sm text-pretty text-p-base text-ink-gray-5">{{ subline }}</p>
			</div>
		</div>
		<template v-if="canConnect">
			<!-- connected, a model is picked to start with; nothing is added on its own -->
			<SiteKeyNotice v-if="siteKey" @accepted="added" @rejected="rejected = true" />
			<PickModel v-else-if="provider && !switching" :provider="provider" @added="added" @switch="switching = true" />
			<ConnectSetup v-else :connected="connectedIds" @connected="connected" @use="use" />
		</template>
		<Button v-else-if="hasModels && canEnable" variant="solid" :label="__('Enable an agent')" @click="open('agents')" />
	</div>
</template>

<script setup>
import { computed, inject, ref } from "vue";
import { Button, toast } from "frappe-ui";
import BrandMark from "@flow/ui-core/components/BrandMark.vue";
import { __ } from "@flow/ui-core/translate.js";

import { ConnectSetup } from "@framework/ui/FlowSettings";
import PickModel from "./setup/PickModel.vue";
import SiteKeyNotice from "./setup/SiteKeyNotice.vue";

// The empty state until a model and an agent exist: what is missing, and who can add it.
// Connecting a provider is a few clicks; finishing it is the chat.
const flow = inject("flow");
const page = inject("flowPage");
const hasModels = computed(() => page.state.boot.models.length > 0);
const canConnect = computed(
	() => !hasModels.value && page.can("Flow Provider", "create") && page.can("Flow Model", "create")
);
const rejected = ref(false);
const siteKey = computed(() => canConnect.value && page.state.boot.site_key && !rejected.value);
const canEnable = computed(() => page.can("Flow Agent", "write"));
// the provider just connected or picked again, else the one boot names
const connectedNow = ref(null);
const provider = computed(() => connectedNow.value ?? page.state.boot.providers?.[0]);
// those connected already, ticked when another is chosen: boot's, and any connected here before
// boot is fetched again
const connectedHere = ref([]);
const connectedIds = computed(() => [...new Set([...(page.state.boot.providers ?? []), ...connectedHere.value])]);
const switching = ref(false); // connecting another provider in place of the one there

// the greeting a colleague would give, by the hour and the first name
const greeting = computed(() => {
	const hour = new Date().getHours();
	const name = page.state.boot.user?.full_name?.split(" ")[0];
	if (hour < 5) return name ? __("Hello, {0}", [name]) : __("Hello");
	if (hour < 12) return name ? __("Good morning, {0}", [name]) : __("Good morning");
	if (hour < 17) return name ? __("Good afternoon, {0}", [name]) : __("Good afternoon");
	return name ? __("Good evening, {0}", [name]) : __("Good evening");
});
const subline = computed(() => {
	if (canConnect.value && provider.value && !switching.value) return __("Pick the model chats start with.");
	if (canConnect.value) return __("Connect a provider to get started.");
	if (!hasModels.value) return __("An admin needs to connect a provider first.");
	return canEnable.value
		? __("Every model is set, but no agent is enabled.")
		: __("Ask an administrator to enable an agent.");
});

// connected: boot names the provider, and its models are picked from
function connected({ service }) {
	use(service);
	connectedHere.value.push(connectedNow.value);
	page.changed("Flow Provider");
	toast.success(__("{0} is connected for everyone", [service.name]));
}

// Ollama is saved under LiteLLM's name for its chat endpoint
function use(service) {
	connectedNow.value = service.id === "ollama" ? "ollama_chat" : service.id;
	switching.value = false;
}

// a model that answered: boot lists it, the composer appears, and the Assistant has its model
function added() {
	page.changed("Flow Model");
}

// settings on a tab
function open(tab) {
	page.state.settingsTab = tab;
	flow.setSettingsOpen(true);
}
</script>
