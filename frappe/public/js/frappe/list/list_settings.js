import { TAG_COLUMN, is_tag_field, with_tag_field } from "./tag_column";

export default class ListSettings {
	constructor({ listview, doctype, meta, settings }) {
		if (!doctype) {
			frappe.throw("DocType required");
		}

		this.listview = listview;
		this.doctype = doctype;
		this.meta = meta;
		this.settings = settings;
		this.dialog = null;
		this.fields =
			this.settings && this.settings.fields ? JSON.parse(this.settings.fields) : [];
		this.subject_field = null;
		this.max_number_of_fields = 50;

		frappe.model.with_doctype("List View Settings", () => {
			this.make();
			this.get_listview_fields(meta);
			this.setup_fields();
			this.setup_remove_fields();
			this.add_new_fields();
			this.show_dialog();
		});
	}

	show_descriptions_as_tooltips() {
		this.dialog.fields_list
			.filter((field) => field.df.fieldtype === "Check" && field.df.description)
			.forEach((field) => {
				field.$wrapper.find(".help-box").hide();
				const hint = __(field.df.description, null, field.df.parent);
				const $icon = $(`<span class="ml-1 text-muted" tabindex="0" role="img"></span>`)
					.attr("aria-label", hint)
					.append(frappe.utils.icon("info", "xs"))
					.on("click", (e) => e.preventDefault());
				field.$input.attr("aria-label", $(field.label_area).text());
				$(field.label_area).append(
					frappe.ui.tooltip($icon, {
						text: hint,
						delay: 0,
						side: "bottom",
					})
				);
			});
	}

	make() {
		let me = this;

		let list_view_settings = frappe.get_meta("List View Settings");

		me.dialog = new frappe.ui.Dialog({
			title:
				me.doctype === "List View Settings"
					? __("List View Settings")
					: __("{0} List View Settings", [__(me.doctype)]),
			fields: list_view_settings.fields,
		});
		me.dialog.set_values(me.settings);
		me.show_tags = me.settings.show_tags;
		me.dialog.fields_dict.show_tags.df.onchange = () => {
			me.show_tags = me.dialog.get_value("show_tags");
			me.dialog.$wrapper
				.find(`.fields_order[data-fieldname="${TAG_COLUMN}"]`)
				.toggleClass("hide", !me.show_tags);
		};
		me.show_descriptions_as_tooltips();

		// Collapse the unlabelled section that wraps fields_html — it adds
		// an empty section-head + default section-body margins with no content.
		const $fields_section = me.dialog.$wrapper.find('[data-fieldname="section_break_evqq"]');
		$fields_section.find(".section-head").hide();
		$fields_section.find("> .section-body").css({ "margin-top": 0, "padding-top": 0 });

		me.dialog.set_primary_action(__("Save"), (values) => {
			me.update_fields();
			// update_fields() populates me.fields synchronously but set_value() is async,
			// so bypass the dialog model and use me.fields directly.
			values.fields = JSON.stringify(me.fields);

			frappe.show_alert({
				message: __("Saving"),
				indicator: "green",
			});

			if (
				me.listview.list_filter?.active_layout_name &&
				me.listview.list_filter.active_layout_name !== "default_layout"
			) {
				const layout = me.listview.list_filter.get_active_layout();
				if (layout && me.listview.list_filter.can_edit_layout(layout)) {
					me.listview.list_filter
						.update_layout_columns(layout, me.fields, { debounce: false })
						.then(async () => {
							// setup_columns is async (may load linked doctype meta for
							// link-title columns); wait before rendering the header.
							await me.listview.setup_columns(me.fields);
							me.listview.render_header(true);
							me.listview.apply_column_widths?.();
							me.dialog.hide();
						});
					return;
				}
			}

			frappe.call({
				method: "frappe.desk.doctype.list_view_settings.list_view_settings.save_listview_settings",
				args: {
					doctype: me.doctype,
					listview_settings: values,
					removed_listview_fields: me.removed_fields || [],
				},
				callback: function (r) {
					me.listview.refresh_columns(r.message.meta, r.message.listview_settings);
					me.dialog.hide();
				},
			});
		});
	}

	refresh() {
		let me = this;

		me.setup_fields();
		me.add_new_fields();
		me.setup_remove_fields();
	}

	show_dialog() {
		let me = this;

		if (!this.settings.fields) {
			me.update_fields();
		}

		if (!me.dialog.get_value("total_fields")) {
			let field_count = this.settings.total_fields;

			if (!field_count) {
				field_count = me.fields.length;
				if (field_count < 4) {
					field_count = 4;
				} else if (field_count > 10) {
					field_count = 10;
				}
			}

			me.dialog.set_value("total_fields", field_count);
		}

		me.dialog.show();
	}

	setup_fields() {
		function is_status_field(field) {
			return field.fieldname === "status_field";
		}

		let me = this;

		let fields_html = me.dialog.get_field("fields_html");
		let wrapper = fields_html.$wrapper[0];
		let fields = ``;

		const repeated_labels = get_repeated_labels(me.fields.map((f) => f.label));
		const columnByFieldname = {};
		me.listview.columns.forEach((col) => {
			if (col.df?.fieldname) columnByFieldname[col.df.fieldname] = col;
		});

		for (let idx in me.fields) {
			// the Tag row is not counted
			if (idx == parseInt(this.max_number_of_fields) + 1) {
				break;
			}
			let is_sortable = idx == 0 ? `` : `sortable`;
			let show_sortable_handle = idx == 0 ? `hide` : ``;
			let can_remove =
				idx == 0 || is_status_field(me.fields[idx]) || is_tag_field(me.fields[idx])
					? `hide`
					: `flex`;
			let hidden = is_tag_field(me.fields[idx]) && !me.show_tags;
			let label = __(me.fields[idx].label, null, me.doctype);
			if (repeated_labels.has(me.fields[idx].label))
				label += ` (${me.fields[idx].fieldname})`;
			let locked_hint = "";
			if (idx == 0) {
				locked_hint = __("{0} is always the first column.", [label]);
			} else if (is_status_field(me.fields[idx])) {
				locked_hint = __("{0} is always shown.", [label]);
			}

			fields += `
				<div class="control-input form-control fields_order ${is_sortable} flex ${hidden ? "hide" : ""}"
	 				style="margin-bottom: 5px; padding-bottom: 1.5px;"
	 				data-fieldname="${me.fields[idx].fieldname}"
	 				data-label="${me.fields[idx].label}"
	 				data-type="${me.fields[idx].type}">

					<div class="row flex-fill items-center">
						<div class="col-1 flex items-center justify-center px-1">
							${frappe.utils.icon("grip", "xs", "", "", "sortable-handle " + show_sortable_handle)}
						</div>

						<div class="col flex items-center px-0"
							${locked_hint ? `title="${frappe.utils.escape_html(locked_hint)}"` : ""}>
							${label}
						</div>

						<div class="col-2">
							<input
								inputmode="numeric"
								autocomplete="number"
								class="form-control text-right"
								data-fieldname="${me.fields[idx].fieldname}"
								style="background-color: var(--modal-bg); height: 22px;"
								value="${
									cint(me.fields[idx].width) ||
									cint(columnByFieldname[me.fields[idx].fieldname]?.df?.width) ||
									""
								}"
							>
						</div>

						<div class="col-1 flex items-center justify-center px-0">
							<a class="text-muted remove-field items-center ${can_remove}"
							   data-fieldname="${me.fields[idx].fieldname}">
								${frappe.utils.icon("x", "xs")}
							</a>
						</div>
					</div>
				</div>`;
		}

		fields_html.html(`
			<div class="form-group">
				<div class="text-right mb-1">
					<a class="add-new-fields text-muted" style="font-size: var(--text-xs); white-space: nowrap;">
						${__("+ Add / Remove Fields")}
					</a>
				</div>
				<div class="row flex-fill px-1 mb-1" style="font-size: var(--text-xs); color: var(--text-muted);">
					<div class="col-1"></div>
					<div class="col px-0">
						<label class="control-label mb-0" style="padding-right: 0; font-size: var(--text-xs);">${__(
							"Fields"
						)}</label>
					</div>
					<div class="col-2 text-right pr-2" style="white-space: nowrap;">
						${__("Width (px)")}
						<span
							class="ml-1"
							title="${__("You can also drag column borders directly in the list view to resize")}"
							style="cursor: help;"
						>${frappe.utils.icon("info", "xs")}</span>
					</div>
					<div class="col-1"></div>
				</div>
				<div class="control-input-wrapper">
				${fields}
				</div>
			</div>
		`);

		new Sortable(wrapper.getElementsByClassName("control-input-wrapper")[0], {
			handle: ".sortable-handle",
			draggable: ".sortable",
			onUpdate: () => {
				me.update_fields();
				me.refresh();
			},
		});
	}

	add_new_fields() {
		let me = this;

		let fields_html = me.dialog.get_field("fields_html");
		let add_new_fields = fields_html.$wrapper[0].getElementsByClassName("add-new-fields")[0];
		add_new_fields.onclick = () => me.column_selector();
	}

	setup_remove_fields() {
		let me = this;

		let fields_html = me.dialog.get_field("fields_html");
		let remove_fields = fields_html.$wrapper[0].getElementsByClassName("remove-field");

		for (let idx = 0; idx < remove_fields.length; idx++) {
			remove_fields.item(idx).onclick = () =>
				me.remove_fields(remove_fields.item(idx).getAttribute("data-fieldname"));
		}
	}

	remove_fields(fieldname) {
		let me = this;
		let existing_fields = me.fields.map((f) => f.fieldname);

		for (let idx in me.fields) {
			let field = me.fields[idx];

			if (field.fieldname == fieldname) {
				me.fields.splice(idx, 1);
				break;
			}
		}
		me.set_removed_fields(
			me.get_removed_listview_fields(
				me.fields.map((f) => f.fieldname),
				existing_fields
			)
		);
		me.refresh();
		me.update_fields();
	}

	update_fields() {
		let me = this;

		let fields_html = me.dialog.get_field("fields_html");
		let wrapper = fields_html.$wrapper[0];

		let fields_order = wrapper.getElementsByClassName("fields_order");
		me.fields = [];

		for (let idx = 0; idx < fields_order.length; idx++) {
			let el = fields_order.item(idx);
			let fieldname = el.getAttribute("data-fieldname");
			let width_input = el.querySelector(
				`input.form-control[data-fieldname="${fieldname}"]`
			);
			let width = width_input ? cint(width_input.value) : 0;
			let field = {
				fieldname: fieldname,
				label: __(el.getAttribute("data-label")),
			};
			if (width) field.width = width;
			me.fields.push(field);
		}

		me.dialog.set_value("fields", JSON.stringify(me.fields));
		me.dialog.get_value("fields");
	}

	column_selector() {
		let me = this;
		let field_order = me.fields.map((f) => f.fieldname);

		let d = new frappe.ui.Dialog({
			title: __("{0} Fields", [__(me.doctype)]),
			fields: [
				{
					label: __("Reset Fields"),
					fieldtype: "Button",
					fieldname: "reset_fields",
					click: () =>
						me.reset_listview_fields(d).then((fields) => (field_order = fields)),
				},
				{
					label: __("Select Fields (Up to {0})", [this.max_number_of_fields]),
					fieldtype: "MultiCheck",
					fieldname: "fields",
					options: me.get_doctype_fields(
						me.meta,
						me.fields.map((f) => f.fieldname)
					),
					columns: 2,
				},
			],
		});
		d.set_primary_action(__("Save"), (dialog_values) => {
			let values = frappe.utils.sort_by_order(dialog_values.fields, field_order);
			const previous = me.fields;

			me.set_removed_fields(
				me.get_removed_listview_fields(
					values,
					me.fields.map((f) => f.fieldname)
				)
			);

			me.fields = [];
			me.set_subject_field(me.meta);
			me.set_status_field();

			for (let idx in values) {
				let value = values[idx];

				if (me.fields.length === parseInt(this.max_number_of_fields)) {
					break;
				} else if (value != me.subject_field.fieldname) {
					let field = frappe.meta.get_docfield(me.doctype, value);
					if (field) {
						me.fields.push({
							label: __(field.label, null, me.doctype),
							fieldname: field.fieldname,
						});
					}
				}
			}

			me.fields = with_tag_field(me.fields, previous);
			me.refresh();
			me.dialog.set_value("fields", JSON.stringify(me.fields));
			d.hide();
		});
		d.show();
	}

	reset_listview_fields(dialog) {
		let me = this;

		return frappe
			.xcall(
				"frappe.desk.doctype.list_view_settings.list_view_settings.get_default_listview_fields",
				{
					doctype: me.doctype,
				}
			)
			.then((fields) => {
				let field = dialog.get_field("fields");
				field.df.options = me.get_doctype_fields(me.meta, fields);
				dialog.refresh();
				return fields;
			});
	}

	get_listview_fields(meta) {
		let me = this;

		if (!me.settings.fields) {
			me.set_list_view_fields(meta);
		} else {
			me.fields = JSON.parse(this.settings.fields);
			me.fields.forEach((f) => {
				const df = frappe.meta.get_docfield(me.doctype, f.fieldname);
				if (df) f.label = __(df.label, null, me.doctype);
			});
		}

		me.fields = with_tag_field(me.fields.uniqBy((f) => f.fieldname));
	}

	set_list_view_fields(meta) {
		let me = this;

		me.set_subject_field(meta);
		me.set_status_field();

		meta.fields.forEach((field) => {
			if (
				field.in_list_view &&
				!frappe.model.no_value_type.includes(field.fieldtype) &&
				me.subject_field.fieldname != field.fieldname
			) {
				me.fields.push({
					label: __(field.label, null, me.doctype),
					fieldname: field.fieldname,
				});
			}
		});
	}

	set_subject_field(meta) {
		let me = this;

		me.subject_field = {
			label: __("ID"),
			fieldname: "name",
		};

		if (meta.title_field) {
			let field = frappe.meta.get_docfield(me.doctype, meta.title_field.trim());

			me.subject_field = {
				label: __(field.label, null, me.doctype),
				fieldname: field.fieldname,
			};
		}

		me.fields.push(me.subject_field);
	}

	set_status_field() {
		let me = this;

		if (frappe.has_indicator(me.doctype)) {
			me.fields.push({
				type: "Status",
				label: __("Status"),
				fieldname: "status_field",
			});
		}
	}

	get_doctype_fields(meta, fields) {
		let multiselect_fields = [];

		meta.fields.forEach((field) => {
			if (!frappe.model.no_value_type.includes(field.fieldtype)) {
				multiselect_fields.push({
					label: __(field.label, null, field.doctype),
					value: field.fieldname,
					checked: fields.includes(field.fieldname),
				});
			}
		});

		const repeated_labels = get_repeated_labels(multiselect_fields.map((f) => f.label));
		multiselect_fields.forEach((f) => {
			if (repeated_labels.has(f.label)) f.label = `${f.label} (${f.value})`;
		});

		return multiselect_fields;
	}

	get_removed_listview_fields(new_fields, existing_fields) {
		let me = this;
		let removed_fields = [];

		if (frappe.has_indicator(me.doctype)) {
			new_fields.push("status_field");
		}

		existing_fields.forEach((column) => {
			if (!new_fields.includes(column)) {
				removed_fields.push(column);
			}
		});

		return removed_fields;
	}

	set_removed_fields(fields) {
		let me = this;

		if (me.removed_fields) {
			me.removed_fields = me.removed_fields.concat(fields);
		} else {
			me.removed_fields = fields;
		}
	}
}

function get_repeated_labels(labels) {
	return new Set(labels.filter((label, i) => labels.indexOf(label) !== i));
}
