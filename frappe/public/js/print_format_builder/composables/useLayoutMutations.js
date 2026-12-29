import { clone_plain, freshen_field } from "../utils";
import { column_of, fields, fields_outside } from "../layout";

export function useLayoutMutations(layout, selection) {
	const { selected_field, selected_fields, selected_section, selected_sections, set_selection } =
		selection;

	const find_field_column = (df) => column_of(layout.value, df);
	function duplicate_field(df) {
		if (!df || !layout.value) return;
		const col = find_field_column(df);
		if (!col) return;
		const clone = freshen_field(clone_plain(df));
		col.fields.splice(col.fields.indexOf(df) + 1, 0, clone);
		selected_section.value = null;
		selected_field.value = clone;
		return clone;
	}
	function duplicate_section(section) {
		if (!section || !layout.value) return;
		const sections = layout.value.sections;
		const idx = sections.indexOf(section);
		if (idx === -1) return;
		const clone = clone_plain(section);
		delete clone.remove;
		(clone.columns || []).forEach((c) => (c.fields || []).forEach(freshen_field));
		sections.splice(idx + 1, 0, clone);
		selected_field.value = null;
		selected_section.value = clone;
		return clone;
	}
	function duplicate_selection() {
		const [fields, sections] = [selected_fields.value, selected_sections.value];
		const clones = {
			fields: fields_outside(fields, sections).map(duplicate_field).filter(Boolean),
			sections: sections.map(duplicate_section).filter(Boolean),
		};
		if (clones.fields.length || clones.sections.length) set_selection(clones);
	}
	function move_in_array(arr, item, dir) {
		const i = arr.indexOf(item);
		const j = i + dir;
		if (i === -1 || j < 0 || j >= arr.length) return;
		arr.splice(i, 1);
		arr.splice(j, 0, item);
	}
	function move_all_in_array(arr, items, dir) {
		const selected = new Set(items);
		const ordered = items.slice().sort((a, b) => arr.indexOf(a) - arr.indexOf(b));
		const seq = dir > 0 ? ordered.reverse() : ordered;
		for (const item of seq) {
			if (selected.has(arr[arr.indexOf(item) + dir])) continue;
			move_in_array(arr, item, dir);
		}
	}
	function move_selection(dir) {
		const groups = new Map();
		fields_outside(selected_fields.value, selected_sections.value).forEach((df) => {
			const col = find_field_column(df);
			if (!col) return;
			if (!groups.has(col)) groups.set(col, []);
			groups.get(col).push(df);
		});
		groups.forEach((fields, col) => move_all_in_array(col.fields, fields, dir));
		move_all_in_array(layout.value?.sections || [], selected_sections.value, dir);
	}
	// After a bulk drag drops `dragged` (Sortable moved only that one field),
	// pull the rest of the selected group over so they sit contiguously around
	// it, keeping their original document order. `group` is the whole selection
	// in document order, including `dragged`.
	function reflow_dragged_group(dragged, group) {
		if (!dragged || !group || group.length < 2 || !layout.value) return;
		group
			.filter((f) => f !== dragged)
			.forEach((f) => {
				const col = find_field_column(f);
				if (col) col.fields.splice(col.fields.indexOf(f), 1);
			});
		const col = find_field_column(dragged);
		if (!col) return;
		const di = group.indexOf(dragged);
		const before = group.slice(0, di);
		const after = group.slice(di + 1);
		let at = col.fields.indexOf(dragged);
		before.forEach((f, k) => col.fields.splice(at + k, 0, f));
		at = col.fields.indexOf(dragged) + 1;
		after.forEach((f, k) => col.fields.splice(at + k, 0, f));
	}
	function insert_section(data) {
		if (!data || !layout.value) return;
		const clone = clone_plain(data);
		delete clone.remove;
		(clone.columns || []).forEach((c) => (c.fields || []).forEach(freshen_field));
		const sections = layout.value.sections;
		const idx = selected_section.value ? sections.indexOf(selected_section.value) : -1;
		if (idx !== -1) sections.splice(idx + 1, 0, clone);
		else sections.push(clone);
		selected_field.value = null;
		selected_section.value = clone;
		return clone;
	}
	function insert_field(data) {
		if (!data || !layout.value) return;
		const clone = freshen_field(clone_plain(data));
		const col = selected_field.value && find_field_column(selected_field.value);
		if (col) {
			col.fields.splice(col.fields.indexOf(selected_field.value) + 1, 0, clone);
		} else {
			const sections = layout.value.sections || [];
			const target = selected_section.value || sections[sections.length - 1];
			const first_col = target?.columns?.[0];
			if (!first_col) return;
			first_col.fields.push(clone);
		}
		selected_section.value = null;
		selected_field.value = clone;
		return clone;
	}
	function set_page_break(section) {
		if (!section) {
			frappe.show_alert(
				{ message: __("Page break must follow a section"), indicator: "orange" },
				3
			);
			return;
		}
		section.page_break = true;
		set_selection({ sections: [section] });
	}
	function remove_section(section) {
		const idx = layout.value.sections.indexOf(section);
		if (idx === -1) return;
		layout.value.sections.splice(idx, 1);
		if (selected_section.value === section) {
			selected_section.value = null;
		}
		if (selected_field.value && [...fields(section)].includes(selected_field.value)) {
			selected_field.value = null;
		}
	}

	return {
		duplicate_field,
		duplicate_section,
		duplicate_selection,
		move_selection,
		reflow_dragged_group,
		insert_section,
		insert_field,
		set_page_break,
		remove_section,
	};
}
