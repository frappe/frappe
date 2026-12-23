import { ref } from "vue";

const api = (method, args) => frappe.xcall(`frappe.flow.api.${method}`, args);

const APPENDED = [
	/\n<today>[^\n]*<\/today>$/,
	/\n<memory>\n[\s\S]*?\n<\/memory>$/,
	/\n[^\n]*\n<excerpts>\n[\s\S]*?\n<\/excerpts>/,
	/\n<file name="[^"]*"[^>]*>\n[\s\S]*?\n<\/file>/g,
];
const QUOTE = /\n\n((?:> [^\n]*\n?)+)$/;
const STEP_LABELS = {
	page_edit_print_format: [__("Changing the print format"), __("Changed the print format")],
	read_screen: [__("Reading the print format"), __("Read the print format")],
	load_skill: [__("Reading the print format guide"), __("Read the print format guide")],
};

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
		files: parts.filter((part) => part.type !== "text").length,
	};
}

export function useChat({ page, stored_session, on_session }) {
	const session = ref(null);
	const turns = ref([]);
	const partial = ref("");
	const running = ref(false);
	const status = ref("");
	const replies = ref([]);
	const approval = ref(null);
	const models = ref([]);
	const model = ref(null);
	const starting = ref(false);

	const socket = frappe.realtime.socket;
	const steps = new Map();
	let cursor = 0;
	let catching_up = null;

	function reset() {
		turns.value = [];
		steps.clear();
		partial.value = "";
		status.value = "";
		running.value = false;
		replies.value = [];
		approval.value = null;
		cursor = 0;
	}

	function add_step(call) {
		const [doing, done] = STEP_LABELS[call.name] || [];
		const step = {
			role: "step",
			doing: doing || __("Working"),
			done: done || frappe.unscrub(call.name),
			state: "running",
		};
		turns.value.push(step);
		return turns.value[turns.value.length - 1];
	}

	function apply(event) {
		if (typeof event.seq === "number") {
			if (event.seq <= cursor) return;
			cursor = event.seq;
		}
		switch (event.type) {
			case "run_started":
				running.value = true;
				status.value = __("Working");
				partial.value = "";
				replies.value = [];
				approval.value = null;
				break;
			case "user_message":
				turns.value.push(user_turn(event.content));
				break;
			case "assistant_message":
				partial.value = "";
				for (const block of event.content || []) {
					if (block.type === "text" && block.text.trim()) {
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
				if (approval.value) {
					const calls = approval.value.calls.filter(
						(call) => call.id !== event.tool_call_id
					);
					approval.value = calls.length ? { ...approval.value, calls } : null;
				}
				break;
			}
			case "approval_required":
				approval.value = { seq: event.seq, calls: event.calls };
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
				const data = await api("entries", {
					session: id,
					since: cursor,
					path: cursor ? "all" : "active",
				});
				if (id !== session.value) return;
				const rows = (data.entries || []).sort((a, b) => a.seq - b.seq);
				rows.forEach(apply);
				partial.value = "";
				(data.preview || []).forEach(apply);
				running.value = Boolean(data.running);
			} finally {
				catching_up = null;
			}
		})();
		return catching_up;
	}

	function subscribe() {
		return new Promise((resolve) => {
			socket.emit("flow:subscribe", session.value, (ack) => resolve(ack?.subscribed));
		});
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
	const on_page_tool = (message) =>
		answer(message, () => {
			const tool = page.value.tools.find((tool) => tool.name === message.tool);
			if (!tool) throw new Error(`${message.tool} is not a tool of this page.`);
			return tool.run(message.args ?? {});
		});
	const on_connect = () => session.value && subscribe().then(catch_up);
	const on_resync = (notice) => notice?.session === session.value && catch_up();

	socket.on("flow:event", on_event);
	socket.on("flow:resync", on_resync);
	socket.on("flow:resubscribe", on_resync);
	socket.on("flow:read_screen", on_read_screen);
	socket.on("flow:page_tool", on_page_tool);
	socket.on("connect", on_connect);

	async function open(id) {
		leave();
		reset();
		session.value = id;
		on_session(id);
		if (!id) return;
		try {
			await subscribe();
			await catch_up();
		} catch {
			session.value = null;
			on_session(null);
		}
	}

	function leave() {
		if (session.value) socket.emit("flow:unsubscribe", session.value);
	}

	async function load() {
		const boot = await api("boot");
		models.value = boot.models;
		model.value = boot.default_model;
		if (stored_session) await open(stored_session);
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
				await subscribe();
			}
			await api("run", {
				session: session.value,
				message: `${text}\n\n${quote}`,
				attachments: files.map((file) => file.id),
				page_tools: page.value.tools.map(({ name, description, parameters }) => ({
					name,
					description,
					parameters,
				})),
			});
			replies.value = [];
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
		const uploaded = (await response.json()).message;
		const staged = await api("attach_file", { file: uploaded.name, model: model.value });
		return { id: staged.file, name: staged.file_name };
	}

	async function set_model(name) {
		model.value = name;
		if (session.value) await api("set_model", { session: session.value, model: name });
	}

	const stop = () => api("abort", { session: session.value });

	function decide(decision) {
		const { seq, calls } = approval.value;
		approval.value = null;
		return api("resume", {
			session: session.value,
			answers: Object.fromEntries(calls.map((call) => [call.id, decision])),
			approval_seq: seq,
		});
	}

	function close() {
		leave();
		socket.off("flow:event", on_event);
		socket.off("flow:resync", on_resync);
		socket.off("flow:resubscribe", on_resync);
		socket.off("flow:read_screen", on_read_screen);
		socket.off("flow:page_tool", on_page_tool);
		socket.off("connect", on_connect);
	}

	return {
		session,
		turns,
		partial,
		running,
		starting,
		status,
		replies,
		approval,
		models,
		model,
		load,
		open,
		send,
		attach,
		set_model,
		stop,
		decide,
		close,
	};
}
