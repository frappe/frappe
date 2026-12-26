function paste_option(store) {
	return {
		label: __("Paste"),
		icon: "clipboard-paste",
		condition: () => !!store.clipboard.value,
		onclick: () => store.paste_clipboard(),
	};
}

function delete_group(label, onclick, condition) {
	return {
		group: "",
		hide_label: true,
		options: [{ label, icon: "trash", theme: "red", condition, onclick }],
	};
}

export function field_menu_options(store, df, { paste = true } = {}) {
	const bulk = store.is_multi_select.value;
	return [
		{
			label: __("Copy"),
			icon: "copy",
			onclick: () => (bulk ? store.copy_selection() : store.copy_field(df)),
		},
		{
			label: __("Duplicate"),
			icon: "copy-plus",
			onclick: () => (bulk ? store.duplicate_selection() : store.duplicate_field(df)),
		},
		{
			label: __("Save as snippet"),
			icon: "bookmark-plus",
			condition: () => !bulk,
			onclick: () => store.prompt_snippet(df, "Field"),
		},
		...(paste ? [paste_option(store)] : []),
		delete_group(__("Delete"), () =>
			bulk ? store.remove_selection() : store.remove_field(df)
		),
	];
}

export function section_menu_options(store, section, { paste = true, condition } = {}) {
	const bulk = store.is_multi_select.value;
	return [
		{
			label: __("Copy"),
			icon: "copy",
			condition,
			onclick: () => (bulk ? store.copy_selection() : store.copy_section(section)),
		},
		{
			label: __("Duplicate"),
			icon: "copy-plus",
			condition,
			onclick: () => (bulk ? store.duplicate_selection() : store.duplicate_section(section)),
		},
		{
			label: __("Save as snippet"),
			icon: "bookmark-plus",
			condition: () => !bulk && (!condition || condition()),
			onclick: () => store.prompt_snippet(section, "Section"),
		},
		...(paste ? [paste_option(store)] : []),
		delete_group(
			__("Delete"),
			() => (bulk ? store.remove_selection() : store.remove_section(section)),
			condition
		),
	];
}
