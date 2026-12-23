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
			to_change_it:
				"Load the print-formats skill and the files it names, then call edit_print_format.",
		};
	}

	async function edit(edits) {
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

	return { open, page, first_message, read, edit, toggle, close, start };
}
