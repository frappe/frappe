<template>
	<!-- clip, not hidden: a hidden root still scrolls when focus lands in the closed panel.
	     The root is the sidebar's colour, so on the /flow page the chat stands on it as a raised
	     panel; the launcher's panel keeps it flat at any size, and an app's page has the chat on
	     its own surface, as one with the page. The chat, its steps and the composer all read at
	     Desk's base size (14px), at every width -->
	<div
		ref="root"
		class="flex h-full min-h-0 overflow-clip text-base text-ink-gray-8 [--flow-chat-text:theme(fontSize.base)] [--flow-step-text:theme(fontSize.base)]"
		:class="embedded ? 'bg-surface-base' : 'flow-sidebar-surface'"
	>
		<SessionSidebar
			v-if="!noSidebar"
			:open="sidebarOpen"
			:chat-in-view="!pageKind"
			:before-switch="leavePage"
			:apps="apps"
			:logout="logout"
			:user="page.state.boot.user"
			@close="store.setSidebarOpen(false)"
		/>
		<div
			class="flex min-w-0 flex-1 overflow-clip bg-surface-base"
			:class="embedded ? 'relative' : inPanel ? '' : 'md:m-1 md:rounded-5 md:shadow-sm'"
		>
			<!-- the chats, under the app's header, whose All chats opens them -->
			<div v-if="embedded" class="absolute right-2 top-0">
				<ChatHistory ref="history" :clock="false" />
			</div>
			<RecordPage v-if="pageKind" :kind="pageKind" />
			<!-- hidden under a page, not taken away: the chat waits as it was, its box's draft and
			     files too, and inert, so nothing in it answers keys meanwhile -->
			<main
				ref="chat"
				v-show="!pageKind"
				:inert="pageKind ? true : null"
				class="relative flex min-w-0 flex-1 flex-col bg-surface-base"
			>
				<!-- an app's page has a header of its own, which the chat's title and actions fill -->
				<ChatHeader
					v-if="!embedded"
					:sidebar-open="sidebarOpen"
					:workspace="false"
					:actions="chatActions"
					:crumb="agentCrumb"
					:history="noSidebar"
					:manage="!inPanel"
					:beside-navbar="panelHost"
					:app-menu="APP_MENU"
					:before-switch="leavePage"
					@open-sidebar="store.setSidebarOpen(true)"
				>
					<template v-if="inPanel" #end>
						<Button variant="ghost" icon="lucide-external-link" :title="__('Open in new tab')" @click="openInTab" />
						<Button variant="ghost" icon="lucide-x" :title="__('Close')" @click="closePanel" />
					</template>
				</ChatHeader>
				<MessageList
					:suggestions="!readOnly"
					:center-composer="!inPanel && !readOnly && !needsSetup"
				>
					<template #empty="{ mark }">
						<SetupPanel v-if="needsSetup" @open="openSettings">
							<template #mark><BrandMark line :size="28" /></template>
						</SetupPanel>
						<!-- the mark over a quiet heading, the mark a step smaller in a narrow frame -->
						<template v-else>
							<BrandMark
								line
								:size="32"
								v-bind="mark"
								class="min-h-0 shrink max-md:!h-7 max-md:!w-7"
							/>
							<h2 class="text-balance text-[22px] text-ink-gray-8">
								{{ __("What would you like to do?") }}
							</h2>
							<PageOffers class="justify-center px-5" :ideas="pageIdeas" @pick="pick" />
						</template>
					</template>
					<template #error="{ error }">
						{{ error.message }}
						<button
							v-if="error.settings_tab === 'models' && page.can('Flow Model', 'write')"
							type="button"
							class="underline"
							@click="openSettings(error.settings_tab)"
						>
							{{ __("Connect a provider") }}
						</button>
					</template>
				</MessageList>
				<Composer
					v-if="!readOnly && !needsSetup"
					ref="composer"
					:commands="COMMANDS"
					:mentions="false"
					:images-only="false"
					:placeholder="placeholder"
					:modes="MODES"
					:plus-lists="plusLists"
					new-chat-mode-right
				>
					<template #above>
						<PageOffers :offers="offers" :ideas="blockIdeas" @attach="attach" @pick="pick" />
					</template>
					<template #below="{ starting }">
						<p v-if="starting && !inPanel" class="mt-2 px-3 text-center text-sm text-ink-gray-5">
							{{ __("Flow is in beta and can make mistakes") }}
						</p>
					</template>
					<template #model-warning>
						<div v-if="defaultWarning" class="px-1 text-base text-ink-gray-5">
							{{ defaultWarning.before
							}}<button v-if="defaultWarning.link" type="button" class="underline" @click="openSettings('general')">{{
								defaultWarning.link
							}}</button
							>{{ defaultWarning.after }}
						</div>
					</template>
					<!-- a new chat's agent and skills, as buttons beside the + -->
					<template #tools="{ starting, tall, insert }">
						<ChatPickers v-if="starting" :insert="insert" :tall="tall" />
					</template>
					<!-- a started chat's + menu: skills (it keeps its agent) -->
					<template #plus-list="{ id, beside, close, insert }">
						<SkillPicker v-if="id === 'skills'" :beside="beside" @close="close" @pick="insert" />
					</template>
					<template #palette="{ view, query, close, back }">
						<AgentPalette
							v-if="view === 'agents'"
							:query="query"
							@close="close"
							@back="back"
						/>
					</template>
				</Composer>
				<p
					v-else-if="readOnly"
					class="absolute inset-x-0 bottom-0 px-5 pb-5 text-center text-sm text-ink-gray-5"
				>
					{{ readOnlyNote }}
				</p>
			</main>
			<WorkspacePanel v-if="!pageKind" :beside-navbar="panelHost">
				<template #empty>
					<p class="text-sm text-ink-gray-4">{{ __("A sub-agent's thread opens here.") }}</p>
				</template>
			</WorkspacePanel>
		</div>
		<!-- an app's page has the app's own dialogs and toasts, which the chat's join -->
		<template v-if="!embedded">
			<Dialogs />
			<!-- a narrow frame's toasts drop from the top, off the composer, as the harness's do -->
			<ToastProvider :position="layout.narrow ? 'top-center' : 'bottom-right'" />
		</template>
		<FlowSettings />
		<TranscriptDialog />
		<ShareChat v-if="canShare" ref="share" />
	</div>
</template>

<script setup>
import { computed, inject, onBeforeUnmount, onMounted, provide, ref, watch } from "vue";
import { isNavigationFailure, useRoute, useRouter } from "vue-router";
import { Button, Dialogs, toast, ToastProvider, useColorScheme } from "frappe-ui";
import BrandMark from "@flow/ui-core/components/BrandMark.vue";
import ChatHeader from "@flow/ui-core/components/ChatHeader.vue";
import ChatHistory from "@flow/ui-core/components/ChatHistory.vue";
import Composer from "@flow/ui-core/components/Composer.vue";
import MessageList from "@flow/ui-core/components/MessageList.vue";
import SessionSidebar from "@flow/ui-core/components/SessionSidebar.vue";
import TranscriptDialog from "@flow/ui-core/components/TranscriptDialog.vue";
import WorkspacePanel from "@flow/ui-core/components/WorkspacePanel.vue";
import { isPageEvent } from "@flow/ui-core/inert.js";
import { installShortcuts } from "@flow/ui-core/shortcuts.js";
import { chatMenuItems } from "@flow/ui-core/chatMenu.js";
import { installFocusRings } from "@flow/ui-core/focusRings.js";
import { installViewport } from "@flow/ui-core/viewport.js";
import { provideComposerHeight } from "@flow/ui-core/composerHeight.js";
import { provideFileDrop } from "@flow/ui-core/fileDrop.js";
import { layout, measureLayoutBy } from "@flow/ui-core/layout.js";
import { createFlowStore } from "@flow/ui-core/store.js";
import { conversationTitle, hasUsage } from "@flow/ui-core/transcript.js";
import { __ } from "@flow/ui-core/translate.js";
import { SetupPanel } from "@framework/ui/FlowSettings";

import { FrappeClient } from "../api/client.js";
import * as transport from "../api/frappe.js";
import { connectSocket } from "../api/socket.js";
import { createPage } from "../page.js";
import { useHostMode } from "../panel.js";
import RecordPage from "../pages/RecordPage.vue";
import { FORMS } from "../pages/pages.js";
import FlowSettings from "../settings/FlowSettings.vue";
import { defaultModelProblem, FLOW_SETTINGS_HOST, getSpecs } from "@framework/ui/FlowSettings";
import AgentPalette from "./AgentPalette.vue";
import ChatPickers from "./ChatPickers.vue";
import FeedbackBar from "./FeedbackBar.vue";
import PageOffers from "./PageOffers.vue";
import ShareChat from "./ShareChat.vue";
import SkillPicker from "./SkillPicker.vue";
import { useAgent } from "./agent.js";
import { usePageOffers } from "./pageOffers.js";
import { readScreen } from "./screen.js";
import { presentTool } from "./toolMeta.js";

// the composer commands Flow serves, its own agent picker first; the rest need the
// daemon's file system or providers, and a thinking level is set in a model's Extra Params
const COMMANDS = [
	{ name: "agents", label: __("Agent"), icon: "lucide-bot", hint: __("Choose the agent"), view: "agents" },
	"model",
	"transcript",
	"new",
	"rewind",
	"compact",
	"abort",
	"settings",
];
// the approval modes in Flow's terms: its tools act on documents, not files
const MODES = [
	{ id: "auto", label: __("Auto"), desc: __("A helper model handles approvals.") },
	{ id: "ask", label: __("Ask for approval"), desc: __("Asks before changing anything.") },
	{ id: "auto_approve", label: __("Auto-approve"), desc: __("Runs everything without asking.") },
];

const props = defineProps({ boot: { type: Object, required: true } });
const mode = useHostMode();
const { embedded, inPanel, ownsWindow, panelHost } = mode;
// what the page and the store save, per user
const storageKey = `flow.page.${props.boot.user?.name ?? "user"}`;

// the store's model refresh is the boot call; the page asks for it when boot goes stale
const page = createPage(props.boot, {
	storageKey,
	refresh: () => store.refreshModels(),
	sync: (sid) => client.syncSession(sid),
	renamedModel: (from, to) => store.renamedModel(from, to),
	reloadSkills: () => store.loadSkills({ force: true }),
});
const socket = connectSocket(props.boot);
const client = new FrappeClient({
	socket,
	boot: props.boot,
	transport,
	hooks: {
		agent: () => page.state.agent,
		onBoot: page.onBoot,
		onSession: page.onSession,
		onRows: page.onRows,
		pageTools: () =>
			host?.page?.value?.tools?.map(({ name, description, parameters }) => ({
				name,
				description,
				parameters,
			})),
	},
});
const store = createFlowStore(client, {
	requireCwd: false,
	storageKey,
	presentTool: (name, args, result) => pageToolCard(name) ?? presentTool(name, args, result),
	turnActions: FeedbackBar,
	listedModel: true, // list_sessions names each chat's model in force
	onlyListedModels: true, // boot lists the models this user may use
});
provide("flow", store);
// settings take the page as their host; the theme and Cmd+S are the app's beside the launcher's
// panel or on an app's page
provide(FLOW_SETTINGS_HOST, {
	...page,
	ownsWindow,
	isPageKey: (event, el) => mode.inPanel || isPageEvent(event, el),
	get prefs() {
		return store.state.prefs;
	},
	// the only pref settings change
	setPref: (key, value) => key === "separateToolCalls" && store.setSeparateToolCalls(value),
});
// in the launcher's panel and on an app's page the window's history is the app's
provide("flowBesidePage", !ownsWindow);
// the agent's read_screen: the panel, or the chat on an app's page, reads the page around it and
// answers for the chat it shows. A tab of its own has no page; it answers late, so a panel on the
// same chat is heard first
const STANDALONE_DELAY = 1500;
const lateAnswer = () => new Promise((resolve) => setTimeout(resolve, STANDALONE_DELAY));
async function answerFromPage(message, answerWith) {
	if (!message?.token || message.session !== store.state.sessionId) return;
	const answer = { session: message.session, token: message.token };
	if (ownsWindow) {
		await lateAnswer();
		answer.error = "Flow is open in a tab of its own, with no page beside it.";
	} else {
		try {
			answer.screen = await answerWith();
		} catch (error) {
			answer.error = `The page beside the chat could not answer: ${error?.message ?? error}`;
		}
	}
	try {
		await transport.call("frappe.flow.api.screen_result", answer);
	} catch {
		// another panel on the chat answered first, or the call stopped waiting
	}
}
socket.on("flow:read_screen", (message) =>
	answerFromPage(message, () =>
		// the panel's chat is the island's host; on an app's page it is the root itself
		readScreen(
			window,
			inPanel ? root.value?.getRootNode().host : root.value,
			host?.page?.value?.read?.()
		)
	)
);
// a tool the page around the chat brought: that page runs it. One without it answers late, so
// the page that has it is heard first
const pageTool = (name) => host?.page?.value?.tools?.find((tool) => tool.name === name);
socket.on("flow:page_tool", (message) =>
	answerFromPage(message, async () => {
		const tool = pageTool(message.tool);
		if (!tool) {
			await lateAnswer();
			throw new Error("The page that brought this tool is not open beside the chat.");
		}
		return tool.run(message.args ?? {});
	})
);
function pageToolCard(name) {
	const tool = pageTool(name);
	return tool?.label
		? { icon: tool.icon, label: tool.label, done: tool.done ?? tool.label, expandable: false }
		: null;
}
// the app around the chat owns the theme, which the island follows
if (ownsWindow) useColorScheme();
// the store keys a new chat's skills by folder; here they follow the chosen agent
watch(
	() => page.state.agent,
	() => void store.loadSkills({ force: true })
);
// a new chat starts on its agent's model; one picked for it holds until the agent changes,
// and over a reload while the user may still use it
let onLoad = true;
watch(
	[
		() => !store.state.sessionId,
		() => page.state.agent,
		() => page.state.boot.agents.find((agent) => agent.name === page.state.agent)?.model,
	],
	([draft, , model]) => {
		const last = store.state.prefs.lastModel;
		const picked = last !== (page.followedModel() ?? model);
		const kept = onLoad && picked && page.state.boot.models.some((m) => m.name === last);
		onLoad = false;
		if (!draft || kept) return;
		// no model any more, as when the admin clears the default: only the user's own pick stays
		if (!model) {
			if (picked) return;
			page.followModel("");
			return store.selectModel(null);
		}
		page.followModel(model);
		store.selectModel(model);
	},
	{ immediate: true }
);

// the launcher's panel, and a narrow frame worked by a mouse, have no sidebar: the chat's menu
// lists the chats, and a narrow tab's gear leads to settings, which the panel leaves to Desk and
// the /flow tab. A phone keeps the sidebar as a drawer. An app's page lists the chats itself
const noSidebar = computed(() => embedded || (!layout.phone && (layout.narrow || inPanel)));
provide("noSidebar", noSidebar);
const sidebarOpen = computed(() => !noSidebar.value && store.state.sidebarOpen);
// the sidebar menu's way to Desk and the other apps, asked for once a sidebar shows
const apps = ref([]);
watch(
	noSidebar,
	async (none) => {
		if (none || apps.value.length) return;
		const installed = await transport.call("frappe.apps.get_apps").catch(() => []);
		apps.value = [{ title: "Desk", route: "/desk", logo: "/assets/frappe/images/frappe-framework-logo.svg" }, ...installed];
	},
	{ immediate: true }
);
async function logout() {
	await transport.call("logout");
	window.location.assign("/login");
}
// the way back to the rest of the site, in the floating sidebar's menu; the sidebar's own menu
// lists Desk under Apps
const APP_MENU = [{ label: __("Go to Desk"), icon: "lucide-external-link", onClick: () => (window.location.href = "/app") }];
provide("appMenu", APP_MENU);
// the composer asks in the name of the agent that answers
const placeholder = computed(() => {
	const name = store.state.session?.agent ?? page.state.agent;
	const title = page.state.boot.agents.find((agent) => agent.name === name)?.title ?? "Flow";
	return __("Ask {0}…", [title]);
});
// the header names a chat's agent where the harness names its folder
const { current: agent, title: agentTitle } = useAgent(store, page);
const agentCrumb = computed(() => (agent.value ? { label: agentTitle.value } : null));
// someone else's chat is view-only: its tools would run as its owner
const readOnly = computed(() => Boolean(page.state.readOnly[store.state.sessionId]));
// only its owner shares a chat, once it has loaded and said who that is
const canShare = computed(() => {
	const owner = page.state.owner[store.state.sessionId]?.name;
	return Boolean(owner) && owner === page.state.boot.user?.name;
});
// the owner's chat menu leads with Share
const share = ref(null);
const chatActions = computed(() =>
	canShare.value
		? [{ label: __("Share"), icon: "lucide-share-2", onClick: () => share.value.show() }]
		: []
);
// a viewer learns whose chat it is
const readOnlyNote = computed(() => {
	const owner = page.state.owner[store.state.sessionId]?.full_name;
	return owner
		? __("Only {0} can send messages in this chat.", [owner])
		: __("Only the owner of this chat can send messages.");
});
// no model or no agent: the empty state says so, and there is no composer yet
const needsSetup = computed(
	() => !page.state.boot.models?.length || !page.state.boot.agents?.length
);
// a new chat waiting for the default model, for an admin: why, and a link to choose another. A
// started chat keeps its model whatever the default, so the composer's own line serves it
const defaultWarning = computed(() => {
	const problem = defaultModelProblem(page.state.boot);
	const name = page.state.boot.default_model || null;
	const model = store.state.conversation.model ?? store.state.prefs.lastModel;
	const started = store.state.sessionId || route.params.session; // named before it opens
	if (!problem || started || (model || null) !== name) return null;
	const text = {
		unset: __("No default model is set. Pick a model or <a>choose a default</a>."),
		off: __("{0} is off. Pick another model or <a>change the default</a>.", [name]),
		provider_off: __(
			"{0} can't answer: its provider is off. Turn it on, pick another model or <a>change the default</a>.",
			[name]
		),
	}[problem];
	const [before, link, after] = text.split(/<\/?a>/);
	return { before, link, after };
});
// an error's link: settings on its tab
function openSettings(tab) {
	page.state.settingsTab = tab;
	store.setSettingsOpen(true);
}

// the launcher listens for the header's ×; a new tab takes the chat over from the panel
const host = inject("flowHost", null);
const closePanel = () => host?.close();
function openInTab() {
	window.open(`/flow${route.fullPath}`, "_blank", "noopener");
	closePanel();
}

// on an app's page, what the header here would offer, for the app's own header: the chat's menu,
// the chat list its clock opens in the panel and the transcript its token readout opens. A chat
// picked from the list replaces a page, which may first ask about unsaved edits
const history = ref(null);
async function showHistory() {
	if (await leavePage()) history.value.show();
}
const used = computed(() => hasUsage(store.state.conversation));
const ownMenu = computed(() =>
	Boolean(store.state.sessionId && store.state.session && !store.state.session.read_only)
);
const hostActions = computed(() => {
	const actions = [
		...chatActions.value,
		{ label: __("All chats"), icon: "lucide-history", onClick: showHistory },
		...(used.value
			? [{ label: __("Transcript"), icon: "lucide-list", onClick: () => store.setTranscriptOpen(true) }]
			: []),
	];
	const items = chatMenuItems(store, {
		sessionId: ownMenu.value ? store.state.sessionId : null,
		get title() {
			return store.state.session?.title ?? conversationTitle(store.state.conversation) ?? "";
		},
		actions,
	});
	return items.map(({ label, icon, onClick }) => ({ label, icon, onClick }));
});
if (embedded) watch(hostActions, (actions) => host.actions(actions), { immediate: true });

// the composer floats over the list, which pads by its measured height
const composer = ref(null);
const chat = ref(null);
const root = ref(null);
const { offers, blockIdeas, pageIdeas, attach, pick } = usePageOffers({
	store,
	page: computed(() => host?.page?.value),
	message: host?.message,
	composer,
	ready: computed(() => !needsSetup.value),
});
provideComposerHeight(composer);
provideFileDrop(chat, composer, root);

watch(
	() => store.state.toast,
	(item) => {
		if (!item) return;
		if (item.kind === "error") toast.error(item.message);
		else toast.success(item.message);
	}
);

// the route names the open conversation, so links and reloads keep it
const route = useRoute();
const router = useRouter();
// a setup form's record in the chat's place, for whoever may read its records
// a started chat's + menu after Attach: skills where there are some or one can be added. A new chat
// has its own buttons for its agent and skills (ChatPickers)
const plusLists = computed(() =>
	(store.state.skills ?? []).length || page.can("Flow Skill", "create")
		? [{ id: "skills", label: __("Skills"), icon: "lucide-book-open", startedOnly: true }]
		: []
);
const forms = computed(() => {
	const specs = getSpecs();
	return FORMS.filter((item) => page.can(specs[item.key].doctype, "read"));
});
const pageKind = computed(() => {
	const { kind } = route.params;
	return forms.value.some((item) => item.key === kind) ? kind : null;
});
watch(
	() => store.state.sessionId,
	(id) => {
		if (route.params.kind) return; // a page is left by a link of its own
		const target = id ? `/s/${id}` : "/";
		if (route.path !== target) router.replace(target);
	}
);
watch(
	() => route.params.session,
	(id) => {
		if (pageKind.value) return; // the chat waits behind a page as it was, its box and all
		if (id && id !== store.state.sessionId) store.openSession(id, { quiet: reopened(id) });
		else if (!id && store.state.sessionId) store.startNewChat();
	}
);

// a page the user may not read is the new chat
watch(
	() => route.params.kind && !pageKind.value,
	(refused) => refused && router.replace("/"),
	{ immediate: true }
);
// back from a page at a new chat's address, a chat that opened behind it (a first message's)
// takes its own
watch(pageKind, (kind, was) => {
	if (was && !kind && route.name === "new" && store.state.sessionId)
		router.replace(`/s/${store.state.sessionId}`);
});
// whatever changes the chat behind a page waits for this: back to that chat, through the page's
// guard (unsaved edits ask). False keeps the page, and the chat as it was
async function leavePage() {
	if (!pageKind.value) return true;
	const failure = await router.push(store.state.sessionId ? `/s/${store.state.sessionId}` : "/");
	return !isNavigationFailure(failure);
}
provide("leavePage", leavePage);

// the tab names the chat, or the page and its record as the page's bar does; an app's page names
// it in its own header
watch(
	() => {
		if (!pageKind.value) return store.state.session?.title;
		const { record } = route.params;
		return record === "new" ? __("New {0}", [getSpecs()[pageKind.value].singular]) : record;
	},
	(title) => {
		if (embedded) host?.title(title || null);
		else if (ownsWindow) document.title = title ? `${title} · Flow` : "Flow";
	},
	{ immediate: embedded }
);

let uninstallShortcuts = null;
let uninstallFocusRings = null;
let uninstallViewport = null;
let unmeasure = null;
onMounted(async () => {
	// an island lays out by its own box, which a panel narrows; the page's width says nothing
	unmeasure = measureLayoutBy(root.value);
	// they capture the window's keys, which an app's page keeps
	if (ownsWindow) uninstallShortcuts = installShortcuts(store);
	uninstallFocusRings = installFocusRings(
		...[root.value, root.value.getRootNode().host].filter(Boolean)
	);
	// the app around the chat owns the window's viewport
	if (ownsWindow) uninstallViewport = installViewport();
	store.refreshModels();
	await store.refreshSessions();
	// the route watcher, a click or a first message may have moved on while the list loaded,
	// and a page keeps its place
	if (store.state.sessionId || store.state.conversation.sending.length || route.params.kind)
		return;
	// an address with no chat is a new one
	const wanted = route.params.session;
	if (wanted) store.openSession(wanted, { quiet: reopened(wanted) });
});
// in the panel or on an app's page, a chat the user didn't pick: the one it last showed, or Back
// to one, either of which may since be gone. One an app asked for is picked
function reopened(id) {
	return !ownsWindow && id !== mode.askedSession;
}
onBeforeUnmount(() => {
	uninstallShortcuts?.();
	uninstallFocusRings?.();
	uninstallViewport?.();
	unmeasure?.();
	store.detach();
	socket.disconnect();
});
</script>
