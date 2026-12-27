// Shared helpers for the combobox-backed Link and Autocomplete controls.

// .input-with-feedback is what dialogs and MultiSelectDialog bind change to
export function mount_combobox(control, combobox) {
	control.combobox = combobox;
	// the screen-reader name follows the label, which scripts change through set_df_property
	const name = () => control.df.label && __(control.df.label, null, control.df.parent);
	combobox.set_label(name());
	const set_label = control.set_label.bind(control);
	control.set_label = (label) => {
		set_label(label);
		combobox.set_label(name());
	};
	combobox.opts.target = () => control.doc || control.frm?.doc;
	// a press in the control, or in its grid row, counts as a press on the field
	combobox.opts.press_area = () => {
		const wrapper = control.$wrapper && control.$wrapper[0];
		return (wrapper && wrapper.closest(".grid-row")) || wrapper;
	};
	control.$input_area = $(control.input_area);
	combobox.$trigger.prependTo(control.input_area);
	control.$input = $(combobox.input_el).addClass("input-with-feedback");
	control.set_input_attributes();
	control.input = control.$input.get(0);
	control.has_input = true;
	control.bind_change_event();
}

// a rich-text title field arrives as HTML; only text with a closing tag is markup,
// so a plain title such as "a<b" or "1 </ 2" stays whole
export function title_text(title) {
	const text = cstr(title);
	return /<\/[a-z]/i.test(text) ? frappe.utils.html2text(text) : text;
}

// awesomplete's event on the field: a DOM event, so `e.originalEvent.text` and native listeners work
export function fire_selectcomplete(control, option) {
	const event = new CustomEvent("awesomplete-selectcomplete", { bubbles: true });
	if (option) event.text = { label: option.label, value: option.value };
	control.input.dispatchEvent(event);
}

// awesomplete stand-in for desk code and apps; `extra` adds getters
export function awesomplete_shim(control, extra = {}) {
	const combobox = () => control.combobox;
	const opened = { get: () => !!(combobox() && combobox().is_open) };
	return Object.defineProperties(
		{
			open: () => combobox() && combobox().open(),
			close: () => combobox() && combobox().close("owner"),
			evaluate: () => {},
			destroy: () => {},
		},
		{
			opened,
			isOpened: opened,
			ul: { get: () => (combobox() && combobox().list_el) || document.createElement("ul") },
			...extra,
		}
	);
}
