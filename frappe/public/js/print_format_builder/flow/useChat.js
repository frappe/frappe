import { computed, ref } from "vue";
import { call_until_answered } from "./retry";
import { EDIT_METHOD } from "./useFlow";

const api = async (method, args, opts) =>
	(await frappe.call({ method: `frappe.flow.api.${method}`, args, ...opts })).message;

const APPENDED = [
	/\n<today>[^\n]*<\/today>$/,
	/\n<memory>\n[\s\S]*?\n<\/memory>$/,
	/\n[^\n]*\n<excerpts>\n[\s\S]*?\n<\/excerpts>/,
	/\n<file name="[^"]*"[^>]*>\n[\s\S]*?\n<\/file>/g,
];
const QUOTE = /\n\n((?:> [^\n]*\n?)+)$/;
const STEP_LABELS = {
	read_screen: [
		__("Reading the print format"),
		__("Read the print format"),
		__("Could not read the print format"),
	],
	load_skill: [
		__("Reading the print format guide"),
		__("Read the print format guide"),
		__("Could not read the print format guide"),
	],
	describe: [
		__("Checking the fields"),
		__("Checked the fields"),
		__("Could not check the fields"),
	],
	read_records: [
		__("Reading records"),
		__("Read some records"),
		__("Could not read the records"),
	],
};
const EDIT_LABELS = [
	__("Changing the print format"),
	__("Changed the print format"),
	__("Could not change the print format"),
];
const OTHER_LABELS = [__("Working"), __("Finished a step"), __("A step did not work")];
const SUBSCRIBE_TIMEOUT = 15_000;
const SHOWN_FROM_SUBAGENT = ["assistant_message", "tool_result", "approval_required"];

function user_turn(content) {
	const parts = Array.isArray(content) ? content : [{ type: "text", text: content }];
	let text = parts
		.filter((part) => part.type === "text")
		.map((part) => part.text)
		.join("\n");
	for (const pattern of APPENDED) text = text.replace(pattern, "");
	const quoted = text.match(QUOTE);
	return {
		role: "user",
		text: quoted ? text.slice(0, quoted.index) : text,
		blocks: quoted
			? quoted[1]
					.trim()
					.split("\n")
					.slice(1)
					.map((line) => line.slice(2))
			: [],
		files: parts.filter((part) => part.type !== "text").map((part) => part.name),
	};
}

export function useChat({ page, stored_session, on_session }) {
	const session = ref(null);
	const turns = ref([]);
	const partial = ref("");
	const running = ref(false);
	const status = ref("");
	const replies = ref([]);
	const approvals = ref([]);
	const approval = computed(() => approvals.value[0] || null);
	const models = ref([]);
	const model = ref(null);
	const starting = ref(false);
	const switching_model = ref(false);

	const socket = frappe.realtime.socket;
	const steps = new Map();
	let cursor = 0;
	let catching_up = null;
	let replaying = false;

	function reset() {
		turns.value = [];
		steps.clear();
		partial.value = "";
		status.value = "";
		running.value = false;
		replies.value = [];
		approvals.value = [];
		cursor = 0;
		catching_up = null;
	}

	function add_step(call) {
		const edits = call.name === "call_api" && call.arguments?.method === EDIT_METHOD;
		const [doing, done, failed] = edits ? EDIT_LABELS : STEP_LABELS[call.name] || OTHER_LABELS;
		const step = {
			role: "step",
			running: doing,
			done,
			failed,
			state: "running",
			edits,
		};
		turns.value.push(step);
		return turns.value[turns.value.length - 1];
	}

	function apply(event) {
		if (typeof event.seq === "number") {
			if (event.seq <= cursor) return;
			cursor = event.seq;
		}
		if (event.subagent_id && !SHOWN_FROM_SUBAGENT.includes(event.type)) return;
		switch (event.type) {
			case "run_started":
				running.value = true;
				status.value = __("Working");
				partial.value = "";
				replies.value = [];
				approvals.value = [];
				break;
			case "user_message":
				turns.value.push(user_turn(event.content));
				break;
			case "assistant_message":
				partial.value = "";
				for (const block of event.content || []) {
					if (block.type === "text" && block.text.trim() && !event.subagent_id) {
						turns.value.push({ role: "flow", text: block.text });
						status.value = "";
					} else if (block.type === "tool_call") {
						steps.set(block.id, add_step(block));
						status.value = __("Working");
					}
				}
				break;
			case "tool_result": {
				const step = steps.get(event.tool_call_id);
				if (step) step.state = event.is_error ? "failed" : "done";
				if (step?.edits && !event.is_error && !replaying) page.value.adopt_draft();
				approvals.value = approvals.value
					.map((asked) => ({
						...asked,
						calls: asked.calls.filter((call) => call.id !== event.tool_call_id),
					}))
					.filter((asked) => asked.calls.length);
				break;
			}
			case "approval_required":
				approvals.value.push({ seq: event.seq, calls: event.calls });
				break;
			case "replies_suggested":
				replies.value = event.replies || [];
				break;
			case "run_error":
				turns.value.push({ role: "error", text: event.message });
				break;
			case "run_ended":
				running.value = false;
				status.value = "";
				partial.value = "";
				for (const step of steps.values()) {
					if (step.state === "running" && event.reason !== "paused")
						step.state = "failed";
				}
				if (event.reason === "aborted")
					turns.value.push({ role: "note", text: __("Stopped") });
				break;
			case "preview_replay_started":
				partial.value = "";
				break;
			case "text_delta":
				partial.value += event.text;
				status.value = "";
				break;
			case "thinking_delta":
				status.value = __("Thinking");
				break;
			case "tool_call_started":
			case "tool_call_display_ready":
				status.value = __("Working");
				break;
		}
	}

	function catch_up() {
		catching_up ??= (async () => {
			const id = session.value;
			try {
				const data = await call_until_answered(
					{
						method: "frappe.flow.api.entries",
						args: { session: id, since: cursor, path: cursor ? "all" : "active" },
					},
					() => id === session.value
				);
				if (id !== session.value) return;
				const rows = (data.entries || []).sort((a, b) => a.seq - b.seq);
				replaying = !cursor;
				rows.forEach(apply);
				if (
					replaying &&
					[...steps.values()].some((step) => step.edits && step.state === "done")
				)
					page.value.adopt_missed_draft().catch(() => {});
				replaying = false;
				partial.value = "";
				(data.preview || []).forEach(apply);
				if (!data.running && data.latest_seq >= cursor) running.value = false;
			} catch (error) {
				if (id === session.value) running.value = false;
				throw error;
			} finally {
				if (id === session.value) catching_up = null;
			}
		})();
		return catching_up;
	}

	async function subscribe() {
		const ack = await socket
			.timeout(SUBSCRIBE_TIMEOUT)
			.emitWithAck("flow:subscribe", session.value);
		if (!ack?.subscribed) throw new Error("Live updates are unavailable for this chat");
	}

	async function join() {
		const id = session.value;
		await catch_up();
		if (id !== session.value) return;
		await subscribe();
		if (id === session.value) await catch_up();
	}

	async function on_event(event) {
		if (event?.session_id !== session.value) return;
		if (typeof event.seq === "number" && event.seq > cursor + 1) await catch_up();
		apply(event);
	}

	async function answer(message, answer_with) {
		if (!message?.token || message.session !== session.value) return;
		const result = { session: message.session, token: message.token };
		try {
			result.screen = await answer_with();
		} catch (error) {
			result.error = `The Print Format Editor could not answer: ${error?.message ?? error}`;
		}
		api("screen_result", result).catch(() => {});
	}

	const on_read_screen = (message) =>
		answer(message, () => ({
			url: location.pathname,
			title: document.title,
			page: page.value.read(),
		}));
	const on_connect = () => session.value && join().catch(() => {});
	const on_resync = (notice) => notice?.session === session.value && catch_up();

	socket.on("flow:event", on_event);
	socket.on("flow:resync", on_resync);
	socket.on("flow:resubscribe", on_resync);
	socket.on("flow:read_screen", on_read_screen);
	socket.on("connect", on_connect);

	async function open(id) {
		leave();
		reset();
		session.value = id;
		on_session(id);
		if (!id) return;
		try {
			await join();
		} catch (error) {
			if (![403, 404].includes(error.status)) return;
			session.value = null;
			on_session(null);
		}
	}

	function start_new() {
		if (approval.value)
			api("cancel_pending", { session: session.value }, { silent: true }).catch(() => {});
		return open(null);
	}

	function leave() {
		if (session.value) socket.emit("flow:unsubscribe", session.value);
	}

	async function load(chosen_model) {
		const boot = await api("boot");
		models.value = boot.models;
		model.value = chosen_model || boot.default_model;
		if (!stored_session) return;
		api("session", { session: stored_session }, { silent: true })
			.then((opened) => {
				if (session.value === stored_session) model.value = opened.model || model.value;
			})
			.catch(() => {});
		await open(stored_session);
	}

	async function send(text, blocks = [], files = []) {
		const quote = [page.value.context, ...blocks.map((block) => block.label)]
			.map((line) => `> ${line}`)
			.join("\n");
		starting.value = true;
		try {
			if (!session.value) {
				const created = await api("create_session", { model: model.value });
				session.value = created.name;
				on_session(created.name);
			}
			await subscribe();
			running.value = true;
			await api("run", {
				session: session.value,
				message: `${text}\n\n${quote}`,
				attachments: files.map((file) => file.id),
			});
			replies.value = [];
		} catch (error) {
			running.value = false;
			throw error;
		} finally {
			starting.value = false;
		}
	}

	async function attach(file) {
		const body = new FormData();
		body.append("file", file, file.name);
		body.append("is_private", 1);
		const response = await fetch("/api/method/upload_file", {
			method: "POST",
			headers: { "X-Frappe-CSRF-Token": frappe.csrf_token },
			body,
		});
		if (!response.ok) throw new Error(__("The file could not be uploaded"));
		return attach_uploaded((await response.json()).message.name);
	}

	async function attach_uploaded(name) {
		try {
			const staged = await api("attach_file", { file: name, model: model.value });
			return { id: staged.file, name: staged.file_name };
		} catch (error) {
			discard_file(name);
			throw error;
		}
	}

	function discard_file(id) {
		api("cleanup_attachments", { attachments: [id] }, { silent: true }).catch(() => {});
	}

	async function set_model(name) {
		const previous = model.value;
		model.value = name;
		if (!session.value) return;
		switching_model.value = true;
		try {
			await api("set_model", { session: session.value, model: name });
		} catch {
			model.value = previous;
		} finally {
			switching_model.value = false;
		}
	}

	async function stop() {
		await api("abort", { session: session.value });
		await catch_up();
	}

	async function decide(decision) {
		const asked = approvals.value.shift();
		running.value = true;
		try {
			await api("resume", {
				session: session.value,
				answers: Object.fromEntries(asked.calls.map((call) => [call.id, decision])),
				approval_seq: asked.seq,
			});
		} catch {
			running.value = false;
			approvals.value.unshift(asked);
		}
	}

	function close() {
		leave();
		session.value = null;
		socket.off("flow:event", on_event);
		socket.off("flow:resync", on_resync);
		socket.off("flow:resubscribe", on_resync);
		socket.off("flow:read_screen", on_read_screen);
		socket.off("connect", on_connect);
	}

	return {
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
		load,
		start_new,
		send,
		attach,
		attach_uploaded,
		discard_file,
		set_model,
		stop,
		decide,
		close,
	};
}
