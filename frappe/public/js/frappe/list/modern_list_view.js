// The Modern List View's grouping controls, loaded with its list (load_modern_list_code).

Object.assign(frappe.views.ListView, {
	/** Select and Link fields (less hidden, masked and virtual ones), Assigned To and Created By. */
	get_groupable_fields(doctype) {
		const meta = frappe.get_meta(doctype);
		// a virtual DocType's list ignores GROUP BY
		if (meta.is_virtual) return [];
		const icons = { Select: "circle-dot", Link: "link-2" };
		const label = (fieldname) => frappe.meta.get_translated_label(doctype, fieldname);
		// a document's series and the one it amends say nothing about it
		const noise = ["naming_series", "amended_from"];
		const fields = meta.fields
			.filter(
				(df) =>
					icons[df.fieldtype] &&
					!df.hidden &&
					!df.is_virtual &&
					!noise.includes(df.fieldname) &&
					frappe.views.ListView.can_read_field(doctype, df)
			)
			.map((df) => ({
				fieldname: df.fieldname,
				label: label(df.fieldname),
				icon:
					df.fieldtype === "Link" && df.options === "User"
						? "user-round"
						: icons[df.fieldtype],
				has_options: Boolean(frappe.views.ListView.get_option_values(df)),
				suggested: Boolean(
					df.in_standard_filter || (df.fieldtype === "Select" && df.in_list_view)
				),
			}));
		fields.push(
			{
				fieldname: "_assign",
				label: label("_assign"),
				icon: "users-round",
				suggested: true,
			},
			{ fieldname: "owner", label: label("owner"), icon: "user-round", suggested: true }
		);
		return fields;
	},

	/** The options of a Select field; null for a field with many values or none listed. */
	get_option_values(df) {
		const options =
			df?.fieldtype === "Select" && (df.options || "").split("\n").filter(Boolean);
		return options?.length ? options : null;
	},

	/** Whether the user may see the field's values: its permission level, and not masked. */
	can_read_field(doctype, df) {
		const masked = frappe.get_meta(doctype).masked_fields || [];
		return frappe.perm.has_perm(doctype, df.permlevel) && !masked.includes(df.fieldname);
	},
});

Object.assign(frappe.views.ListView.prototype, {
	/** A saved grouping, less the fields the list can't be grouped by any more; null if none is left. */
	valid_grouping(grouping) {
		if (!grouping?.levels?.length || !frappe.defaults.use_modern_list_view()) return null;
		const fields = frappe.views.ListView.get_groupable_fields(this.doctype);
		const allowed = new Set(fields.map((field) => field.fieldname));
		const levels = Array.isArray(grouping.levels)
			? grouping.levels.filter((level) => allowed.has(level?.fieldname))
			: [];
		// only the totals the editor offers: Sum or Average of a number field
		const totals = Object.fromEntries(
			Object.entries(grouping.totals || {}).filter(
				([field, fn]) =>
					["sum", "avg"].includes(fn) &&
					frappe.model.is_numeric_field(frappe.meta.get_docfield(this.doctype, field))
			)
		);
		return levels.length ? { ...grouping, levels, totals } : null;
	},

	setup_group_button() {
		if (this.view_name !== "List" || !this.sort_selector || this.meta.is_virtual) return;
		// grouping comes with the Modern List View
		if (!frappe.defaults.use_modern_list_view()) return;

		this.$group_button = frappe.ui.button({ icon: "list-tree", label: __("Group") });
		this.$group_button.find(".es-button__label").addClass("truncate max-sm:hidden");
		this.$group_button.append('<span class="list-group-count hidden"></span>');
		this.$group_x_button = frappe.ui.button({
			icon: "x",
			tooltip: __("Remove grouping"),
			css_class: "border-s rounded-ss-none rounded-es-none hidden",
			onclick: () => {
				// this button hides: the Group button keeps the keyboard's place
				this.$group_button.trigger("focus");
				return this.set_grouping(null);
			},
		});
		$('<div class="list-group-selector flex items-center"></div>')
			.append(this.$group_button, this.$group_x_button)
			.insertBefore(this.sort_selector.wrapper);

		const popover = new frappe.ui.Popover({
			trigger: this.$group_button,
			content: () =>
				this.make_group_editor({
					// as Filter's: opened mid enter-animation, the list lines up with a panel still scaling in
					on_ready: (editor) => {
						if (!popover.is_open) return;
						let done = false;
						const open = () => {
							if (done || !popover.is_open) return;
							done = true;
							editor.open_start();
						};
						popover.panel.addEventListener("animationend", open, { once: true });
						setTimeout(open, 200);
					},
				}),
			align: "end",
			css_class: "group-editor-popover",
		});
		popover.trigger_el.removeEventListener("click", popover.ontriggerclick);
		this.$group_button[0].addEventListener("click", (e) => {
			e.preventDefault();
			frappe.is_mobile() ? this.open_group_sheet() : popover.toggle();
		});
		this.$group_button.one("pointerenter focus", () => frappe.views.ListView.load_grouping());
		this.update_group_button();
	},

	update_group_button() {
		if (!this.$group_button) return;
		const label = this.get_grouping_label();
		this.$group_button.find(".es-button__label").text(label || __("Group"));
		// a phone hides the label: the level count shows it is grouped
		const levels = this.grouping?.levels.length || 0;
		this.$group_button.find(".list-group-count").text(levels).toggleClass("hidden", !levels);
		this.$group_button.attr("aria-label", label ? __("Grouped by {0}", [label]) : __("Group"));
		this.$group_button.attr("title", label ? __("Grouped by {0}", [label]) : null);
		// a phone removes the grouping from the Group sheet: the toolbar has no room for the ×
		const with_x = Boolean(label) && !frappe.is_mobile();
		this.$group_button.toggleClass("rounded-se-none rounded-ee-none", with_x);
		this.$group_x_button.toggleClass("hidden", !with_x);
	},

	/** "Status", "Territory › Status" or "Territory + 2 more". */
	get_grouping_label() {
		const labels = (this.grouping?.levels || []).map(({ fieldname }) =>
			frappe.meta.get_translated_label(this.doctype, fieldname)
		);
		if (labels.length > 2) return __("{0} + {1} more", [labels[0], labels.length - 1]);
		if (labels.length === 2) return __("{0} › {1}", labels);
		return labels[0] || "";
	},

	async open_group_sheet() {
		// a second tap while the sheet's bundle loads would open a second sheet
		if (this.opening_group_sheet) return;
		this.opening_group_sheet = true;
		await frappe
			.require(["bottom_sheet.bundle.js", "bottom_sheet.bundle.css"])
			.finally(() => (this.opening_group_sheet = false));
		const $remove = frappe.ui.button({
			label: __("Remove grouping"),
			size: "md",
			css_class: this.grouping ? "" : "hidden",
			onclick: () => {
				this.set_grouping(null);
				sheet.close();
			},
		});
		const sheet = new frappe.ui.BottomSheet({
			title: __("Grouping"),
			// edits apply as they are made: Done only closes
			footer: () => [
				$remove,
				frappe.ui.button({
					label: __("Done"),
					variant: "solid",
					size: "md",
					onclick: () => sheet.close(),
				}),
			],
			content: (sheet) =>
				this.make_group_editor({
					show_header: false,
					sheet,
					on_change: (grouping) => {
						this.set_grouping(grouping);
						$remove.toggleClass("hidden", !grouping);
					},
				}),
		});
		sheet.open();
	},

	/** A panel the group editor fills once its bundle is in; by default each change applies to the list. */
	make_group_editor({ on_ready, ...opts } = {}) {
		const $panel = $("<div></div>");
		frappe.views.ListView.load_grouping().then(() => {
			// frappe.require resolves on a failed script too
			if (!frappe.views.ListGroupEditor) return;
			const editor = new frappe.views.ListGroupEditor({
				doctype: this.doctype,
				grouping: this.grouping,
				columns: this.get_field_columns(),
				filters: this.get_filters_for_args(),
				on_change: (grouping) => this.set_grouping(grouping),
				...opts,
			});
			$panel.append(editor.$el);
			on_ready?.(editor);
		});
		return $panel;
	},
});
