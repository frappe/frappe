// One filter row: field picker, condition dropdown, value control, remove.

// value controls that pick several records for "in" on a Link field
const RECORD_PICKERS = ["MultiSelectList", "MultiSelectPills"];

frappe.ui.Filter = class {
	constructor(opts) {
		$.extend(this, opts);
		if (this.value === null || this.value === undefined) {
			this.value = "";
		}

		this.utils = frappe.ui.filter_utils;
		this.set_conditions();
		this.set_conditions_from_config();
		this.make();
	}

	set_conditions() {
		this.conditions = [
			["=", __("Equals")],
			["!=", __("Not Equals")],
			["like", __("Like")],
			["not like", __("Not Like")],
			["in", __("In")],
			["not in", __("Not In")],
			["is", __("Is")],
			[">", __("Greater Than")],
			["<", __("Less Than")],
			[">=", __("Greater Than Or Equal To")],
			["<=", __("Less Than Or Equal To")],
			["Between", __("Between")],
			["Timespan", __("Timespan")],
		];

		this.nested_set_conditions = [
			["descendants of", __("Descendants Of")],
			["descendants of (inclusive)", __("Descendants Of (inclusive)")],
			["not descendants of", __("Not Descendants Of")],
			["ancestors of", __("Ancestors Of")],
			["not ancestors of", __("Not Ancestors Of")],
		];

		this.conditions.push(...this.nested_set_conditions);

		this.special_condition_labels = {
			Date: {
				"<": __("Before"),
				">": __("After"),
				"<=": __("On or Before"),
				">=": __("On or After"),
			},
			Datetime: {
				"<": __("Before"),
				">": __("After"),
				"<=": __("On or Before"),
				">=": __("On or After"),
			},
		};

		this.set_invalid_conditions_map();
	}

	set_invalid_conditions_map() {
		this.range_conditions = ["Between", "Timespan"];
		this.comparison_conditions = [">", "<", ">=", "<="];
		this.like_conditions = ["like", "not like"];
		this.in_conditions = ["in", "not in"];
		this.equality_conditions = ["=", "!="];

		const text_fields = [
			"Code",
			"HTML Editor",
			"Markdown Editor",
			"Text Editor",
			"Small Text",
			"Long Text",
			"Text",
			"Password",
		];

		const numeric_fields = ["Rating", "Int", "Float", "Percent"];

		const text_invalid_conditions = [
			...this.range_conditions,
			...this.comparison_conditions,
			...this.in_conditions,
		];

		const numeric_invalid_conditions = [
			...this.like_conditions,
			...this.range_conditions,
			...this.in_conditions,
		];

		this.invalid_condition_map = {
			Date: this.like_conditions,
			Time: this.range_conditions,
			Data: this.range_conditions,
			Currency: this.range_conditions,

			Link: [...this.range_conditions, ...this.comparison_conditions],
			Color: [...this.range_conditions, ...this.comparison_conditions],

			Datetime: [
				...this.like_conditions,
				...this.in_conditions,
				...this.equality_conditions,
			],
			Select: [
				...this.like_conditions,
				...this.range_conditions,
				...this.comparison_conditions,
			],

			Check: this.conditions
				.map(([condition]) => condition)
				.filter((condition) => condition !== "="),

			...Object.fromEntries(
				text_fields.map((field) => [field, [...text_invalid_conditions]])
			),

			...Object.fromEntries(
				numeric_fields.map((field) => [field, [...numeric_invalid_conditions]])
			),
		};

		// conditions where a Dynamic Link can resolve to a real Link picker
		this.link_friendly_conditions = new Set([
			...this.equality_conditions,
			...this.nested_set_conditions.map(([cond]) => cond),
		]);
	}

	set_conditions_from_config() {
		if (frappe.boot.additional_filters_config) {
			this.filters_config = frappe.boot.additional_filters_config;
			for (let key of Object.keys(this.filters_config)) {
				const filter = this.filters_config[key];
				this.conditions.push([key, __(filter.label)]);
				for (let fieldtype of Object.keys(this.invalid_condition_map)) {
					if (!filter.valid_for_fieldtypes.includes(fieldtype)) {
						this.invalid_condition_map[fieldtype].push(key);
					}
				}
			}
		}
	}

	make() {
		this.filter_edit_area = $(`
			<div class="filter-box" role="group">
				<span class="filter-prefix text-ink-gray-5"></span>
				<div class="fieldname-select-area min-w-0"></div>
				<div class="filter-condition min-w-0"></div>
				<div class="filter-field-area min-w-0">
					<div class="filter-field"></div>
				</div>
				<div class="filter-remove"></div>
			</div>`);
		this.parent && this.filter_edit_area.appendTo(this.parent.find(".filter-edit-area"));
		this.make_select();
		this.make_condition();
		this.make_remove_button();
		this.setup();
	}

	make_select() {
		this.fieldselect = new frappe.ui.FieldSelect({
			parent: this.filter_edit_area.find(".fieldname-select-area"),
			doctype: this.parent_doctype,
			parent_doctype: this._parent_doctype,
			filter_fields: this.filter_fields,
			select: (doctype, fieldname) => {
				if (this.set_field(doctype, fieldname) === false) return;
				this.on_change();
				// on phones focus would pop the keyboard up over the sheet
				if (!frappe.is_mobile()) this.focus_value();
			},
		});

		if (this.fieldname) {
			this.fieldselect.set_value(this.doctype, this.fieldname);
		}
	}

	make_condition() {
		// a label so the button renders its label span; set_condition retexts it
		this.$condition = frappe.ui.button({
			label: __("Equals"),
			icon_right: "chevron-down",
			css_class: "condition w-full justify-between",
		});
		this.condition_dropdown = new frappe.ui.Dropdown({
			trigger: this.$condition,
			options: () => this.get_condition_options(),
		});
		this.filter_edit_area.find(".filter-condition").append(this.$condition);
	}

	make_remove_button() {
		const $remove = frappe.ui.button({
			icon: "x",
			variant: "ghost",
			title: __("Remove filter"),
			css_class: "remove-filter",
			onclick: () => {
				// the focused button goes with its row: keep focus in the panel, so Escape still closes it
				const $panel = this.filter_edit_area.closest(".es-popover");
				this.remove();
				this.on_change();
				$panel.trigger("focus");
			},
		});
		this.filter_edit_area.find(".filter-remove").append($remove);
	}

	get_condition_options() {
		const invalid = this.invalid_conditions || [];
		const nested = this.nested_set_conditions.map(([c]) => c);
		return this.conditions
			.filter(([c]) => !invalid.includes(c))
			.filter(([c]) => this.show_nested_set || !nested.includes(c))
			.map(([c]) => ({
				label: this.get_condition_label(c),
				selected: c === this.condition,
				onclick: () => {
					if (c === this.condition) return;
					this.set_condition(c, true);
					this.on_change();
				},
			}));
	}

	get_condition_label(condition) {
		const special = this.special_labels || {};
		if (special[condition]) return special[condition];
		const entry = this.conditions.find(([c]) => c === condition);
		return entry ? entry[1] : __(condition);
	}

	get_condition() {
		return this.condition;
	}

	set_condition(condition, trigger_change = false) {
		this.condition = condition;
		this.$condition.find(".es-button__label").text(this.get_condition_label(condition));
		if (trigger_change) this.on_condition_change();
	}

	on_condition_change() {
		if (!this.field) return;

		const condition = this.get_condition();
		const in_condition = ["in", "not in"].includes(condition);
		let fieldtype = null;

		if (["in", "like", "not in", "not like"].includes(condition)) {
			const is_user_array = ["_assign", "_liked_by"].includes(this.field.df.fieldname);
			if (!(is_user_array && ["like", "not like"].includes(condition))) {
				fieldtype = "Data";
			}
		}

		if (["Select", "MultiSelect"].includes(this.field.df.fieldtype) && in_condition) {
			fieldtype = "MultiSelect";
		}

		// pick several records instead of typing names separated by commas;
		// MultiSelectPills has a combobox variant, MultiSelectList does not
		if (this.field.df.original_type === "Link" && in_condition) {
			fieldtype = frappe.ui.form.is_combobox_link_enabled()
				? "MultiSelectPills"
				: "MultiSelectList";
		}

		this.set_field(this.field.df.parent, this.field.df.fieldname, fieldtype, condition);

		this.get_filter_group()?.refresh_dynamic_link_filters?.();
	}

	set_prefix(text) {
		this.filter_edit_area.find(".filter-prefix").text(text);
	}

	// a row without a field yet keeps its shape: condition and value wait, greyed, for one
	toggle_controls(show) {
		this.filter_edit_area.toggleClass("is-empty", !show);
		this.$condition.prop("disabled", !show);
		if (!show) {
			const $value = $('<input class="form-control" disabled>').attr({
				placeholder: __("Value"),
				"aria-label": __("Value"),
			});
			this.filter_edit_area.find(".filter-field").empty().append($value);
		}
	}

	is_empty() {
		return !this.field;
	}

	focus_value() {
		const input = this.field?.$input || $(this.field?.wrapper).find(":input").first();
		input && input.focus();
		// focus from code keeps a combobox closed; the field was just picked, so its value comes next
		const combobox = this.field?.combobox;
		if (combobox && !combobox.is_open) combobox.open();
	}

	setup() {
		if (!this.fieldname) {
			this.toggle_controls(false);
			return Promise.resolve();
		}
		return this.set_values(this.doctype, this.fieldname, this.condition, this.value);
	}

	remove() {
		this.condition_dropdown?.destroy();
		this.fieldselect?.combobox?.close("owner");
		this.filter_edit_area.remove();
		this.destroy_calendar();
		this.field = null;
	}

	// a date control's calendar is mounted in <body>, so it outlives the row unless removed
	destroy_calendar() {
		this.field?.datepicker?.destroy();
	}

	set_values(doctype, fieldname, condition, value) {
		// presents given (could be via tags!)
		if (this.set_field(doctype, fieldname) === false) {
			return;
		}

		if (this.field.df.original_type === "Check") {
			value = value == 1 ? "Yes" : "No";
		}
		if (condition) this.set_condition(condition, true);

		// the value can be set asynchronously; callers wait on this
		this._filter_value_set = Promise.resolve();

		// the box drops the whole list when one value is not an option
		if (this.field.df.fieldtype === "MultiSelect" && Array.isArray(value)) {
			const raw = this.field.df.options;
			const list = typeof raw === "string" ? raw.split("\n") : raw || [];
			const options = list.map((option) => String(option?.value ?? option));
			const unknown = value.find((v) => v != null && !options.includes(String(v)));
			if (options.length && unknown !== undefined) {
				frappe.msgprint({
					message: __('"{0}" is not a valid {1}.', [
						frappe.utils.escape_html(unknown),
						__(this.field.df.label),
					]),
					indicator: "red",
				});
			}
		}

		// an "in" list kept as text by older filters and links: "a,b" or '["a","b"]'
		if (
			RECORD_PICKERS.includes(this.field.df.fieldtype) &&
			typeof value === "string" &&
			value
		) {
			value = this.utils.split_values(value);
		}

		if (
			["in", "not in"].includes(condition) &&
			Array.isArray(value) &&
			!RECORD_PICKERS.includes(this.field.df.fieldtype)
		) {
			value = value.some((v) => String(v).includes(","))
				? JSON.stringify(value)
				: value.join(",");
		}

		if (Array.isArray(value)) {
			this._filter_value_set = this.field.set_value(value);
		} else if (value !== undefined && value !== null) {
			const field_value = typeof value === "number" ? value : String(value).trim();
			this._filter_value_set = this.field.set_value(field_value);
		}
		return this._filter_value_set;
	}

	set_field(doctype, fieldname, fieldtype, condition) {
		// set in fieldname (again)
		let cur = {};
		if (this.field) for (let k in this.field.df) cur[k] = this.field.df[k];

		let original_docfield = (this.fieldselect.fields_by_name[doctype] || {})[fieldname];

		if (!original_docfield) {
			console.warn(`Field ${fieldname} is not selectable.`);
			this.remove();
			return false;
		}

		let df = copy_dict(original_docfield);

		// filter field shouldn't be read only, hidden, mandatory or bold
		df.read_only = 0;
		df.hidden = 0;
		df.reqd = 0;
		df.bold = 0;
		df.is_filter = true;
		delete df.hidden_due_to_dependency;

		let c = condition ? condition : this.utils.get_default_condition(df);
		this.set_condition(c);

		this.utils.set_fieldtype(df, fieldtype, this.get_condition());

		this.resolve_dynamic_link(df, original_docfield);

		// make_field gives a Select box a blank first option; still the same options
		const options = (o) => (typeof o === "string" ? o.replace(/^\n/, "") : o);

		// called when condition is changed,
		// don't change if all is well
		if (
			this.field &&
			cur.fieldname == fieldname &&
			df.fieldtype == cur.fieldtype &&
			df.parent == cur.parent &&
			options(df.options) == options(cur.options)
		) {
			// same box, but its hint follows the condition (Like → Equals → In)
			if (!this.field.df.dynamic_link_hint) {
				this.field.df.placeholder = this.get_placeholder(
					this.field.df,
					this.get_condition()
				);
				this.field.$input?.attr("placeholder", this.field.df.placeholder);
			}
			return;
		}

		// clear field area and make field
		this.fieldselect.selected_doctype = doctype;
		this.fieldselect.selected_fieldname = fieldname;
		this.toggle_controls(true);

		if (
			this.filters_config &&
			this.filters_config[condition] &&
			this.filters_config[condition].valid_for_fieldtypes.includes(df.fieldtype)
		) {
			let args = {};
			if (this.filters_config[condition].depends_on) {
				const field_name = this.filters_config[condition].depends_on;
				const filter_value = this.filter_list.get_filter_value(field_name);
				args[field_name] = filter_value;
			}
			let setup_field = (field) => {
				df.fieldtype = field.fieldtype;
				df.options = field.options;
				df.fieldname = fieldname;
				this.make_field(df, cur.fieldtype);
			};
			if (this.filters_config[condition].data) {
				let field = this.filters_config[condition].data;
				setup_field(field);
			} else {
				frappe.xcall(this.filters_config[condition].get_field, args).then((field) => {
					this.filters_config[condition].data = field;
					setup_field(field);
				});
			}
		} else {
			this.make_field(df, cur.fieldtype);
		}
	}

	make_field(df, old_fieldtype) {
		const same_field =
			this.field?.df.fieldname === df.fieldname && this.field?.df.parent === df.parent;
		let old_text = same_field ? this.field.get_value() : null;
		this.hide_invalid_conditions(df.fieldtype, df.original_type);
		this.set_special_condition_labels(df.original_type);
		this.toggle_nested_set_conditions(df);
		// relabel: Date relabels the comparisons once the fieldtype is known
		this.set_condition(this.get_condition());

		this.destroy_calendar();
		let field_area = this.filter_edit_area.find(".filter-field").empty().get(0);
		df.placeholder = df.dynamic_link_hint || this.get_placeholder(df, this.get_condition());
		// starts blank, so picking a Select field doesn't filter by its first option
		if (df.fieldtype === "Select" && this.get_condition() !== "is") {
			if (Array.isArray(df.options)) {
				df.options = [{ label: "", value: "" }, ...df.options];
			} else if (!(df.options || "").startsWith("\n")) {
				df.options = "\n" + (df.options || "");
			}
		}
		const include_image = !!frappe.boot.link_settings?.[df.options]?.image_field;
		// the server leaves out empty images; a row with the key shows initials, as the Link field does
		const with_avatars = (rows) =>
			include_image ? (rows || []).map((row) => ({ image: null, ...row })) : rows;
		if (RECORD_PICKERS.includes(df.fieldtype)) {
			const link_filters = Object.fromEntries(
				JSON.parse(df.link_filters || "[]")
					.filter((filter) => !String(filter[3]).startsWith("eval:"))
					.map(([, fieldname, operator, value]) => [fieldname, [operator, value]])
			);
			df.get_data = (txt) =>
				frappe.db
					.get_link_options(df.options, txt, link_filters, 20, include_image)
					.then(with_avatars);
			df.change = () => this.on_change();
		}
		let f = frappe.ui.form.make_control({
			df: df,
			parent: field_area,
			only_input: true,
		});
		// the combobox picker takes records, never the search text on its own
		if (df.fieldtype === "MultiSelectPills") {
			f.allows_free_text = () => false;
			f.get_picked_rows = (names) =>
				frappe.db
					.get_link_options(
						df.options,
						"",
						{ name: ["in", names] },
						names.length,
						include_image
					)
					.then(with_avatars);
		}
		f.refresh();

		this.field = f;
		// a Dynamic Link swaps text box and Link picker as its Type comes and goes; keep the value
		if (old_text && (f.fieldtype === old_fieldtype || df.original_type === "Dynamic Link")) {
			this.field.set_value(old_text);
		}

		// a list (In, Not in) goes whole to another list field; a single value field takes one item
		if (Array.isArray(old_text) && df.fieldtype !== old_fieldtype) {
			if ([...RECORD_PICKERS, "MultiSelect"].includes(df.fieldtype)) {
				this.field.set_value(this.value);
			} else if (old_text.length === 1) {
				this.field.set_value(old_text[0]);
			}
		}

		this.bind_filter_field_events();
	}

	get_placeholder(df, condition) {
		const numeric = ["Int", "Float", "Currency", "Percent", "Rating"].includes(
			df.original_type
		);
		if (["in", "not in"].includes(condition) && df.fieldtype === "Data") {
			return numeric ? __("100, 200, 300") : __("Values, comma separated");
		}
		if (["like", "not like"].includes(condition)) {
			return __("Text to match, % as wildcard");
		}
		if (condition === "is") return __("Select");
		if (condition === "Timespan") return __("Select period");
		if (df.fieldtype === "DateRange") return __("Select date range");
		if (["Date", "Datetime"].includes(df.fieldtype)) return __("Select date");
		if (df.fieldtype === "Time") return __("Select time");
		// named after the field, so an empty box says what goes in it
		const label = df.label ? __(df.label, null, df.parent) : "";
		const pick = ["Link", "Dynamic Link", "Select", "MultiSelect", ...RECORD_PICKERS];
		if (pick.includes(df.fieldtype)) return label ? __("Select {0}", [label]) : __("Select");
		if (numeric || df.fieldtype === "Data")
			return label ? __("Enter {0}", [label]) : __("Value");
		return "";
	}

	bind_filter_field_events() {
		if (!this.field.$input) return;

		// Apply filter on input focus out — but not when focus moves into the
		// combobox Link field's own panel (the pick is still in progress)
		this.field.$input.on("focusout", (e) => {
			if (e.relatedTarget && e.relatedTarget.closest(".es-combobox__panel")) return;
			// a combobox pick already applied this value
			if (this.field.combobox && this.field.get_value() === this.field.applied_value) return;
			this.on_change();
		});
		// a combobox pick or clear reaches the input as a change (Enter happens
		// in its panel, outside the wrapper); a MultiSelect pick as awesomplete-selectcomplete
		if (this.field.combobox) {
			this.field.$input.on("change awesomplete-selectcomplete", () => {
				if (this.field.get_value() === this.field.applied_value) return;
				this.field.applied_value = this.field.get_value();
				this.on_change();
			});
		} else {
			// a pick in a select or a datepicker lands as a change, with no focusout,
			// and a pick from the classic Link list as its own event
			this.field.$input.on("change awesomplete-selectcomplete", () => this.on_change());
		}

		// Enter applies the row and closes the panel, unless a list in the box used it to
		// pick (a Link suggestion, or a row of an "in" picker)
		$(this.field.wrapper)
			.find(":input")
			.keydown((e) => {
				if (e.which !== 13 || e.isDefaultPrevented()) return;
				if (["MultiSelect", ...RECORD_PICKERS].includes(this.field.df.fieldtype)) return;
				this.on_change();
				this.on_enter && this.on_enter();
			});
	}

	get_value() {
		return [
			this.fieldselect.selected_doctype,
			this.field.df.fieldname,
			this.get_condition(),
			this.get_selected_value(),
		];
	}

	get_selected_value() {
		return this.utils.get_selected_value(this.field, this.get_condition());
	}

	get_selected_label() {
		return this.utils.get_selected_label(this.field);
	}

	get_filter_group() {
		// `this.filter_list` is the FilterGroup in standalone use (dialogs, dashboards),
		// but the parent ListView in list views — drill through to the actual FilterGroup.
		return this.filter_list?.filter_area?.filter_list || this.filter_list;
	}

	resolve_dynamic_link(df, original_df) {
		if (df.original_type !== "Dynamic Link") return;

		if (!this.link_friendly_conditions.has(this.get_condition())) return;

		// get the filter whose value this Dynamic Link filter depends on, if any
		const peer = this.get_filter_group()?.get_filter?.(original_df.options);
		const peer_value = peer?.get_selected_value?.();

		if (peer && peer.get_condition() === "=" && peer_value) {
			df.fieldtype = "Link";
			df.options = peer_value;
			return;
		}

		// shown as the empty box's placeholder, so a filled value carries no hint
		const peer_label = this.get_dynamic_link_peer_label(original_df);
		df.dynamic_link_hint = __("Set {0} to search", [__(peer_label)]);
	}

	get_dynamic_link_peer_label(df) {
		const peer_df = frappe.meta.get_docfield(df.parent, df.options);
		return peer_df ? peer_df.label : df.options;
	}

	hide_invalid_conditions(fieldtype, original_type) {
		this.invalid_conditions =
			this.invalid_condition_map[original_type] ||
			this.invalid_condition_map[fieldtype] ||
			[];
	}

	set_special_condition_labels(original_type) {
		this.special_labels = this.special_condition_labels[original_type] || {};
	}

	toggle_nested_set_conditions(df) {
		this.show_nested_set =
			df.fieldtype === "Link" && frappe.boot.nested_set_doctypes.includes(df.options);
	}
};

frappe.ui.filter_utils = {
	// an "in" list as text: a JSON array, or values separated by commas
	split_values(text) {
		try {
			const parsed = JSON.parse(text);
			return Array.isArray(parsed) ? parsed : [String(parsed)];
		} catch {
			return text
				.split(",")
				.map((v) => strip(v))
				.filter((v) => v != null && v !== "");
		}
	},

	get_formatted_value(field, value) {
		if (field.df.fieldname === "docstatus") {
			value = { 0: "Draft", 1: "Submitted", 2: "Cancelled" }[value] || value;
		} else if (field.df.original_type === "Check") {
			value = { 0: "No", 1: "Yes" }[cint(value)];
		}
		return frappe.format(value, field.df, { only_value: 1 });
	},

	get_selected_value(field, condition) {
		if (!field) return;

		let val = field.get_value() ?? field.value;

		if (!val && ["Link", "Dynamic Link"].includes(field.df.fieldtype)) {
			// HACK: link field with show title are async so their input value is "" but they have
			// some actual value set.
			val = field.value;
		}

		if (typeof val === "string") {
			val = strip(val);
		}

		if (condition == "is" && !val) {
			val = field.df.options[0].value;
		}

		// blank stays blank: nothing picked yet is not "No"
		if (field.df.original_type == "Check" && val) {
			val = val == "Yes" ? 1 : 0;
		}

		if (["like", "not like"].includes(condition)) {
			// automatically append wildcards
			if (val && !(val.startsWith("%") || val.endsWith("%"))) {
				val = "%" + val + "%";
			}
		} else if (["in", "not in"].includes(condition)) {
			if (Array.isArray(val)) {
				val = val.length ? val : null;
			} else if (val) {
				val = frappe.ui.filter_utils.split_values(val);
			}
		} else if (frappe.boot.additional_filters_config[condition]) {
			val = field.value || val;
		}
		if (val === "%") {
			val = "";
		}

		return val;
	},

	get_selected_label(field) {
		if (["Link", "Dynamic Link"].includes(field.df.fieldtype)) {
			return field.get_label_value();
		}
	},

	get_default_condition(df) {
		const meta = frappe.get_meta(df.parent);
		if (["_assign", "_liked_by"].includes(df.fieldname)) {
			return "=";
		} else if (df.fieldtype == "Data" && !meta?.is_large_table) {
			return "like";
		} else if (df.fieldtype == "Date" || df.fieldtype == "Datetime") {
			return "Between";
		} else {
			return "=";
		}
	},

	set_fieldtype(df, fieldtype, condition) {
		// reset
		if (df.original_type) df.fieldtype = df.original_type;
		else df.original_type = df.fieldtype;

		df.description = "";
		df.reqd = 0;
		df.length = 1000; // this won't be saved, no need to apply 140 character limit here
		df.ignore_link_validation = true;

		// given
		if (fieldtype) {
			df.fieldtype = fieldtype;
			return;
		}

		// scrub
		if (["_assign", "_liked_by"].includes(df.fieldname)) {
			df.fieldtype = "Link";
			df.options = "User";
		} else if (df.fieldname == "docstatus") {
			df.fieldtype = "Select";
			df.options = [
				{ value: 0, label: __("Draft") },
				{ value: 1, label: __("Submitted") },
				{ value: 2, label: __("Cancelled") },
			];
		} else if (df.fieldtype == "Check") {
			df.fieldtype = "Select";
			df.options = [
				{ label: __("Yes", null, "Checkbox is checked"), value: "Yes" },
				{ label: __("No", null, "Checkbox is not checked"), value: "No" },
			];
		} else if (
			[
				"Text",
				"Small Text",
				"Text Editor",
				"Code",
				"Attach",
				"Attach Image",
				"Markdown Editor",
				"HTML Editor",
				"Tag",
				"Phone",
				"JSON",
				"Comments",
				"Barcode",
				"Dynamic Link",
				"Read Only",
				"Assign",
				"Color",
			].indexOf(df.fieldtype) != -1
		) {
			df.fieldtype = "Data";
		} else if (
			df.fieldtype == "Link" &&
			[
				"=",
				"!=",
				"descendants of",
				"descendants of (inclusive)",
				"ancestors of",
				"not descendants of",
				"not ancestors of",
			].indexOf(condition) == -1
		) {
			df.fieldtype = "Data";
		}
		// options may be non-string, e.g. for Attach coerced to Data.
		if (
			df.fieldtype === "Data" &&
			typeof df.options === "string" &&
			df.options.toLowerCase() === "email"
		) {
			df.options = null;
		}
		if (condition == "Between" && (df.fieldtype == "Date" || df.fieldtype == "Datetime")) {
			df.fieldtype = "DateRange";
		}
		if (
			condition == "Timespan" &&
			["Date", "Datetime", "DateRange", "Select"].includes(df.fieldtype)
		) {
			df.fieldtype = "Select";
			df.options = this.get_timespan_options([
				"Last",
				"Yesterday",
				"Today",
				"Tomorrow",
				"This",
				"Next",
			]);
		}
		if (condition === "is") {
			df.fieldtype = "Select";
			df.options = [
				{ label: __("Set", null, "Field value is set"), value: "set" },
				{ label: __("Not Set", null, "Field value is not set"), value: "not set" },
			];
		}
		return;
	},

	/**
	 * Generates timespan options for filter dropdown based on provided periods
	 * @param {Array<string>} periods - Array of period types to include
	 *     (e.g., "Last", "This", "Next", "Yesterday", "Today", "Tomorrow").
	 *     Additional custom values are allowed. The order of the periods is preserved.
	 * @returns {Array<{label: string, value: string}>} Array of option objects with label and value properties for the filter dropdown
	 */
	get_timespan_options(periods) {
		const last_options = [
			{
				label: __("Last 7 Days"),
				value: "last 7 days",
			},
			{
				label: __("Last 14 Days"),
				value: "last 14 days",
			},
			{
				label: __("Last 30 Days"),
				value: "last 30 days",
			},
			{
				label: __("Last 90 Days"),
				value: "last 90 days",
			},
			{
				label: __("Last Week"),
				value: "last week",
			},
			{
				label: __("Last Month"),
				value: "last month",
			},
			{
				label: __("Last Quarter"),
				value: "last quarter",
			},
			{
				label: __("Last 6 Months"),
				value: "last 6 months",
			},
			{
				label: __("Last Year"),
				value: "last year",
			},
		];
		const this_options = [
			{
				label: __("This Week"),
				value: "this week",
			},
			{
				label: __("This Month"),
				value: "this month",
			},
			{
				label: __("This Quarter"),
				value: "this quarter",
			},
			{
				label: __("This Year"),
				value: "this year",
			},
		];
		const next_options = [
			{
				label: __("Next 7 Days"),
				value: "next 7 days",
			},
			{
				label: __("Next 14 Days"),
				value: "next 14 days",
			},
			{
				label: __("Next 30 Days"),
				value: "next 30 days",
			},
			{
				label: __("Next Week"),
				value: "next week",
			},
			{
				label: __("Next Month"),
				value: "next month",
			},
			{
				label: __("Next Quarter"),
				value: "next quarter",
			},
			{
				label: __("Next 6 Months"),
				value: "next 6 months",
			},
			{
				label: __("Next Year"),
				value: "next year",
			},
		];

		const options = [];
		for (const period of periods) {
			switch (period) {
				case "Last":
					options.push(...last_options);
					break;
				case "This":
					options.push(...this_options);
					break;
				case "Next":
					options.push(...next_options);
					break;
				case "Yesterday":
					options.push({
						label: __("Yesterday"),
						value: "yesterday",
					});
					break;
				case "Today":
					options.push({
						label: __("Today"),
						value: "today",
					});
					break;
				case "Tomorrow":
					options.push({
						label: __("Tomorrow"),
						value: "tomorrow",
					});
					break;
				default:
					options.push({
						label: __(period),
						value: `${period.toLowerCase()}`,
					});
					break;
			}
		}

		return options;
	},
};

// A list of filter rows, in a popover on `filter_button` (a bottom sheet on
// phones) or in place in `parent` (dialogs, form fields). A row applies as soon
// as it is complete; in the sheet, on Apply.
//
// `toolbar` links the host's quick filter boxes: they show as rows here while
// the box stays their home. It has get_standard_field(fieldname),
// get_standard_filters() and clear().

const filter_key = ([doctype, fieldname]) => `${doctype}.${fieldname}`;

frappe.ui.FilterGroup = class {
	// the Filter button with its count, and the clear button that joins it
	static make_buttons() {
		const $selector = $(
			`<div class="filter-selector flex items-center gap-1"><div class="flex items-center"></div></div>`
		);
		const filter_button = frappe.ui.button({
			label: __("Filter"),
			icon: "list-filter",
			css_class: "filter-button",
		});
		filter_button.find(".es-button__label").addClass("button-label max-sm:hidden");
		filter_button.append('<span class="filter-label hidden"></span>');
		const filter_x_button = frappe.ui.button({
			icon: "x",
			tooltip: __("Clear all filters"),
			css_class: "filter-x-button rounded-ss-none rounded-es-none hidden",
		});
		$selector.children().append(filter_button, filter_x_button);
		return { $selector, filter_button, filter_x_button };
	}

	// whether a toolbar box can hold this filter; the rest are regular filters
	static fits_box(box, condition, value) {
		const df = box?.df;
		if (!df) return false;
		// a Check box is a checkbox that can't hold "= 0"
		if (df.fieldtype === "Check" && !cint(value)) return false;
		// don't set like filter on link fields (gets reset)
		if (condition === "like") return df.fieldtype != "Link";
		if (condition === "descendants of (inclusive)") return df.fieldtype == "Link";
		return condition === "=";
	}

	constructor(opts) {
		$.extend(this, opts);
		this.filters = this.filters || [];
		if (!this.filter_button) {
			this.wrapper = this.parent;
			this.wrapper.append(this.get_filter_area_template());
			this.set_filter_events();
		} else {
			this.make_popover();
		}
	}

	make_popover() {
		// the rows outlive the panel: the area is kept and re-mounted on every open
		this.wrapper = this.get_filter_area_template();
		this.set_filter_events();
		this.popover = new frappe.ui.Popover({
			trigger: this.filter_button,
			content: () => this.get_popover_content(),
			side: "bottom",
			align: "end",
			css_class: "filter-popover",
			on_open: (popover) => this.on_popover_open(popover),
			on_close: () => {
				// a toolbar row typed into but not yet blurred still counts
				this.sync_rows_to_toolbar();
				this.drop_standard_rows();
				this.update_filters();
				this.apply_changes();
			},
		});
		this.set_clear_all_filters_event();

		// the button picks the panel or, on phones, the bottom sheet on every click
		this.popover.trigger_el.removeEventListener("click", this.popover.ontriggerclick);
		this.filter_button[0].addEventListener("click", (e) => {
			e.preventDefault();
			frappe.is_mobile() ? this.open_sheet() : this.popover.toggle();
		});
		this.intercept_row_pickers();

		frappe.router.on("change", () => this.hide_popover());
	}

	async open_sheet() {
		// the sheet isn't in the desk bundle
		await frappe.require(["bottom_sheet.bundle.js", "bottom_sheet.bundle.css"]);
		if (!this.sheet)
			this.sheet = new frappe.ui.BottomSheet({
				header: () => [
					$('<div class="es-bottom-sheet__title"></div>').text(__("Filters")),
					frappe.ui.button({
						label: __("Clear all"),
						css_class: "filter-sheet-clear",
						// like removing each row: Apply clears them, closing keeps them
						onclick: () => {
							this.filters.forEach((f) => f.remove());
							this.render_sheet_rows();
						},
					}),
				],
				content: () => this.get_sheet_content(),
				on_show: () => this.render_sheet_rows(),
				// in the footer, so Add filter stays in reach however long the list gets
				footer: () => [
					frappe.ui.button({
						label: __("Add filter"),
						icon: "plus",
						size: "md",
						onclick: () => this.add_sheet_filter(),
					}),
					frappe.ui.button({
						label: __("Apply"),
						variant: "solid",
						size: "md",
						onclick: () => {
							this.apply_sheet();
							this.sheet.close("action");
						},
					}),
				],
				on_open: () => this.on_sheet_open(),
				on_close: (reason) => this.on_sheet_close(reason),
			});
		this.sheet.open();
	}

	// the list behind is hidden by the sheet, so edits wait for Apply
	on_sheet_open() {
		this.applied_filters = JSON.stringify(this.get_filters());
		this.staged = true;
	}

	apply_sheet() {
		this.staged = false;
		// toolbar rows write back to their boxes; the rest is one change
		this.sync_rows_to_toolbar();
		this.update_filters();
		this.apply_changes();
	}

	on_sheet_close(reason) {
		this.staged = false;
		if (reason === "action") {
			this.drop_standard_rows();
			this.update_filters();
			return;
		}
		// closed without Apply: the rows go back to what's applied
		const applied = JSON.parse(this.applied_filters || "[]");
		this.filters.forEach((f) => f.remove());
		this.filters = [];
		this.add_filters(applied);
	}

	// in the sheet, a row's field and condition pickers open as steps, not dropdowns
	intercept_row_pickers(root = this.wrapper[0]) {
		const pick = (e) => {
			if (!this.sheet?.is_open) return;
			if (e.type === "keydown" && !["Enter", " ", "ArrowDown", "ArrowUp"].includes(e.key)) {
				return;
			}
			const on_field = e.target.closest(".fieldname-select-area .es-combobox");
			const on_condition = !on_field && e.target.closest(".filter-condition .condition");
			const filter =
				(on_field || on_condition) &&
				this.filters.find((f) => f.filter_edit_area[0].contains(e.target));
			if (!filter) return;
			e.preventDefault();
			e.stopPropagation();
			on_field ? this.pick_field_step(filter) : this.pick_condition_step(filter);
		};
		root.addEventListener("click", pick, true);
		root.addEventListener("keydown", pick, true);

		// a date value opens a calendar step: the popup calendar would hang off the
		// screen and the text box would raise the keyboard over it
		const date_filter = (e) => {
			const input = this.sheet?.is_open && e.target.closest(".filter-field input");
			const filter =
				input && this.filters.find((f) => f.filter_edit_area[0].contains(input));
			return (
				["Date", "DateRange", "Datetime", "Time"].includes(filter?.field?.df.fieldtype) &&
				filter
			);
		};
		root.addEventListener(
			"pointerdown",
			(e) => {
				if (!date_filter(e)) return;
				e.target.setAttribute("inputmode", "none");
				e.preventDefault();
			},
			true
		);
		root.addEventListener(
			"click",
			(e) => {
				const filter = date_filter(e);
				if (!filter) return;
				e.preventDefault();
				e.stopPropagation();
				e.target.blur();
				if (filter.field.datepicker.visible) filter.field.datepicker.hide();
				this.pick_date_step(filter);
			},
			true
		);
	}

	pick_field_step(filter) {
		const combobox = filter.fieldselect.combobox;
		const current = combobox.get_value();
		const to_row = (option) => ({
			label: option.label,
			selected: option.value === current,
			onclick: () => {
				this.sheet.pop();
				if (option.value !== current) {
					combobox.set_value(option.value, { label: option.label, silent: false });
				}
				return false;
			},
		});
		// the picker's own search, so the sheet and the dropdown find the same fields
		const rows = (query) =>
			filter.fieldselect
				.get_combobox_options(query)
				.map((entry) =>
					entry.group
						? { group: entry.group, options: entry.options.map(to_row) }
						: to_row(entry)
				);
		const $search = $('<input type="search" class="form-control">')
			.attr({ placeholder: __("Search fields"), "aria-label": __("Search fields") })
			.on("input", () => this.sheet.set_options(rows($search.val())));
		this.sheet.push({
			title: __("Choose field"),
			header: $search,
			options: rows(),
		});
	}

	pick_date_step(filter) {
		const field = filter.field;
		const range = field.df.fieldtype === "DateRange";
		const time_only = field.df.fieldtype === "Time";
		// a time is set on sliders: Done applies, not the first tap
		const with_time = time_only || field.df.fieldtype === "Datetime";
		const calendar = document.createElement("div");
		calendar.className = "filter-calendar";
		// through the field's own picker, so the value is set as a popup pick sets it
		const apply = (dates) => {
			this.sheet.pop();
			field.datepicker.selectDate(dates);
		};
		const picker = new AirDatepicker(calendar, {
			...field.datepicker_options,
			inline: true,
			position: undefined,
			// as on the field's own picker, Today (Now) picks; it doesn't only show the month
			buttons: field.today_text && [
				{
					content: field.today_text,
					onClick: (datepicker) =>
						datepicker.selectDate(field.get_now_date(), { updateTime: true }),
				},
			],
			onSelect: ({ date }) => {
				const dates = [].concat(date);
				if (with_time || (range && dates.length < 2)) return;
				apply(dates);
			},
		});
		frappe.ui.form.add_seconds_slider(picker);
		// the sliders don't say which is which
		const units = { hours: __("Hours"), minutes: __("Minutes"), seconds: __("Seconds") };
		$(calendar)
			.find(".air-datepicker-time--row input")
			.each((i, input) => input.parentElement.setAttribute("data-label", units[input.name]));
		// the value, not the popup's selection: a value restored on load never went through it
		const to_date = (value) => {
			if (time_only) {
				return frappe.datetime.moment_to_date_obj(moment(value, frappe.defaultTimeFormat));
			}
			return frappe.datetime.str_to_obj(
				with_time ? frappe.datetime.convert_to_user_tz(value) : value
			);
		};
		const current = [].concat(field.get_value() || []).filter(Boolean);
		picker.selectDate(current.map(to_date), { silent: true, updateTime: true });
		const done = () =>
			frappe.ui.button({
				label: __("Done"),
				variant: "solid",
				size: "md",
				onclick: () => {
					const [date] = picker.selectedDates;
					date ? apply(date) : this.sheet.pop();
				},
			});
		let title = __("Choose date");
		if (range) title = __("Choose dates");
		if (with_time) title = time_only ? __("Choose time") : __("Choose date and time");
		this.sheet.push({
			title,
			subtitle: filter.fieldselect.selected_label(),
			content: calendar,
			footer: with_time && done,
		});
	}

	// The sheet shows each filter as one line; the controls of the one being edited
	// are borrowed into an Edit filter step and put back when the list shows again.
	get_sheet_content() {
		this.get_popover_content();
		this.$sheet_rows = $('<div class="filter-sheet-rows"></div>');
		return $('<div class="filter-sheet"></div>').append(this.$sheet_rows, this.wrapper)[0];
	}

	render_sheet_rows() {
		this.return_edited_row();
		if (!this.$sheet_rows) return;
		const filters = this.filters.filter((f) => f.field);
		this.$sheet_rows.empty();
		if (!filters.length) {
			this.$sheet_rows.append(
				$('<p class="filter-sheet-empty"></p>').text(__("No filters applied"))
			);
			return;
		}
		filters.forEach((filter) => this.$sheet_rows.append(this.make_sheet_row(filter)));
		// a Link value (a toolbar filter just restored) sets asynchronously; redraw once it lands
		this.awaited_values = this.awaited_values || new WeakSet();
		const pending = filters
			.map((f) => f._filter_value_set)
			.filter((p) => p && !this.awaited_values.has(p));
		pending.forEach((p) => this.awaited_values.add(p));
		if (pending.length) {
			Promise.allSettled(pending).then(() => {
				if (this.sheet?.is_open && !this.editing) this.render_sheet_rows();
			});
		}
	}

	make_sheet_row(filter) {
		const $row = $(`<div class="filter-sheet-row">
			<button type="button" class="filter-sheet-row__edit">
				<span class="filter-sheet-row__field"></span>
				<span class="filter-sheet-row__rule"><span class="filter-sheet-row__condition"></span> <span class="filter-sheet-row__value"></span></span>
			</button>
		</div>`);
		const value = this.get_sheet_value(filter);
		$row.find(".filter-sheet-row__field").text(
			filter.fieldselect.selected_label() ||
				__(filter.field.df.label, null, filter.field.df.parent)
		);
		$row.find(".filter-sheet-row__condition").text(
			filter.get_condition_label(filter.get_condition())
		);
		$row.find(".filter-sheet-row__value")
			.text(value || __("No value"))
			.toggleClass("filter-sheet-row__value--empty", !value);
		$row.find(".filter-sheet-row__edit").on("click", () => this.edit_sheet_filter(filter));
		$row.append(
			frappe.ui.button({
				icon: "x",
				variant: "ghost",
				title: __("Remove filter"),
				onclick: () => {
					filter.remove();
					filter.on_change();
					this.render_sheet_rows();
				},
			})
		);
		return $row;
	}

	// the value as text: "Paid", "Acme, Globex", "01-01-2026 to 31-01-2026"
	get_sheet_value(filter) {
		// a like row as typed: "%todo" (ends with) is not "todo" (contains)
		let value = filter.get_condition().includes("like")
			? filter.field.get_value()
			: filter.get_selected_value();
		const values = [].concat(value ?? []).filter((v) => v !== "" && v != null);
		const label = values.length === 1 && filter.get_selected_label();
		if (label) return label;
		// a Select reads as its option's label ("Last 7 Days"), not the stored value
		if (filter.field.df.fieldtype === "Select") {
			const option = filter.field.$input?.find("option:selected").text();
			if (option) return option;
		}
		// an "In" on a Select field holds the same options, translated the same way
		if (filter.field.df.original_type === "Select") {
			return values.map((v) => __(v)).join(", ");
		}
		// a range's field is a DateRange, which the formatter leaves as stored
		const is_range = filter.field.df.fieldtype === "DateRange";
		const texts = values.map((v) =>
			is_range
				? frappe.datetime.str_to_user(v)
				: strip_html(frappe.ui.filter_utils.get_formatted_value(filter.field, v))
		);
		if (filter.get_condition() === "Between" && texts.length === 2) {
			return __("{0} to {1}", texts);
		}
		return texts.join(", ");
	}

	add_sheet_filter() {
		const filter = this.add_new_filter({ open_picker: false });
		this.edit_sheet_filter(filter, { is_new: true });
	}

	edit_sheet_filter(filter, { is_new = false } = {}) {
		if (!this.$sheet_edit) {
			this.$sheet_edit = $(
				'<div class="filter-area filter-sheet-edit"><div class="filter-edit-area"></div></div>'
			);
			this.intercept_row_pickers(this.$sheet_edit[0]);
		}
		this.return_edited_row();
		const $area = filter.filter_edit_area;
		const placeholder = document.createComment("");
		$area.before(placeholder);
		this.editing = { filter, placeholder };
		$area.find(".fieldname-select-area").attr("data-label", __("Field"));
		$area.find(".filter-condition").attr("data-label", __("Condition"));
		$area.find(".filter-field-area").attr("data-label", __("Value"));
		this.$sheet_edit.find(".filter-edit-area").append($area);
		this.sheet.push({
			title: is_new ? __("New filter") : __("Edit filter"),
			content: this.$sheet_edit[0],
			footer: () => [
				// a new filter has nothing to remove yet: Back leaves it
				!is_new &&
					frappe.ui.button({
						label: __("Remove"),
						variant: "ghost",
						theme: "red",
						size: "md",
						onclick: () => {
							filter.remove();
							filter.on_change();
							this.sheet.pop();
						},
					}),
				frappe.ui.button({
					label: __("Done"),
					variant: "solid",
					size: "md",
					onclick: () => this.sheet.pop(),
				}),
			],
		});
	}

	// puts the borrowed controls back in their place among the rows; a removed filter stays out
	return_edited_row() {
		if (!this.editing) return;
		const { filter, placeholder } = this.editing;
		this.editing = null;
		if (filter.filter_edit_area.parent().length && placeholder.parentNode) {
			placeholder.replaceWith(filter.filter_edit_area[0]);
		}
		placeholder.remove();
	}

	pick_condition_step(filter) {
		const options = filter.get_condition_options().map((option) => ({
			...option,
			onclick: () => {
				this.sheet.pop();
				option.onclick();
				return false;
			},
		}));
		const subtitle = filter.field ? filter.fieldselect.selected_label() : "";
		this.sheet.push({ title: __("Condition"), subtitle, options });
	}

	set_clear_all_filters_event() {
		if (!this.filter_x_button) return;

		this.filter_x_button.on("click", () => this.clear_all());
	}

	clear_all() {
		this.toggle_empty_filters(true);
		if (this.toolbar) {
			// the host clears its boxes and this FilterGroup together
			this.toolbar.clear();
		} else {
			// no boxes: clear this FilterGroup and tell its host
			this.clear_filters();
			this.on_change();
		}
		this.update_filter_button();
	}

	// rows go in before the panel is measured, so it opens at its final size
	get_popover_content() {
		this.sync_standard_rows();
		if (!this.filters.length) this.add_new_filter({ open_picker: false });
		return this.wrapper[0];
	}

	// the toolbar's filters show as rows too, while the toolbar box stays their home
	sync_standard_rows() {
		if (!this.toolbar) return;
		this.drop_standard_rows();
		const own = this.filters.slice();
		const rows = this.toolbar
			.get_standard_filters()
			.map(([doctype, fieldname, condition, value]) => {
				// a like box's own text, so the wildcards stay where the user typed them
				if (condition === "like") {
					value = this.toolbar.get_standard_field(fieldname).get_value();
				}
				const filter = this._push_new_filter(doctype, fieldname, condition, value);
				// a field the picker doesn't offer: no row, and the box keeps its filter
				if (!filter.field) return null;
				filter.standard_field = fieldname;
				return filter;
			})
			.filter(Boolean);
		// in the order they were added, wherever they live; a box filled meanwhile comes last
		this.order_filters([...own, ...rows].filter((f) => f.field).map((f) => f.get_value()));
		const position = (f) => {
			const i = this.filter_order.indexOf(
				filter_key([f.fieldselect.selected_doctype, f.field?.df.fieldname])
			);
			return i === -1 ? this.filter_order.length : i;
		};
		this.filters = [...rows, ...own].sort((a, b) => position(a) - position(b));
		this.filters.forEach((f) => f.filter_edit_area.appendTo(f.filter_edit_area.parent()));
		rows.length && this.toggle_empty_filters(false);
		// a Type set in the toolbar turns a Dynamic Link row into a record picker
		this.refresh_dynamic_link_filters();
		this.refresh_prefixes();
	}

	// the fields filtered on, in the order they were added: the panel and the saved filters keep it
	order_filters(filters, prune = false) {
		const keys = filters.map(filter_key);
		const order = (this.filter_order || []).filter((k) => !prune || keys.includes(k));
		keys.forEach((k) => !order.includes(k) && order.push(k));
		this.filter_order = order;
		return filters
			.slice()
			.sort((a, b) => order.indexOf(filter_key(a)) - order.indexOf(filter_key(b)));
	}

	drop_standard_rows() {
		this.order_filters(this.filters.filter((f) => f.field).map((f) => f.get_value()));
		this.filters.filter((f) => f.standard_field).forEach((f) => f.remove());
		this.filters = this.filters.filter((f) => !f.standard_field);
	}

	sync_rows_to_toolbar() {
		this.filters.forEach((f) => this.adopt_toolbar_row(f));
		this.filters.filter((f) => f.standard_field).forEach((f) => this.sync_to_toolbar(f));
	}

	// a row can live in the toolbar box of its own field, by the rule the list loads filters with
	fits_toolbar_box(filter, fieldname) {
		if (!this.toolbar || !this.is_complete(filter)) return false;
		if (filter.field.df.fieldname !== fieldname) return false;
		if (filter.fieldselect.selected_doctype !== this.doctype) return false;
		return frappe.ui.FilterGroup.fits_box(
			this.toolbar.get_standard_field(fieldname),
			filter.get_condition(),
			filter.get_selected_value()
		);
	}

	// a new row on a field whose toolbar box is empty is that box's filter, as it is after a reload
	adopt_toolbar_row(filter) {
		const fieldname = filter.field?.df.fieldname;
		if (filter.standard_field || !fieldname) return;
		if (this.filters.some((f) => f.standard_field === fieldname)) return;
		if (!this.fits_toolbar_box(filter, fieldname)) return;
		if (this.toolbar.get_standard_field(fieldname).get_value()) return;
		filter.standard_field = fieldname;
	}

	// write a toolbar row back to its box; once the box can't hold it, it becomes a panel filter
	sync_to_toolbar(filter) {
		const box = this.toolbar.get_standard_field(filter.standard_field);

		if (this.fits_toolbar_box(filter, filter.standard_field)) {
			const condition = filter.get_condition();
			// a like row's text as typed: the box adds the wildcards itself
			const box_value =
				condition === "like" ? filter.field.get_value() : filter.get_selected_value();
			// the box refreshes the list on every set, changed or not
			const box_condition = box.df.match_type || box.df.condition || "=";
			if (box_condition === condition && box.get_value() == box_value) return;
			box.df.match_type = condition;
			// text boxes show which of equals and like they match by
			box.$wrapper
				.find(".match-type-dropdown-btn")
				.html(frappe.utils.icon(condition === "=" ? "equal" : "equal-approximately"));
			box.set_value(box_value);
			return;
		}

		filter.standard_field = null;
		if (box.get_value()) box.set_value("");
		this.apply_changes();
	}

	on_popover_open(popover) {
		this.applied_filters = JSON.stringify(this.get_filters());
		const only_row = this.filters.length === 1 && this.filters[0];
		if (only_row && only_row.is_empty()) {
			this.after_enter(popover.panel, () => only_row.fieldselect.open());
		}
	}

	// opened mid enter-animation, the picker lines up with a trigger that is still scaling in
	after_enter(panel, fn) {
		let done = false;
		const run = () => {
			if (done || !this.is_popover_open()) return;
			done = true;
			fn();
		};
		panel.addEventListener("animationend", run, { once: true });
		setTimeout(run, 200);
	}

	hide_popover() {
		this.popover?.close("owner");
	}

	is_popover_open() {
		return !!this.popover?.is_open;
	}

	toggle_empty_filters(show) {
		this.wrapper && this.wrapper.find(".empty-filters").toggleClass("hidden", !show);
	}

	apply() {
		this.update_filters();
		this.applied_filters = JSON.stringify(this.get_filters());
		this.on_change();
	}

	// the same filters again refresh nothing, so opening and closing is free
	apply_changes() {
		const filters = JSON.stringify(this.get_filters());
		if (filters === this.applied_filters) return;
		this.applied_filters = filters;
		this.update_filter_button();
		this.on_change();
	}

	update_filter_button() {
		if (!this.filter_button) return;

		const standard = this.toolbar?.get_standard_filters().length || 0;
		const count = this.get_filters().length + standard;
		const $label = this.filter_button.find(".filter-label");
		$label.text(count).toggleClass("hidden", !count);
		// a host's own button (a dashboard chart) has no count: it shows applied as develop did
		if (!$label.length) this.filter_button.toggleClass("btn-primary-light", count > 0);
		// the clear button only shows, and joins the filter button, when there is something to clear
		if (this.filter_x_button) {
			this.filter_button.toggleClass("rounded-se-none rounded-ee-none", count > 0);
			this.filter_x_button.toggleClass("hidden", !count);
		}
		let title = __("Filter");
		if (count)
			title = count === 1 ? __("1 filter applied") : __("{0} filters applied", [count]);
		this.filter_button.attr("title", title);
	}

	set_filter_events() {
		this.wrapper.find(".add-filter").on("click", () => this.add_new_filter());

		this.wrapper.find(".clear-filters").on("click", () => {
			this.toggle_empty_filters(true);
			if (this.toolbar) {
				// the toolbar boxes are cleared too
				const had_filters = this.get_filters().length;
				this.toolbar.clear().then(() => had_filters && this.on_change());
			} else {
				this.filters.forEach((f) => f.remove());
				this.filters = [];
				this.apply_changes();
			}
			this.hide_popover();
		});
	}

	// a row with no field yet; its picker opens so the first click lands on a field
	add_new_filter({ open_picker = true } = {}) {
		this.toggle_empty_filters(false);
		// a removed row has no field either, but it's no longer in the panel
		let filter = this.filters.find((f) => f.is_empty() && f.filter_edit_area.parent().length);
		if (!filter) {
			filter = this._push_new_filter(this.doctype, null);
			this.refresh_prefixes();
		}
		if (open_picker) {
			this.sheet?.is_open ? this.pick_field_step(filter) : filter.fieldselect.open();
		}
		return filter;
	}

	add_filters(filters) {
		let promises = [];

		for (const filter of filters) {
			promises.push(() => this.add_filter(...filter));
		}

		return frappe.run_serially(promises).then(() => {
			this.update_filters();
			// set from outside (saved view, route): the host refreshes for these itself
			this.applied_filters = JSON.stringify(this.get_filters());
		});
	}

	add_filter(doctype, fieldname, condition, value) {
		if (!fieldname) return Promise.resolve();
		// adds a new filter, returns true if filter has been added

		if (!this.validate_args(doctype, fieldname)) return false;
		let args = [doctype, fieldname, condition, value];
		const promise = this.push_new_filter(args);
		this.toggle_empty_filters(false);
		this.refresh_prefixes();
		return promise && promise.then ? promise : Promise.resolve();
	}

	validate_args(doctype, fieldname) {
		if (
			doctype &&
			fieldname &&
			!frappe.meta.has_field(doctype, fieldname) &&
			frappe.model.is_non_std_field(fieldname)
		) {
			frappe.msgprint({
				message: __("Invalid filter: {0}", [fieldname.bold()]),
				indicator: "red",
			});

			return false;
		}
		return true;
	}

	push_new_filter(args) {
		// args: [doctype, fieldname, condition, value]
		if (this.filter_exists(args)) return;

		let filter = this._push_new_filter(...args);

		if (filter && filter.value) {
			return filter._filter_value_set; // internal promise
		}
	}

	_push_new_filter(doctype, fieldname, condition, value) {
		let filter;
		let args = {
			parent: this.wrapper,
			parent_doctype: this.doctype,
			doctype: doctype,
			_parent_doctype: this.parent_doctype,
			fieldname: fieldname,
			condition: condition,
			value: value,
			on_change: (update) => {
				if (update) this.update_filters();
				this.refresh_dynamic_link_filters();
				this.refresh_prefixes();
				if (this.staged) return;
				filter && this.adopt_toolbar_row(filter);
				if (filter?.standard_field) return this.sync_to_toolbar(filter);
				this.apply_changes();
			},
			on_enter: () => this.hide_popover(),
			filter_list: this.base_list || this,
		};

		filter = new frappe.ui.Filter(args);
		this.filters.push(filter);
		return filter;
	}

	// "Where" on the first row, "And" on the rest
	refresh_prefixes() {
		const rows = this.filters.filter((f) => f.filter_edit_area.parent().length);
		rows.forEach((f, i) => f.set_prefix(i === 0 ? __("Where") : __("And")));
	}

	get_filter_value(fieldname) {
		let filter_obj = this.filters.find((f) => f.fieldname == fieldname) || {};
		return filter_obj.value;
	}

	refresh_dynamic_link_filters() {
		if (!this.filters) return;

		this.filters.forEach((f) => {
			if (!f.field || f.field.df.original_type !== "Dynamic Link") return;
			if (!f.link_friendly_conditions.has(f.get_condition())) return;

			f.set_field(f.field.df.parent, f.field.df.fieldname, null, f.get_condition());
		});
	}

	filter_exists(filter_value) {
		// filter_value of form: [doctype, fieldname, condition, value]
		return this.filters
			.filter((f) => f.field)
			.some((f) => {
				let f_value = f.get_value();
				if (filter_value.length === 2) {
					return filter_value[0] === f_value[0] && filter_value[1] === f_value[1];
				}
				return frappe.utils.arrays_equal(f_value.slice(0, 4), filter_value.slice(0, 4));
			});
	}

	// a row counts once it has a field and a value
	is_complete(filter) {
		if (!filter.field) return false;
		const value = filter.get_selected_value();
		return value != null && value !== "" && !(Array.isArray(value) && !value.length);
	}

	// toolbar rows are left out: the list reads those from the toolbar boxes
	get_filters() {
		// while the sheet holds edits, the list (refreshed for any reason) reads what's applied
		if (this.staged) return JSON.parse(this.applied_filters || "[]");
		return this.filters
			.filter((f) => !f.standard_field && this.is_complete(f))
			.map((f) => f.get_value());
	}

	update_filters() {
		this.filters.map((f) => !this.is_complete(f) && f.remove());
		this.filters = this.filters.filter((f) => this.is_complete(f));
		this.refresh_prefixes();
		this.update_filter_button();
		this.filters.length === 0 && this.toggle_empty_filters(true);
	}

	clear_filters() {
		this.filters.map((f) => f.remove(true));
		this.filters = [];
		this.applied_filters = "[]";
		this.update_filter_button();
	}

	get_filter(fieldname) {
		return this.filters.filter((f) => {
			return f.field && f.field.df.fieldname == fieldname;
		})[0];
	}

	get_filter_area_template() {
		const $area = $(`
			<div class="filter-area">
				<div class="filter-edit-area">
					<div class="empty-filters text-ink-gray-5">
						${__("No filters selected")}
					</div>
				</div>
				<div class="filter-action-buttons flex items-center justify-between gap-2"></div>
			</div>`);
		$area.find(".filter-action-buttons").append(
			frappe.ui.button({
				label: __("Add filter"),
				icon: "plus",
				css_class: "add-filter",
			}),
			frappe.ui.button({
				label: __("Clear all"),
				variant: "ghost",
				css_class: "clear-filters text-ink-gray-6",
			})
		);
		return $area;
	}

	get_filters_as_object() {
		return this.get_filters().reduce((acc, filter) => {
			return Object.assign(acc, {
				[filter[1]]: [filter[2], filter[3]],
			});
		}, {});
	}

	add_filters_to_filter_group(filters) {
		if (filters && filters.length) {
			this.toggle_empty_filters(false);
			filters.forEach((filter) => {
				this.add_filter(filter[0], filter[1], filter[2], filter[3]);
			});
		}
	}

	add(filters, refresh = true) {
		if (!filters || (Array.isArray(filters) && filters.length === 0)) return Promise.resolve();

		if (typeof filters[0] === "string") {
			// passed in the format of doctype, field, condition, value
			const filter = Array.from(arguments);
			filters = [filter];
		}

		filters = filters.filter((f) => {
			return !this.exists(f);
		});

		const { non_standard_filters, promise } = this.set_standard_filter(filters);

		return promise
			.then(() => {
				return (
					non_standard_filters.length > 0 &&
					this.filter_list.add_filters(non_standard_filters)
				);
			})
			.then(() => {
				refresh && this.list_view.refresh();
			});
	}
};

// Searchable field picker for filters: a combobox over the doctype's own and
// standard fields, with each child table's fields in a group of their own.
frappe.ui.FieldSelect = class FieldSelect {
	// opts parent, doctype, parent_doctype, filter_fields, with_blank, select, placeholder, label
	constructor(opts) {
		$.extend(this, opts);
		this.fields_by_name = {};
		this.options = [];

		if (this.filter_fields) {
			for (const df of this.filter_fields) this.add_field_option(df);
		} else {
			this.build_options();
		}

		this.combobox = new frappe.ui.Combobox({
			value_input: true,
			label: this.label || __("Field"),
			placeholder: this.placeholder || __("Select field"),
			search_placeholder: __("Search"),
			clear_button: false,
			tab_selects: () => this.combobox.opts.hide_search,
			hide_search: this.options.length <= 8,
			// narrowed here, by label and fieldname: every value starts with the
			// doctype, so the doctype's own name would match all of them
			options: (query) => this.get_combobox_options(query),
			on_change: (value) => this.on_pick(value),
			on_close: (reason) => this.on_close(reason),
		});
		// Shift+Tab goes back, so it keeps the field as it was (read before the combobox closes)
		this.combobox.trigger_el.addEventListener(
			"keydown",
			(e) => (this.shift_tab = e.shiftKey),
			true
		);
		// the trigger keeps the old `$input` name; focus() focuses the field's input
		this.$input = this.combobox.$trigger.appendTo(this.parent);
		this.input_class && this.$input.addClass(this.input_class);
	}

	// an exact field label typed in the field is kept on Tab; a click away never changes a filter
	on_close(reason) {
		const forward_tab = reason === "tab" && !this.shift_tab;
		const match = forward_tab && this.combobox.match_option(this.combobox.query);
		// after the Tab's own focus move, so the row's next field gets focus
		if (match) setTimeout(() => this.combobox.select(match));
	}

	on_pick(value) {
		const item = this.options.find((o) => o.value === value);
		// Backspace clears the picker, but a row keeps its field until another is picked
		if (!item) return this.set_value(this.selected_doctype, this.selected_fieldname);
		this.selected_doctype = item.doctype;
		this.selected_fieldname = item.fieldname;
		// outside its group a child table's field needs its table: "Cost Center (Items)"
		if (item.group) this.combobox.set_value(item.value, { label: this.get_label(item) });
		this.select && this.select(item.doctype, item.fieldname);
	}

	get_label(item) {
		return item.group ? `${item.label} (${item.group})` : item.label;
	}

	selected_label() {
		const item = this.options.find(
			(o) => o.doctype === this.selected_doctype && o.fieldname === this.selected_fieldname
		);
		return item ? this.get_label(item) : "";
	}

	// loose rows first (the doctype's own fields), then one group per child table
	get_combobox_options(query = "") {
		const q = query.trim().toLowerCase();
		// a table's name finds its fields too
		const shown = this.options.filter(
			(o) =>
				!q || `${o.label} ${o.fieldname || ""} ${o.group || ""}`.toLowerCase().includes(q)
		);
		const main = shown.filter((o) => !o.group);
		const groups = [...new Set(shown.filter((o) => o.group).map((o) => o.group))];
		return [
			...main,
			...groups.map((group) => ({
				group,
				options: shown.filter((o) => o.group === group),
			})),
		];
	}

	get_value() {
		return this.selected_doctype
			? this.selected_doctype + "." + this.selected_fieldname
			: null;
	}

	val(value) {
		if (value === undefined) {
			return this.get_value();
		} else {
			this.set_value(value);
		}
	}

	clear() {
		this.selected_doctype = null;
		this.selected_fieldname = null;
		this.combobox.set_value(null);
	}

	set_value(doctype, fieldname) {
		this.clear();
		if (!doctype) return;

		// old style
		if (doctype.indexOf(".") !== -1) {
			const parts = doctype.split(".");
			doctype = parts[0];
			fieldname = parts[1];
		}

		const item = this.options.find((o) => o.doctype === doctype && o.fieldname === fieldname);
		if (!item) return;
		this.selected_doctype = doctype;
		this.selected_fieldname = fieldname;
		this.combobox.set_value(item.value, { label: this.get_label(item) });
	}

	focus() {
		this.combobox.focus();
	}

	open() {
		this.combobox.open({ motion: "instant" });
	}

	build_options() {
		const me = this;
		me.table_fields = [];
		let std_filters = $.map(frappe.model.std_fields, function (d) {
			const opts = { parent: me.doctype };
			if (d.fieldname == "name") opts.options = me.doctype;
			return $.extend(copy_dict(d), opts);
		});

		// add parenttype column
		const doctype_obj = frappe.get_meta(me.doctype);
		if (doctype_obj && cint(doctype_obj.istable)) {
			std_filters = std_filters.concat([
				{
					fieldname: "parent",
					fieldtype: "Data",
					label: "Parent",
					parent: me.doctype,
				},
			]);
		}

		// blank
		if (this.with_blank) {
			this.options.push({
				label: "",
				value: "",
			});
		}

		// main table, ID first
		const main_table_fields = std_filters.concat(frappe.meta.docfield_list[me.doctype]);
		const sorted = frappe.utils.sort(main_table_fields, "label", "string");
		const id_index = sorted.findIndex((df) => df.fieldname == "name");
		if (id_index > 0) sorted.unshift(...sorted.splice(id_index, 1));
		$.each(sorted, function (i, df) {
			if (df.is_virtual) {
				return;
			}

			const doctype =
				frappe.get_meta(me.doctype).istable && me.parent_doctype
					? me.parent_doctype
					: me.doctype;

			// show fields where user has read access and if report hide flag is not set
			if (frappe.perm.has_perm(doctype, df.permlevel, "read")) me.add_field_option(df);
		});

		// child tables
		$.each(me.table_fields, function (i, table_df) {
			if (table_df.options && !table_df.is_virtual) {
				let child_table_fields = [].concat(frappe.meta.docfield_list[table_df.options]);

				if (table_df.fieldtype === "Table MultiSelect") {
					const link_field = frappe.meta
						.get_docfields(table_df.options)
						.find((df) => df.fieldtype === "Link");
					child_table_fields = link_field ? [link_field] : [];
				}

				$.each(frappe.utils.sort(child_table_fields, "label", "string"), function (i, df) {
					const doctype =
						frappe.get_meta(me.doctype).istable && me.parent_doctype
							? me.parent_doctype
							: me.doctype;

					// show fields where user has read access and if report hide flag is not set
					if (frappe.perm.has_perm(doctype, df.permlevel, "read"))
						me.add_field_option(df, table_df);
				});
			}
		});
	}

	add_field_option(df, table_df) {
		const me = this;

		if (df.fieldname == "docstatus" && !frappe.model.is_submittable(me.doctype)) return;

		if (frappe.model.table_fields.includes(df.fieldtype)) {
			me.table_fields.push(df);
			return;
		}

		let label = null;
		let table = null;
		let group = null;

		if (me.doctype && df.parent == me.doctype) {
			label = __(df.label, null, df.parent);
			table = me.doctype;
		} else if (table_df) {
			// a child table's field: grouped under the table's label
			label = __(df.label, null, df.parent);
			table = df.parent;
			group = table_df.label ? __(table_df.label) : __(df.parent);
		} else {
			label = __(df.label, null, df.parent) + " (" + __(df.parent) + ")";
			table = df.parent;
		}

		if (
			frappe.model.no_value_type.indexOf(df.fieldtype) == -1 &&
			!(me.fields_by_name[df.parent] && me.fields_by_name[df.parent][df.fieldname])
		) {
			this.options.push({
				label: label,
				value: table + "." + df.fieldname,
				fieldname: df.fieldname,
				doctype: df.parent,
				group: group,
			});
			if (!me.fields_by_name[df.parent]) me.fields_by_name[df.parent] = {};
			me.fields_by_name[df.parent][df.fieldname] = df;
		}
	}
};
