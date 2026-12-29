import { computed, nextTick, ref } from "vue";
import { clone_plain, read_json, serialize_layout } from "../utils";
import { add_default_columns } from "./edits";
import { list_blocks } from "./blocks";
import { block_ideas, format_ideas } from "./ideas";
import { call_until_answered } from "./retry";

const LOAD_TIMEOUT = 60_000;
const SETTINGS = [
	"font",
	"font_size",
	"page_number",
	"show_label_colon",
	"margin_top",
	"margin_bottom",
	"margin_left",
	"margin_right",
	"label_color",
	"value_color",
	"css",
	"pdf_generator",
	"pdf_standard",
];

const can_chat = () => frappe.flow.is_enabled() && frappe.model.can_create("Flow Session");

const NEW_FORMAT =
	" It was just created and shows only the default list of fields, which nobody chose. Design the whole layout now with one edit that replaces it: pick the fields a reader of this document needs and leave out the rest. Do not ask which ones; the user will say what to change after they see it.";

export const EDIT_METHOD = "frappe.printing.doctype.print_format.print_format.edit_draft";
const HOW_TO_CHANGE = `Load the print-formats skill and the files it names. Then call call_api with method ${EDIT_METHOD} and args {"name": the print format, "edits": [...]}. It changes the draft that the Print Format Editor shows: the user can undo it there, and nothing prints differently until they click Save & Apply. Never change the Print Format record another way while it is open.
Don't ask before you call it; ask only for a fact you need and cannot find, or when the request could mean very different things. A block quoted in the message, such as "Customer Name (Section 2, column 1, block 2)", is the only one to change: leave every other block and all settings as they are.
The user does not know tools, methods or field names: talk about the page they see, and use the labels on it.
The edits run in order, and either all of them apply or none. Each is one of:
- {"path": "layout.sections.0.columns.1.fields.2.font_size", "value": 14}: set a key
- {"path": "layout.sections.2", "remove": true}: remove a key or a list item
- {"path": "layout.sections.1.columns.0.fields.0", "insert": {...}}: put an item before that place
- {"path": "layout", "value": {...}}: replace the whole layout, for a new design
- {"path": "margin_top", "value": 10}: change a setting`;

export function useFlow({
	name,
	print_format,
	meta,
	layout,
	needs_setup,
	dirty,
	has_draft,
	preview_doc,
	preview_doc_name,
	selection,
	adopt_layout,
	load_letterhead,
	clear_selection,
	after_autosave,
}) {
	const open = ref(false);
	const ready = ref(can_chat());
	const first_request = ref(null);
	const is_new = ref(false);
	const chat_key = `pfb:flow_chat:${name}`;
	const chat_state = ref("");
	const adopting = ref(0);
	const editing_off = computed(() => {
		if (chat_state.value === "approval")
			return __("Flow is waiting for your answer. Editing is off until then.");
		if (chat_state.value || adopting.value)
			return __("Flow is working. Editing is off until it is done.");
		return "";
	});

	const selected = computed(() => {
		const nodes = [...selection.selected_sections.value, ...selection.selected_fields.value];
		return nodes.length
			? list_blocks(layout.value, meta.value.name).filter(({ node }) => nodes.includes(node))
			: [];
	});

	const page = computed(() => ({
		name: print_format.value.name,
		context: `Print format ${
			print_format.value.name
		}, open in the Print Format Editor. Call read_screen before you change it.${
			is_new.value ? NEW_FORMAT : ""
		}`,
		blocks: selected.value.map(({ node, name, label }) => ({
			name,
			label,
			ideas: block_ideas(node, layout.value),
		})),
		ideas: format_ideas({
			meta: meta.value,
			layout: layout.value,
			print_format: print_format.value,
			preview_doc: preview_doc.value,
		}),
		read,
		adopt_draft,
		adopt_missed_draft,
	}));

	function read() {
		return {
			name: print_format.value.name,
			doc_type: print_format.value.doc_type,
			preview_document: preview_doc_name.value,
			selected: selected.value.map(({ label }) => label),
			blocks: Object.fromEntries(
				list_blocks(layout.value, meta.value.name).map(({ path, label }) => [path, label])
			),
			settings: Object.fromEntries(
				SETTINGS.map((key) => [key, print_format.value[key] ?? null])
			),
			layout: serialize_layout(clone_plain(layout.value)),
			to_change_it: HOW_TO_CHANGE,
		};
	}

	let last_adoption = Promise.resolve();
	function adopt_draft() {
		adopting.value++;
		last_adoption = last_adoption
			.then(load_draft)
			.catch(() =>
				frappe.show_alert({
					message: __("Flow's change could not be shown. Refresh the page to see it."),
					indicator: "red",
				})
			)
			.finally(() => adopting.value--);
		return last_adoption;
	}

	async function adopt_missed_draft() {
		const { modified } = await fetch_draft();
		await after_autosave();
		if (modified > print_format.value.modified) await adopt_draft();
	}

	function fetch_draft() {
		const request = {
			method: "frappe.client.get_value",
			type: "GET",
			args: {
				doctype: "Print Format",
				filters: print_format.value.name,
				fieldname: ["draft_data", "modified"],
			},
		};
		const give_up_at = Date.now() + LOAD_TIMEOUT;
		return call_until_answered(request, () => Date.now() < give_up_at);
	}

	async function load_draft() {
		const { draft_data, modified } = await fetch_draft();
		const { format_data, ...settings } = JSON.parse(draft_data);
		const new_layout = JSON.parse(format_data);
		add_default_columns(new_layout, meta.value);
		Object.assign(print_format.value, settings, { modified });
		adopt_layout(new_layout);
		clear_selection();
		needs_setup.value = false;
		has_draft.value = true;
		is_new.value = false;
		await load_letterhead();
		await nextTick();
		dirty.value = false;
	}

	function unless_working(action) {
		return (...args) => {
			if (!editing_off.value) return action(...args);
			frappe.show_alert({ message: editing_off.value, indicator: "orange" });
			return Promise.resolve();
		};
	}

	async function show() {
		open.value = true;
		if (frappe.flow.is_enabled()) return;
		frappe.boot.flow_enabled = await frappe.xcall("frappe.flow.api.is_enabled", {}, "GET");
		ready.value = can_chat();
	}
	function toggle() {
		return open.value ? close() : show();
	}
	function close() {
		open.value = false;
	}
	function start(request) {
		first_request.value = request;
		is_new.value = true;
		show();
	}

	return {
		open,
		ready,
		page,
		first_request,
		chat_key,
		has_chat: () => ready.value && Boolean(read_json(chat_key)),
		chat_state,
		editing_off,
		unless_working,
		toggle,
		close,
		start,
	};
}
