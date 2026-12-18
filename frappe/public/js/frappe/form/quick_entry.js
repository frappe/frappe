frappe.provide("frappe.ui.form");

frappe.quick_edit = function (doctype, name) {
	if (!name) name = doctype; // single
	frappe.db.get_doc(doctype, name).then((doc) => {
		frappe.ui.form.make_quick_entry(doctype, null, null, doc);
	});
};

frappe.ui.form.make_quick_entry = (
	doctype,
	after_insert,
	init_callback,
	doc,
	force,
	skip_insert
) => {
	var trimmed_doctype = doctype.replace(/ /g, "");
	var controller_name = "QuickEntryForm";

	if (frappe.ui.form[trimmed_doctype + "QuickEntryForm"]) {
		controller_name = trimmed_doctype + "QuickEntryForm";
	}

	frappe.quick_entry = new frappe.ui.form[controller_name](
		doctype,
		after_insert,
		init_callback,
		doc,
		force,
		skip_insert
	);
	return frappe.quick_entry.setup();
};

frappe.ui.form.QuickEntryForm = class QuickEntryForm extends frappe.ui.Dialog {
	constructor(doctype, after_insert, init_callback, doc, force, skip_insert) {
		super({
			auto_make: false,
			sheet_on_mobile: true,
		});
		this.doctype = doctype;
		this.after_insert = after_insert;
		this.init_callback = init_callback;
		this.doc = doc;
		this.force = force ? force : false;
		this.skip_insert = skip_insert ? skip_insert : false;
		this.dialog = this; // for backward compatibility
		this.layout = this;
	}

	setup() {
		return new Promise((resolve) => {
			frappe.model.with_doctype(this.doctype, () => {
				this.check_quick_entry_doc();
				this.set_meta_and_mandatory_fields();

				if (this.is_quick_entry() || this.force) {
					this.render_dialog();
					resolve(this);
				} else {
					// no quick entry, open full form
					frappe.quick_entry = null;
					frappe
						.set_route("Form", this.doctype, this.doc.name)
						.then(() => resolve(this));
					// call init_callback for consistency
					if (this.init_callback) {
						this.init_callback(this.doc);
					}
				}
			});
		});
	}

	set_meta_and_mandatory_fields() {
		this.meta = frappe.get_meta(this.doctype);
		let fields = this.meta.fields;

		this.docfields = fields.filter((df) => {
			return (
				(df.reqd || df.allow_in_quick_entry) &&
				!df.read_only &&
				!df.is_virtual &&
				df.fieldtype !== "Tab Break"
			);
		});
	}

	check_quick_entry_doc() {
		if (!this.doc) {
			this.doc = frappe.model.get_new_doc(this.doctype, null, null, true);
		}
	}

	is_quick_entry() {
		if (this.meta.quick_entry != 1) {
			return false;
		}

		this.validate_for_prompt_autoname();

		if (this.has_child_table() || !this.docfields.length) {
			return false;
		}

		return true;
	}

	too_many_mandatory_fields() {
		if (this.docfields.length > 7) {
			// too many fields, show form
			return true;
		}
		return false;
	}

	has_child_table() {
		if (
			$.map(this.docfields, function (d) {
				return d.fieldtype === "Table" ? d : null;
			}).length
		) {
			// has mandatory table, quit!
			return true;
		}
		return false;
	}

	validate_for_prompt_autoname() {
		if (this.meta.autoname && this.meta.autoname.toLowerCase() === "prompt") {
			this.docfields = [
				{
					fieldname: "__newname",
					label: __("{0} Name", [__(this.meta.name)]),
					reqd: 1,
					fieldtype: "Data",
				},
			].concat(this.docfields);
		}
	}

	get mandatory() {
		// Backwards compatibility
		console.warn("QuickEntryForm: .mandatory is deprecated, use .docfields instead");
		return this.docfields;
	}

	set mandatory(value) {
		// Backwards compatibility
		console.warn("QuickEntryForm: .mandatory is deprecated, use .docfields instead");
		this.docfields = value;
	}

	render_dialog() {
		var me = this;
		this.fields = this.docfields;
		this.title = this.get_title();
		super.make();
		this.register_primary_action();
		this.render_edit_in_full_page_link();
		this.setup_cmd_enter_for_save();

		this.onhide = () => {
			if (frappe.quick_entry === this) frappe.quick_entry = null;
		};
		// Each Add creates a new dialog. Detach after the transition so a caller
		// that retains this instance can still show it again with its handlers.
		this.on("hidden", () => {
			if (this.display || this.modal.is_shown || this.sheet) return;
			this.$wrapper.detach();
			for (const field of this.fields_list) field.release_datepicker?.();
		});
		this.on("show", () => {
			for (const field of this.fields_list) {
				if (field.release_datepicker && field.datepicker === null && field.$input) {
					field.set_datepicker();
					field.refresh();
				}
			}
		});

		this.show();
		this.refresh_dependency();
		this.set_defaults();

		if (this.init_callback) {
			this.init_callback(this);
		}
	}

	get_title() {
		if (this.title) {
			return this.title;
		} else if (this.meta.issingle) {
			return __(this.doctype);
		} else {
			return __("New {0}", [__(this.doctype)]);
		}
	}

	register_primary_action() {
		var me = this;
		this.set_primary_action(__("Save"), function (values) {
			if (me.dialog.working) {
				return;
			}
			me.dialog.working = true;
			if (me.skip_insert) {
				// Skip insert mode - just update the doc and trigger callbacks
				me.update_doc(values);
				me.dialog.animation_speed = "slow";
				me.dialog.hide();
				me.handle_after_callbacks();
			} else {
				// Normal insert mode
				me.insert(values).then(() => {
					let messagetxt = __("{1} saved", [
						__(me.doctype),
						frappe.utils.bold(me.doc.name),
					]);
					me.dialog.animation_speed = "slow";
					me.dialog.hide();
					if (frappe.route_hooks.after_save) {
						let route_callback = frappe.route_hooks.after_save;
						delete frappe.route_hooks.after_save;

						route_callback(me);
					}

					setTimeout(function () {
						frappe.show_alert(
							{
								message: messagetxt,
								indicator: "green",
							},
							3
						);
					}, 500);
				});
			}
		});
	}

	handle_after_callbacks() {
		// Handle callbacks when skip_insert is true
		if (frappe._from_link) {
			frappe.ui.form.update_calling_link(this.doc);
		} else if (this.after_insert) {
			this.after_insert(this.doc);
		}
	}

	insert(values) {
		let me = this;
		return new Promise((resolve) => {
			me.update_doc(values);
			const draft = me.dialog.doc;
			const save =
				draft.__islocal || !draft.name
					? frappe.db.insert(draft)
					: frappe.db
							.set_value(me.doctype, draft.name, draft)
							.then(({ message }) => message);
			save.then(
				(doc) => {
					if (
						doc.docstatus === 0 &&
						frappe.model.can_submit(me.doctype) &&
						!frappe.model.has_workflow(me.doctype)
					) {
						frappe.run_serially([
							() => (me.dialog.working = true),
							() => {
								me.dialog.set_primary_action(__("Submit"), function () {
									me.submit(doc);
								});
							},
						]);
					} else {
						me.process_after_insert({ message: doc });
					}
					resolve(me.dialog.doc);
				},
				() => {
					if (!me.skip_redirect_on_error) {
						me.open_doc(true);
					}
				}
			).finally(() => {
				me.dialog.working = false;
			});
		});
	}

	submit(doc) {
		var me = this;
		const path = [doc.doctype, doc.name].map(encodeURIComponent).join("/");
		frappe.call({
			url: `/api/v2/document/${path}/method/submit/`,
			type: "POST",
			api_version: "v2",
			callback: function (r) {
				me.process_after_insert({ message: r.data });
				cur_frm && cur_frm.reload_doc();
			},
		});
	}

	process_after_insert(r) {
		// delete the old doc
		frappe.model.clear_doc(this.doc.doctype, this.doc.name);
		this.doc = r.message;

		if (frappe._from_link) {
			frappe.ui.form.update_calling_link(this.doc);
		} else if (this.after_insert) {
			this.after_insert(this.doc);
		} else {
			this.open_form_if_not_list();
		}
	}

	setup_cmd_enter_for_save() {
		var me = this;
		// ctrl+enter to save
		this.wrapper.keydown(function (e) {
			if ((e.ctrlKey || e.metaKey) && e.which == 13) {
				if (!frappe.request.ajax_count) {
					// not already working -- double entry
					me.dialog.get_primary_btn().trigger("click");
					e.preventDefault();
					return false;
				}
			}
		});
	}

	open_form_if_not_list() {
		if (this.meta.issingle) return;

		let route = frappe.get_route();
		let doc = this.doc;
		if (route && !(route[0] === "List" && route[1] === doc.doctype)) {
			frappe.run_serially([() => frappe.set_route("Form", doc.doctype, doc.name)]);
		}
	}

	update_doc(data = this.get_values(true)) {
		var me = this;
		$.each(data, function (key, value) {
			if (!is_null(value)) {
				me.dialog.doc[key] = value;
			}
		});
		return this.doc;
	}

	open_doc(set_hooks) {
		this.hide();
		this.update_doc();
		if (set_hooks && this.after_insert) {
			frappe.route_options = frappe.route_options || {};
			frappe.route_options.after_save = (frm) => {
				this.after_insert(frm);
			};
		}
		this.doc.__run_link_triggers = false;
		frappe.set_route("Form", this.doctype, this.doc.name);
	}

	render_edit_in_full_page_link() {
		if (this.force || this.hide_full_form_button) return;
		this.add_custom_action(__("Edit Full Form"), () => this.open_doc(true));
	}

	set_intro(txt, color) {
		if (txt) {
			this.set_alert(txt, color || "info");
		} else {
			this.clear_alert();
		}
	}

	set_df_property(fieldname, prop, value) {
		const field = this.fields_dict?.[fieldname];
		if (!field) return;
		field.df[prop] = value;
		field.refresh?.();
	}

	toggle_display(fnames, show) {
		this._apply_on_fields(fnames, (field) => {
			field.df.hidden = show ? 0 : 1;
			field.refresh?.();
		});
	}

	toggle_enable(fnames, enable) {
		this._apply_on_fields(fnames, (field) => {
			field.df.read_only = enable ? 0 : 1;
			field.refresh?.();
		});
	}

	toggle_reqd(fnames, mandatory) {
		this._apply_on_fields(fnames, (field) => {
			field.df.reqd = mandatory ? 1 : 0;
			field.refresh?.();
		});
	}

	_apply_on_fields(fnames, fn) {
		if (!fnames) return;
		const names = Array.isArray(fnames) ? fnames : [fnames];
		names.forEach((fname) => {
			const field = this.fields_dict?.[fname];
			if (field) fn(field);
		});
	}

	set_defaults() {
		var me = this;
		// set defaults
		$.each(this.fields_dict, function (fieldname, field) {
			field.doctype = me.doc.doctype;
			field.docname = me.doc.name;

			if (!is_null(me.doc[fieldname])) {
				field.set_input(me.doc[fieldname]);
			}
		});
	}
};
