// Table MultiSelect, MultiSelectPills and MultiSelect using frappe.ui.MultiCombobox,
// used when the System Settings toggle is on.

import { mount_combobox, title_text, fire_selectcomplete } from "./combobox_control.js";
import { is_thenable } from "../../ui/components/utils.js";

const classic_table = frappe.ui.form.ControlTableMultiSelect.prototype;

function is_title_doctype(doctype) {
	return (frappe.boot?.link_title_doctypes || []).includes(doctype);
}

function load_missing_titles(doctype, values, redraw) {
	if (!is_title_doctype(doctype)) return;
	const missing = values.filter((v) => !frappe.utils.get_link_title(doctype, v));
	if (!missing.length) return;
	Promise.all(missing.map((v) => frappe.utils.fetch_link_title(doctype, v))).then(redraw);
}

// a new value picked from the list has its label and avatar: keep it, so it isn't looked up again
function keep_picked_rows(control, before, values, in_list) {
	control.asked_picked ||= new Set();
	control.picked_rows ||= new Map();
	for (const value of values) {
		const option = control.combobox.picked.get(value);
		if (before.includes(value) || !option || !in_list(value)) continue;
		control.asked_picked.add(value);
		control.picked_rows.set(value, option);
	}
}

function add_free_text(control, query) {
	for (const value of control.free_values(query)) control.combobox.add_value(value);
}

// values already picked show even if the field's filters would leave them out now;
// a query method may need its filters, so it gets them with the names
function with_names(args, doctype, names) {
	if (!args.query) return { name: ["in", names] };
	const filters = args.filters;
	if (Array.isArray(filters)) return [...filters, [doctype, "name", "in", names]];
	if (!filters || typeof filters === "object") return { ...filters, name: ["in", names] };
}

// click away or Tab adds the typed text, as the classic controls did on blur
function add_typed_text(control, reason, free_text) {
	const cb = control.combobox;
	const query = cb.query;
	if (!query || ["escape", "select", "disabled", "hidden"].includes(reason)) return;
	const match = cb.match_option(query);
	if (match) cb.add_value(match);
	else if (free_text) add_free_text(control, query);
	// rows not loaded yet (a paste, then Tab): look the text up, as the Link field does
	else if (cb.rows_pending) return look_up_typed_text(control, query);
}

function look_up_typed_text(control, query) {
	const cb = control.combobox;
	const lookup = (control.typed_lookup = {});
	const values_at_close = JSON.stringify(cb.get_value());
	const doc_at_close = control.frm?.doc;
	// false only when outdated: a waiting Ctrl+S is then not sent
	return Promise.resolve(control.fetch_options(query))
		.then((result) => {
			// a newer lookup, a change to the field (Clear all, a pick) or another document wins
			if (control.typed_lookup !== lookup || control.frm?.doc !== doc_at_close) return false;
			if (JSON.stringify(cb.get_value()) !== values_at_close) return false;
			const rows = Array.isArray(result) ? result : result.rows;
			const found = frappe.ui.Combobox.match_in(rows, query);
			if (found && cb.trigger_el.isConnected) cb.add_value(found);
		})
		.catch(() => {});
}

// ---- Table MultiSelect: child rows, searched like a Link field ----

frappe.ui.form.ControlTableMultiSelectCombobox = class ControlTableMultiSelectCombobox extends (
	frappe.ui.form.ControlLinkCombobox
) {
	static horizontal = false;

	make() {
		super.make();
		if (this.get_link_field()?.ignore_user_permissions) {
			this.df.ignore_user_permissions = true;
		}
	}

	make_input() {
		if (this.$input) return;
		this.rows = this._get_rows() || [];
		const combobox = new frappe.ui.MultiCombobox({
			open_on_focus: true,
			arrow_keys_open: !this.grid_row,
			// a grid cell is narrow: the pills that don't fit show as +N
			short_count: !!this.grid_row,
			// a filter shows the values as text, as the classic MultiSelect did
			as_text: !!this.df.is_filter,
			filterable: false, // search_link does the filtering
			options: (query, { start }) => this.fetch_options(query, start),
			filters: () => this.get_filter_chips(),
			loading_shape: () => this.loading_shape(),
			pill_href: (value) => this.pill_href(value),
			pill_avatar: () => this.pill_avatars(),
			before_open: () => this.before_open(),
			on_open: () => (this.autocomplete_open = true),
			// Ctrl+S waits for the typed text lookup and the picks still being saved
			on_close: (reason) => {
				this.autocomplete_open = false;
				const lookup = add_typed_text(this, reason, false);
				if (lookup)
					return lookup.then((done) => (done === false ? false : this.sync_chain));
				return this.sync_pending ? this.sync_chain : undefined;
			},
			on_change: (values) => {
				keep_picked_rows(this, this.row_values(this._get_rows()), values, (v) =>
					this.combobox.rows.some((row) => row.option?.value === v)
				);
				this.sync_model();
				return this.sync_chain;
			},
		});
		mount_combobox(this, combobox);
		this.$input.attr("data-target", this.get_options());
	}

	// the rows model is the classic control's; only the input is new
	get_link_field() {
		return classic_table.get_link_field.call(this);
	}

	get_options() {
		return classic_table.get_options.call(this);
	}

	_get_rows() {
		return classic_table._get_rows.call(this);
	}

	_update_rows(rows) {
		return classic_table._update_rows.call(this, rows);
	}

	parse(value) {
		return classic_table.parse.call(this, value);
	}

	validate(value) {
		return classic_table.validate.call(this, value);
	}

	set_model_value(value) {
		return classic_table.set_model_value.call(this, value);
	}

	// the field shows pills, never typed text
	get_input_value() {
		return "";
	}

	set_input_value() {}

	show_selected() {}

	setup_buttons() {}

	refresh_input() {
		super.refresh_input();
		if (this.combobox) this.combobox.set_chevron(true);
	}

	set_formatted_input(value) {
		this._update_rows(value || []);
		// the pills are ahead of the model until the picks are saved
		if (!this.combobox || this.sync_pending) return;
		const values = this.row_values(value);
		this.combobox.set_value(values.map((v) => this.value_option(v)));
		this.load_titles(values);
		this.load_pill_images(values);
	}

	row_values(rows) {
		const link = this.get_link_field().fieldname;
		return (rows || []).map((row) => row[link]).filter((v) => v != null && v !== "");
	}

	// a value keeps its row from the list, so Selected shows it as All does
	value_option(value) {
		return (
			this.picked_rows?.get(value) || {
				value,
				label: this.pill_label(value),
				avatar: this.show_image(),
				image: this.pill_images?.get(value),
			}
		);
	}

	// the list shows these records with an avatar, so their pills do too
	pill_avatars() {
		return this.show_image() && !this.in_cell();
	}

	refresh_pills() {
		if (!this.combobox || this.sync_pending) return;
		this.combobox.set_value(this.combobox.get_value().map((v) => this.value_option(v)));
	}

	load_pill_images(values) {
		if (!this.pill_avatars()) return;
		this.pill_images ||= new Map();
		const missing = values.filter(
			(v) => !this.pill_images.has(v) && !this.picked_rows?.has(v)
		);
		if (!missing.length) return;
		missing.forEach((v) => this.pill_images.set(v, null));
		this.get_images(missing).then((images) => {
			missing.forEach((v, i) => this.pill_images.set(v, images[i]));
			if (images.some(Boolean)) this.refresh_pills();
		});
	}

	// the first page without a search also loads the picked rows the list has not shown yet
	fetch_options(query, start = 0) {
		const page = super.fetch_options(query, start);
		const picked = !query && !start && this.load_picked_rows();
		return picked ? Promise.all([page, picked]).then(([result]) => result) : page;
	}

	load_picked_rows() {
		const args = this.open_mode === "Search" && this.open_args;
		// a name asked once isn't asked again, found or not (a disabled user)
		this.asked_picked ||= new Set();
		const values = this.combobox.get_value().filter((v) => !this.asked_picked.has(v));
		const filters = args && with_names(args, this.get_options(), values);
		if (!values.length || !filters) return;
		values.forEach((v) => this.asked_picked.add(v));
		// a cached search returns the rows themselves
		return Promise.resolve(
			this.apply_map(
				this.search({ ...args, txt: "", filters, page_length: values.length }),
				{
					query: "",
					start: 0,
				}
			)
		)
			.then((options) => {
				this.picked_rows ||= new Map();
				for (const option of options) {
					if (values.includes(option.value)) this.picked_rows.set(option.value, option);
				}
				const current = this.combobox.get_value();
				this.combobox.set_value(current.map((v) => this.value_option(v)));
			})
			.catch(() => {});
	}

	pill_label(value) {
		const title =
			this.is_title_link() && frappe.utils.get_link_title(this.get_options(), value);
		return this.get_translated(title_text(title || value));
	}

	load_titles(values) {
		load_missing_titles(this.get_options(), values, () => this.refresh_pills());
	}

	// in a grid cell or a dialog a click on a pill opens the list; leaving would drop the dialog
	pill_href(value) {
		if (this.grid_row || this.layout?.is_dialog) return null;
		const doctype = this.get_options();
		return frappe.model.can_read(doctype) ? frappe.utils.get_form_link(doctype, value) : null;
	}

	// an app's link option that is a value is added, not set
	pick_link_option(value, label) {
		this.combobox.add_value({ value, label });
		this.combobox.set_query("");
	}

	// bring the rows in line with the pills, one pick at a time
	sync_model() {
		this.sync_pending = (this.sync_pending || 0) + 1;
		this.sync_chain = (this.sync_chain || Promise.resolve())
			.then(() => this.apply_values(this.combobox.get_value()))
			.catch((error) => console.error(error))
			.then(() => {
				if (--this.sync_pending) return;
				// show what was saved: a value that failed validation drops out
				this.set_formatted_input(this._get_rows());
				fire_selectcomplete(this);
			});
	}

	async apply_values(values) {
		const link = this.get_link_field().fieldname;
		for (const row of (this._get_rows() || []).slice()) {
			if (!values.includes(row[link])) await this.remove_row(row);
		}
		const present = new Set(this.row_values(this._get_rows()));
		for (const value of values) {
			// adds through the classic parse: add_child, validation and the _add event
			if (!present.has(value)) await this.parse_validate_and_set_in_model(value);
		}
	}

	// the same events as the classic control's remove button
	async remove_row(row) {
		const rows = (this._get_rows() || []).filter((r) => r !== row);
		if (!this.frm) {
			await this.set_model_value(rows);
			return;
		}
		const fieldname = this.df.fieldname;
		await this.frm.script_manager.trigger(
			`before_${fieldname}_remove`,
			this.df.options,
			row.name
		);
		await this.set_model_value(rows);
		frappe.model.clear_doc(this.df.options, row.name);
		this.frm.dirty();
		await this.frm.script_manager.trigger(`${fieldname}_remove`, this.df.options, row.name);
	}
};

// ---- MultiSelectPills: a list of values from options or df.get_data(txt) ----

frappe.ui.form.ControlMultiSelectPillsCombobox = class ControlMultiSelectPillsCombobox extends (
	frappe.ui.form.ControlAutocompleteCombobox
) {
	make() {
		// the value is read before the input is made
		this.rows = [];
		if (this.shows_images()) this.get_picked_rows = (names) => this.look_up_rows(names);
		super.make();
	}

	// options name a DocType whose records show an image
	shows_images() {
		return !!frappe.boot?.link_settings?.[this.df.options]?.image_field;
	}

	look_up_rows(names) {
		return frappe.db
			.get_link_options(this.df.options, "", { name: ["in", names] }, names.length, true)
			.then((rows) => (rows || []).map((row) => ({ image: null, ...row })));
	}

	make_input() {
		if (this.$input) return;
		const combobox = new frappe.ui.MultiCombobox({
			open_on_focus: true,
			arrow_keys_open: !this.grid_row,
			// a grid cell is narrow: the pills that don't fit show as +N
			short_count: !!this.grid_row,
			// a filter shows the values as text, as the classic MultiSelect did
			as_text: !!this.df.is_filter,
			pill_avatar: () => !this.grid_row,
			filterable: true,
			options: (query) => this.fetch_options(query),
			before_open: () => this.before_open(),
			on_open: () => (this.autocomplete_open = true),
			on_close: (reason) => {
				this.autocomplete_open = false;
				add_typed_text(this, reason, this.allows_free_text());
			},
			on_change: (values) => this.on_pick_values(values),
		});
		mount_combobox(this, combobox);
		this.set_options();
	}

	before_open() {
		super.before_open();
		// df.get_data searches by itself: show its rows as they come
		if (this.df.get_data) this.combobox.filterable = false;
		this.asked_query = null;
	}

	fetch_options(query) {
		const page = this.fetch_page(query);
		const picked = !query && this.load_picked_rows();
		return picked ? Promise.all([page, picked]).then(([result]) => result) : page;
	}

	// a picker that can look values up by name has get_picked_rows:
	// the picked rows then show as the rows under All do
	load_picked_rows() {
		if (!this.get_picked_rows) return;
		// a name asked once isn't asked again, found or not (a disabled user)
		this.asked_picked ||= new Set();
		const values = this.rows.filter((v) => !this.asked_picked.has(v));
		if (!values.length) return;
		values.forEach((v) => this.asked_picked.add(v));
		return Promise.resolve(this.get_picked_rows(values))
			.then((rows) => {
				this.picked_rows ||= new Map();
				for (const option of this.to_options(this.parse_options(rows || []))) {
					if (values.includes(option.value)) this.picked_rows.set(option.value, option);
				}
				if (this.combobox) this.draw_pills();
				// the lookup leaves some records out (a disabled user): show their titles
				this.load_titles(values.filter((v) => !this.picked_rows.has(v)));
			})
			.catch(() => {});
	}

	fetch_page(query) {
		if (this.df.get_data) {
			return Promise.resolve(this.df.get_data(query)).then((rows) => {
				this._data = this.parse_options(rows || []);
				// values set by code before the rows came show their labels now
				if (this.rows.some((v) => !this.keeps_label(v) && this.label_for(v) !== v)) {
					this.draw_pills();
				}
				// get_data may ignore the text, so filter its rows as the classic control did
				const text = (query || "").toLowerCase();
				return this.with_free_values(this.to_options(this._data)).filter(
					(o) =>
						!text ||
						[o.label, o.description, o.value].some((t) =>
							cstr(t).toLowerCase().includes(text)
						)
				);
			});
		}
		// a get_data set on the control loads rows and calls set_data, as on the classic control
		if (Object.prototype.hasOwnProperty.call(this, "get_data")) {
			if (query !== this.asked_query) {
				this.asked_query = query;
				this.get_data(query);
			}
			return this.with_free_values(this.to_options(this._data));
		}
		const options = super.fetch_options(query);
		return is_thenable(options)
			? options.then((o) => this.with_free_values(o))
			: this.with_free_values(options);
	}

	// typed values are in no row: list them too, so a search finds them
	with_free_values(options) {
		if (!this.allows_free_text() || !Array.isArray(options)) return options;
		const known = new Set(options.map((o) => o.value));
		const typed = this.rows.filter((v) => !known.has(v));
		return typed.length
			? [...options, ...typed.map((v) => ({ value: v, label: this.label_for(v) }))]
			: options;
	}

	// a get_data override may load in the background and return nothing
	loaded_rows() {
		return this._data || [];
	}

	// any typed text is a value, as in the classic control (Add Tags creates new tags),
	// unless options name the DocType that get_data searches: then only its records are
	allows_free_text() {
		return !(this.df.get_data && typeof this.df.options === "string");
	}

	// a list keeps commas inside a value
	free_values(query) {
		const value = query.trim();
		return value ? [value] : [];
	}

	// "Use …" adds the typed text and keeps the panel open
	get_footer_rows() {
		if (!this.allows_free_text()) return [];
		return [
			{
				type: "custom",
				icon: "corner-down-left",
				// commas make several values: show each, so it doesn't read as one
				label: ({ query }) => {
					const values = this.free_values(query);
					return values.length > 1
						? __("Use {0}", [values.join(", ")])
						: __('Use "{0}"', [values[0] || query]);
				},
				keep_open: true,
				value_row: true,
				condition: ({ query }) =>
					!!query &&
					this.free_values(query).length > 0 &&
					this.free_values(query).some((v) => !this.rows.includes(v)) &&
					!this.loaded_rows().some(
						(d) => d.label === query.trim() || d.value === query.trim()
					),
				onclick: ({ query }) => {
					add_free_text(this, query);
					this.combobox.set_query("");
				},
			},
		];
	}

	// ---- value: a list of values ----

	get_value() {
		return this.rows;
	}

	get_values() {
		return this.rows;
	}

	get_input_value() {
		return this.rows.slice();
	}

	to_values(value) {
		if (value == null || value === "") return [];
		return Array.isArray(value) ? value.slice() : [value];
	}

	// a single value from code adds to the list, like the classic control
	parse(value) {
		if (Array.isArray(value)) return value;
		const rows = this.rows.slice();
		if (value != null && value !== "" && !rows.includes(value)) rows.push(value);
		return rows;
	}

	validate(value) {
		return value;
	}

	on_pick_values(values) {
		if (this.get_picked_rows) {
			keep_picked_rows(this, this.rows, values, (v) =>
				this.loaded_rows().some((d) => d.value === v)
			);
		}
		this.rows = values;
		// dialogs refresh depends_on on this event; "change" would set the value twice
		this.validate_and_set_in_model(this.model_value(values)).then(() =>
			fire_selectcomplete(this)
		);
	}

	model_value(values) {
		return values.slice();
	}

	set_formatted_input(value) {
		this.rows = this.to_values(value);
		if (!this.combobox) return;
		this.draw_pills();
		// a picker that looks rows up by name gets every label in one request
		if (this.get_picked_rows) this.load_picked_rows();
		else this.load_titles(this.rows);
	}

	draw_pills() {
		this.combobox.set_value(
			this.rows.map(
				(v) => this.picked_rows?.get(v) || (this.keeps_label(v) ? v : this.value_option(v))
			)
		);
	}

	value_option(value) {
		const image = this.loaded_rows().find((d) => d.value === value)?.image;
		const avatar = image !== undefined || this.shows_images();
		return { value, label: this.label_for(value), image, avatar };
	}

	label_for(value) {
		const item = this.loaded_rows().find((d) => d.value === value);
		const title =
			!item &&
			is_title_doctype(this.df.options) &&
			frappe.utils.get_link_title(this.df.options, value);
		const label =
			(item && (item.label || item.value)) || (title && title_text(title)) || String(value);
		return this.translate_values ? __(label) : label;
	}

	// a value picked before keeps the label it was shown with, unless that was its bare name
	keeps_label(value) {
		const option = this.combobox.picked.get(value);
		// a label that is only the value may have a better one now
		return !!option && option.label !== value;
	}

	// options name a DocType shown by its title: values set by code show the title, as picked ones do
	load_titles(values) {
		load_missing_titles(this.df.options, values, () => this.combobox && this.draw_pills());
	}
};

// ---- MultiSelect: the same, stored as a comma-separated string ----

frappe.ui.form.ControlMultiSelectCombobox = class ControlMultiSelectCombobox extends (
	frappe.ui.form.ControlMultiSelectPillsCombobox
) {
	get_value() {
		return this.rows.join(", ");
	}

	get_input_value() {
		return this.get_value();
	}

	to_values(value) {
		if (Array.isArray(value)) return value.slice();
		return cstr(value)
			.split(",")
			.map((v) => v.trim())
			.filter(Boolean);
	}

	parse(value) {
		return Array.isArray(value) ? value.join(", ") : cstr(value);
	}

	model_value(values) {
		return values.join(", ");
	}

	allows_free_text() {
		return !!this.df.ignore_validation || !this.loaded_rows().length;
	}

	// a comma separates values in the stored string, as in the classic control
	free_values(query) {
		return query
			.split(",")
			.map((v) => v.trim())
			.filter(Boolean);
	}

	// as the classic control: with a fixed option list, every value must be in it
	validate(value) {
		const searched = this.get_query || this.df.get_query;
		if (this.df.ignore_validation || !this.df.options || searched) return value;
		const valid = this.loaded_rows().map((d) => d.value);
		if (!valid.length) return value;
		return this.to_values(value).every((v) => valid.includes(v)) ? value : "";
	}
};
