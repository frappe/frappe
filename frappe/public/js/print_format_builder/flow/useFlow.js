import { computed, nextTick, ref } from "vue";
import { clone_plain, serialize_layout } from "../utils";
import { add_default_columns, apply_edits, unknown_fields } from "./edits";
import { list_blocks } from "./blocks";
import { block_ideas, format_ideas } from "./ideas";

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

const EDIT_TOOL = "page_edit_print_format";
const EDIT_TOOL_DESCRIPTION = `Change the print format open in the Print Format Editor beside this chat. The page shows it at once and the user can undo it; nothing prints differently until they click Save & Apply. Never update the Print Format record itself while it is open there.
Before the first call, load the print-formats skill and the files it names, and call read_screen: it gives the layout, the settings and the path of every block.
Don't ask for approval before you call this; ask only for a fact you need and cannot find, or when the request could mean very different things. A block quoted in the message, such as "Customer Name (Section 2, column 1, block 2)", is the only one to change: leave every other block and all settings as they are.
\`print_format\` is its name. \`edits\` run in order, and either all of them apply or none. Each is one of:
- {"path": "layout.sections.0.columns.1.fields.2.font_size", "value": 14}: set a key
- {"path": "layout.sections.2", "remove": true}: remove a key or a list item
- {"path": "layout.sections.1.columns.0.fields.0", "insert": {...}}: put an item before that place
- {"path": "layout", "value": {...}}: replace the whole layout, for a new design
- {"path": "margin_top", "value": 10}: change a setting`;
const EDIT_TOOL_PARAMETERS = {
	type: "object",
	properties: {
		print_format: { type: "string" },
		edits: { type: "array", items: { type: "object" } },
	},
	required: ["print_format", "edits"],
};
const OTHER_PAGE_DELAY = 1500;

export function useFlow({
	print_format,
	meta,
	layout,
	needs_setup,
	viewing_version,
	preview_doc,
	preview_doc_name,
	selection,
	save_format,
	adopt_layout,
	load_letterhead,
	clear_selection,
}) {
	const open = ref(false);
	const first_message = ref("");

	const selected = computed(() => {
		const nodes = [...selection.selected_sections.value, ...selection.selected_fields.value];
		return nodes.length
			? list_blocks(layout.value, meta.value.name).filter(({ node }) => nodes.includes(node))
			: [];
	});

	const page = computed(() => ({
		context: __("Print format {0}, open in the Print Format Editor", [
			print_format.value.name,
		]),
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
		tools,
	}));

	function snapshot() {
		const settings = Object.fromEntries(
			SETTINGS.map((key) => [key, print_format.value[key] ?? null])
		);
		return { ...settings, layout: serialize_layout(clone_plain(layout.value)) };
	}

	function read() {
		const { layout: saved_layout, ...settings } = snapshot();
		return {
			name: print_format.value.name,
			doc_type: print_format.value.doc_type,
			preview_document: preview_doc_name.value,
			selected: selected.value.map(({ label }) => label),
			blocks: Object.fromEntries(
				list_blocks(layout.value, meta.value.name).map(({ path, label }) => [path, label])
			),
			settings,
			layout: saved_layout,
			to_change_it: `Load the print-formats skill and the files it names, then call ${EDIT_TOOL}.`,
		};
	}

	async function edit({ print_format: name, edits }) {
		if (name !== print_format.value.name) {
			await new Promise((resolve) => setTimeout(resolve, OTHER_PAGE_DELAY));
			throw new Error(`${name} is not open in the Print Format Editor.`);
		}
		if (viewing_version.value) {
			throw new Error(
				"The user is looking at an old version, where nothing can be changed."
			);
		}
		let changed;
		await save_format(() => {
			changed = apply_edits(snapshot(), edits);
			add_default_columns(changed.layout, meta.value);
			const { layout: new_layout, ...settings } = changed;
			return { ...settings, format_data: JSON.stringify(new_layout) };
		});
		const { layout: new_layout, ...settings } = changed;
		Object.assign(print_format.value, settings);
		adopt_layout(new_layout);
		clear_selection();
		needs_setup.value = false;
		load_letterhead();
		await nextTick();

		const reply = {
			changed: true,
			blocks: Object.fromEntries(
				list_blocks(layout.value, meta.value.name).map(({ path, label }) => [path, label])
			),
		};
		const unknown = unknown_fields(new_layout, meta.value);
		if (unknown.length) reply.unknown_fields = unknown;
		return reply;
	}

	const tools = [
		{
			name: EDIT_TOOL,
			description: EDIT_TOOL_DESCRIPTION,
			parameters: EDIT_TOOL_PARAMETERS,
			icon: "lucide-printer",
			label: __("Changing the print format"),
			done: __("Changed the print format"),
			run: edit,
		},
	];

	function toggle() {
		open.value = !open.value;
	}
	function close() {
		open.value = false;
	}
	function start(message) {
		first_message.value = message;
		open.value = true;
	}

	return { open, page, first_message, toggle, close, start };
}
