<template>
	<div class="pfb-flow">
		<div ref="log_ref" class="pfb-flow-log">
			<div v-if="!turns.length && !busy" class="pfb-flow-empty">
				{{
					attached.length
						? __("What should change here?")
						: __("What should this print format look like?")
				}}
			</div>
			<template v-for="(turn, i) in turns" :key="i">
				<div v-if="turn.role === 'user'" class="pfb-flow-user">
					<div v-if="turn.blocks.length || turn.files.length" class="pfb-flow-chips">
						<span
							v-for="label in turn.blocks"
							:key="label"
							class="es-badge"
							data-variant="outline"
						>
							<span class="pfb-flow-chip-name">{{ label }}</span>
						</span>
						<span
							v-for="(name, n) in turn.files"
							:key="n"
							class="es-badge"
							data-variant="outline"
							:title="name"
						>
							<span v-html="frappe.utils.icon('paperclip', 'xs')"></span>
							<span class="pfb-flow-chip-name">{{ name }}</span>
						</span>
					</div>
					<div class="pfb-flow-user-text">{{ turn.text }}</div>
				</div>
				<div
					v-else-if="turn.role === 'step'"
					class="pfb-flow-step"
					:data-state="turn.state"
				>
					<span v-html="frappe.utils.icon(STEP_ICONS[turn.state], 'xs')"></span>
					{{ turn[turn.state] }}
				</div>
				<div
					v-else-if="turn.role === 'flow'"
					class="pfb-flow-reply"
					v-html="to_html(turn.text)"
				></div>
				<div v-else class="pfb-flow-note" :data-role="turn.role">{{ turn.text }}</div>
			</template>
			<div v-if="partial" class="pfb-flow-reply" v-html="to_html(partial)"></div>
			<div v-else-if="busy && !approval && !step_running" class="pfb-flow-note">
				{{ status || __("Working") }}…
			</div>

			<div v-if="approval" class="pfb-flow-approval">
				<div>{{ approval_text }}</div>
				<div v-for="call in approval_details" :key="call.id">
					<div class="pfb-flow-approval-title">{{ call.title }}</div>
					<pre v-if="call.body" class="pfb-flow-approval-body">{{ call.body }}</pre>
				</div>
				<div class="pfb-flow-approval-actions">
					<button class="es-button" data-variant="outline" @click="chat.decide('Deny')">
						{{ __("Deny") }}
					</button>
					<button
						class="es-button"
						data-variant="outline"
						@click="chat.decide('Approve')"
					>
						{{ __("Allow") }}
					</button>
				</div>
			</div>

			<div v-if="!busy && !approval && suggestions.length" class="pfb-flow-suggestions">
				<button
					v-for="idea in suggestions"
					:key="idea"
					class="es-button pfb-flow-idea"
					data-variant="outline"
					@click="pick(idea)"
				>
					{{ idea }}
				</button>
			</div>
		</div>

		<div
			class="pfb-flow-composer"
			@paste="take_files($event, $event.clipboardData)"
			@dragover.prevent
			@drop="take_files($event, $event.dataTransfer)"
		>
			<div v-if="attached.length || files.length || uploading" class="pfb-flow-chips">
				<span v-for="block in attached" :key="block.label" class="es-badge">
					<span class="pfb-flow-chip-name">{{ block.name }}</span>
					<button
						class="pfb-flow-chip-remove"
						:title="__('Do not send this block')"
						@click="dropped.push(block.label)"
						v-html="frappe.utils.icon('x', 'xs')"
					></button>
				</span>
				<span
					v-for="(file, i) in files"
					:key="file.id"
					class="es-badge"
					:title="file.name"
				>
					<span class="pfb-flow-chip-name">{{ file.name }}</span>
					<button
						class="pfb-flow-chip-remove"
						:title="__('Remove')"
						@click="chat.discard_file(files.splice(i, 1)[0].id)"
						v-html="frappe.utils.icon('x', 'xs')"
					></button>
				</span>
				<span v-if="uploading" class="es-badge">{{ __("Uploading") }}…</span>
			</div>
			<textarea
				ref="input_ref"
				v-model="text"
				class="form-control pfb-flow-input"
				rows="2"
				:placeholder="
					attached.length ? __('What should change here?') : __('Describe the change')
				"
				@keydown.enter.exact.prevent="send()"
			></textarea>
			<div class="pfb-flow-composer-foot">
				<input
					ref="file_ref"
					type="file"
					hidden
					multiple
					:accept="SAMPLE_TYPES.join(',')"
					@change="add_files([...$event.target.files])"
				/>
				<button
					class="es-button"
					data-variant="ghost"
					data-icon-button="true"
					:title="__('Attach a file')"
					@click="file_ref.click()"
					v-html="frappe.utils.icon('paperclip', 'sm')"
				></button>
				<select
					v-if="models.length > 1"
					class="form-control form-control-sm pfb-flow-model"
					:value="model"
					:title="__('Model')"
					:disabled="busy || switching_model"
					@change="chat.set_model($event.target.value)"
				>
					<option v-for="m in models" :key="m.name" :value="m.name">
						{{ m.title }}
					</option>
				</select>
				<button
					v-if="running"
					class="es-button pfb-flow-send"
					data-variant="outline"
					data-icon-button="true"
					:title="__('Stop')"
					@click="chat.stop()"
					v-html="frappe.utils.icon('square', 'sm')"
				></button>
				<button
					v-else
					class="es-button pfb-flow-send"
					data-variant="outline"
					data-icon-button="true"
					:title="__('Send')"
					:disabled="!text.trim() || cannot_send"
					@click="send()"
					v-html="frappe.utils.icon('arrow-up', 'sm')"
				></button>
			</div>
		</div>
	</div>
</template>

<script setup>
import { computed, inject, nextTick, onMounted, onUnmounted, ref, watch } from "vue";
import { useChat } from "../flow/useChat";
import { EDIT_METHOD } from "../flow/useFlow";
import { SAMPLE_TYPES } from "../flow/files";
import { read_json, sanitize_html, write_json } from "../utils";

const STEP_ICONS = { running: "loader", done: "check", failed: "x" };

const store = inject("$store");
const { open, page, first_request, chat_key, chat_state, close } = store.flow;

const chat = useChat({
	page,
	stored_session: first_request.value ? null : read_json(chat_key),
	on_session: (session) => write_json(chat_key, session),
});
const {
	turns,
	partial,
	running,
	starting,
	switching_model,
	status,
	replies,
	approval,
	models,
	model,
} = chat;

const text = ref("");
const files = ref([]);
const dropped = ref([]);
const log_ref = ref(null);
const input_ref = ref(null);
const file_ref = ref(null);
const uploading = ref(0);

const sending = ref(false);
const cannot_send = computed(
	() => busy.value || switching_model.value || Boolean(uploading.value || approval.value)
);
const busy = computed(() => sending.value || running.value || starting.value);
const attached = computed(() =>
	page.value.blocks.filter((block) => !dropped.value.includes(block.label))
);
const suggestions = computed(() => {
	const [first, ...rest] = attached.value;
	if (first)
		return first.ideas.filter((idea) => rest.every(({ ideas }) => ideas.includes(idea)));
	return turns.value.length ? replies.value : page.value.ideas;
});
const step_running = computed(() => turns.value[turns.value.length - 1]?.state === "running");
const edits_this_format = ({ args }) =>
	args?.method === EDIT_METHOD && args.args?.name === page.value.name;
const only_edits = computed(() => approval.value.calls.every(edits_this_format));
const approval_text = computed(() =>
	only_edits.value ? __("Flow wants to change the print format") : __("Flow wants to do this:")
);
const approval_details = computed(() =>
	(only_edits.value ? [] : approval.value.calls).map((call) => {
		if (edits_this_format(call)) return { id: call.id, title: __("Change the print format") };
		const [title, ...body] = (call.prompt || frappe.unscrub(call.name)).split("\n");
		return { id: call.id, title, body: body.join("\n").trim() };
	})
);

const CODE_OR_INNER_UNDERSCORE = /(`+)[\s\S]*?\1|(?<=\w)_(?=\w)/g;
const to_html = (markdown) =>
	sanitize_html(
		frappe.markdown(
			markdown.replace(CODE_OR_INNER_UNDERSCORE, (part) => (part === "_" ? "\\_" : part))
		)
	);

function pick(idea) {
	if (!text.value.trim()) return send(idea);
	text.value = `${text.value.trimEnd()}\n${idea}`;
	input_ref.value.focus();
}

async function send(message = text.value) {
	message = message.trim();
	if (!message || cannot_send.value) return;
	const sent = { text: text.value, files: files.value };
	text.value = "";
	files.value = [];
	sending.value = true;
	try {
		await store.draft.flush();
		await chat.send(message, attached.value, sent.files);
	} catch {
		text.value = sent.text || message;
		files.value = sent.files;
		frappe.show_alert({ message: __("Flow could not take the message"), indicator: "red" });
	} finally {
		sending.value = false;
	}
}

function take_files(event, { files: taken }) {
	if (!taken.length) return;
	event.preventDefault();
	add_files([...taken]);
}

async function add_files(added) {
	file_ref.value.value = "";
	for (const file of added) {
		uploading.value++;
		try {
			files.value.push(await chat.attach(file));
		} catch (error) {
			if (error.message) frappe.show_alert({ message: error.message, indicator: "red" });
		} finally {
			uploading.value--;
		}
	}
}

function new_chat() {
	chat.start_new();
	input_ref.value?.focus();
}

watch(
	[busy, approval],
	() => (chat_state.value = approval.value ? "approval" : busy.value ? "working" : ""),
	{ flush: "sync" }
);
watch(
	() => page.value.blocks.map((block) => block.label).join("\n"),
	() => (dropped.value = [])
);
watch(
	[() => turns.value.length, partial, busy, approval],
	() => nextTick(() => log_ref.value?.scrollTo({ top: log_ref.value.scrollHeight })),
	{ flush: "post" }
);
watch(open, (is_open) => is_open && nextTick(() => input_ref.value?.focus()));

onMounted(async () => {
	input_ref.value?.focus();
	const request = first_request.value;
	first_request.value = null;
	try {
		await chat.load(request?.model);
	} catch {
		if (open.value)
			frappe.show_alert({ message: __("Flow could not start"), indicator: "red" });
		close();
		return;
	}
	if (!request) return;
	if (request.file) {
		try {
			files.value.push(await chat.attach_uploaded(request.file));
		} catch {
			text.value = request.message;
			return;
		}
	}
	send(request.message);
});

onUnmounted(() => {
	chat.close();
	chat_state.value = "";
});

defineExpose({ new_chat });
</script>

<style scoped>
.pfb-flow {
	display: flex;
	flex-direction: column;
	flex: 1;
	min-height: 0;
}
.pfb-flow-log {
	flex: 1;
	min-height: 0;
	overflow-y: auto;
	padding: var(--padding-md);
	display: flex;
	flex-direction: column;
	gap: var(--margin-sm);
	font-size: var(--text-sm);
	color: var(--ink-gray-8);
}
.pfb-flow-suggestions {
	display: flex;
	flex-direction: column;
	align-items: flex-start;
	gap: var(--margin-xs);
}
.pfb-flow-empty {
	margin-top: auto;
	font-weight: var(--weight-medium);
}
.pfb-flow-idea {
	height: auto;
	max-width: 100%;
	padding-block: var(--padding-xs);
	white-space: normal;
	text-align: start;
}
.pfb-flow-user {
	align-self: flex-end;
	max-width: 90%;
	padding: var(--padding-sm) var(--padding-md);
	border-radius: var(--border-radius-lg);
	background: var(--surface-gray-2);
}
.pfb-flow-user-text {
	white-space: pre-wrap;
	overflow-wrap: anywhere;
}
.pfb-flow-chips {
	display: flex;
	flex-wrap: wrap;
	gap: var(--margin-xs);
	margin-bottom: var(--margin-xs);
}
.pfb-flow-chips .es-badge {
	max-width: 100%;
	flex-shrink: 1;
}
.pfb-flow-user .es-badge {
	background: var(--surface-base);
}
.pfb-flow-chip-name {
	overflow: hidden;
	text-overflow: ellipsis;
	line-height: normal;
}
.pfb-flow-composer .pfb-flow-chips {
	margin-bottom: var(--margin-sm);
}
.pfb-flow-chip-remove {
	display: inline-flex;
	padding: calc(var(--spacing) * 1.5);
	margin: calc(var(--spacing) * -1.5);
	border: 0;
	background: none;
	color: inherit;
}
.pfb-flow-reply {
	overflow-wrap: anywhere;
}
.pfb-flow-reply :deep(p:last-child),
.pfb-flow-reply :deep(ul:last-child),
.pfb-flow-reply :deep(ol:last-child) {
	margin-bottom: 0;
}
.pfb-flow-reply :deep(ul),
.pfb-flow-reply :deep(ol) {
	padding-inline-start: var(--padding-lg);
}
.pfb-flow-reply :deep(:is(h1, h2, h3, h4, h5, h6)) {
	margin: var(--margin-sm) 0 var(--margin-xs);
	font-size: var(--text-base);
	font-weight: var(--weight-semibold);
}
.pfb-flow-reply :deep(table) {
	display: block;
	overflow-x: auto;
	margin-bottom: var(--margin-sm);
	overflow-wrap: normal;
}
.pfb-flow-reply :deep(:is(th, td)) {
	padding: var(--padding-xs) var(--padding-sm);
	border-bottom: 1px solid var(--outline-gray-1);
}
.pfb-flow-reply :deep(:is(code, pre)) {
	color: var(--ink-gray-8);
	background: var(--surface-gray-2);
	border-radius: var(--border-radius-sm);
}
.pfb-flow-reply :deep(pre) {
	padding: var(--padding-sm);
	overflow-x: auto;
}
.pfb-flow-step,
.pfb-flow-note {
	display: flex;
	align-items: center;
	gap: var(--margin-xs);
	font-size: var(--text-xs);
	color: var(--ink-gray-6);
}
.pfb-flow-step[data-state="failed"],
.pfb-flow-note[data-role="error"] {
	color: var(--ink-red-7);
}
.pfb-flow-approval {
	display: flex;
	flex-direction: column;
	gap: var(--margin-sm);
	padding: var(--padding-sm) var(--padding-md);
	border: 1px solid var(--outline-gray-1);
	border-radius: var(--border-radius-lg);
}
.pfb-flow-approval-title {
	font-weight: var(--weight-medium);
	overflow-wrap: anywhere;
}
.pfb-flow-approval-body {
	max-height: 200px;
	margin: var(--margin-xs) 0 0;
	padding: var(--padding-sm);
	overflow: auto;
	font-size: var(--text-xs);
	color: var(--ink-gray-7);
	background: var(--surface-gray-1);
	border-radius: var(--border-radius-sm);
}
.pfb-flow-approval-actions {
	display: flex;
	justify-content: flex-end;
	gap: var(--margin-xs);
}
.pfb-flow-composer {
	padding: var(--padding-sm) var(--padding-md) var(--padding-md);
	border-top: 1px solid var(--outline-gray-1);
}
.pfb-flow-input {
	resize: none;
	field-sizing: content;
	height: auto;
	min-height: 4em;
	max-height: 12em;
}
.pfb-flow-composer-foot {
	display: flex;
	align-items: center;
	gap: var(--margin-xs);
	margin-top: var(--margin-xs);
}
.pfb-flow-model {
	width: auto;
	max-width: 60%;
}
.pfb-flow-send {
	margin-inline-start: auto;
}
</style>
