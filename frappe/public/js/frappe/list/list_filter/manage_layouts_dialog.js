/**
 * Saved layouts with edit, duplicate and delete. A list that shows its layouts as tabs also
 * puts them in order here: each user their own, and a System Manager the one everyone starts from.
 */
export default class ManageLayoutsDialog {
	constructor({ list_filter, scope }) {
		this.list_filter = list_filter;
		this.list_view = list_filter.list_view;
		this.has_order = Boolean(this.list_view.shows_layout_tabs?.());
		this.sets_team_order = this.has_order && frappe.user.has_role("System Manager");
		this.scope = scope || "mine";
		this.make_dialog();
	}

	make_dialog() {
		this.dialog = new frappe.ui.Dialog({ title: __("Manage layouts") });
		this.$body = $('<div class="list-tab-order flex flex-col gap-3"></div>').appendTo(
			this.dialog.$body
		);
		this.$list = $('<ol class="list-tab-order-list"></ol>');
		if (this.has_order) this.make_order_controls();
		else this.$body.append(this.$list);
		this.draw();
		this.dialog.show();
	}

	make_order_controls() {
		if (this.sets_team_order) {
			this.$body.append(
				frappe.ui.tab_buttons({
					label: __("Tab order"),
					options: [
						{ label: __("For me"), value: "mine", icon_left: "user" },
						{ label: __("For everyone"), value: "team", icon_left: "users" },
					],
					value: this.scope,
					on_change: (value) => {
						this.scope = value;
						this.draw();
					},
					type: "underline",
				})
			);
		}
		this.$help = $('<p class="text-p-sm text-ink-gray-5 mb-0"></p>');
		const $pinned = $('<div class="list-tab-order-row text-ink-gray-5"></div>').append(
			frappe.utils.icon("pin", "sm"),
			$('<span class="flex-1 truncate"></span>').text(__("All")),
			$('<span class="text-sm"></span>').text(__("Always first"))
		);
		this.$reset = frappe.ui.button({
			icon_left: "rotate-ccw",
			label: __("Use the team order"),
			variant: "ghost",
			css_class: "self-start",
			onclick: () => {
				this.list_view.set_layout_order("mine", []);
				this.draw(this.get_layouts()[0]?.name);
			},
		});
		this.$body.append(this.$help, $("<div></div>").append($pinned, this.$list), this.$reset);

		new Sortable(this.$list[0], {
			handle: ".list-tab-order-grip",
			draggable: ".sortable",
			animation: 150,
			onUpdate: () => {
				const names = this.$list
					.children(".sortable")
					.map((_, row) => row.dataset.name)
					.get();
				this.list_view.set_layout_order(this.scope, names);
				this.draw();
			},
		});
	}

	get_layouts() {
		if (!this.has_order) return this.list_filter.filters || [];
		return this.list_view.get_tab_layouts({ team: this.scope === "team" });
	}

	draw(focus) {
		const layouts = this.get_layouts();
		const shown = this.has_order ? frappe.views.ListView.LAYOUT_TABS - 1 : layouts.length;
		if (this.has_order) this.draw_order_text(shown);
		this.$list.empty();
		if (!layouts.length) this.$list.append(this.get_empty_state());
		layouts.forEach((layout, i) => {
			if (i === shown) {
				this.$list.append(
					$('<li class="list-tab-order-cut" aria-hidden="true"></li>').append(
						$("<span></span>").text(__("In the ··· menu"))
					)
				);
			}
			this.$list.append(this.make_row(layout, i, layouts));
		});
		if (focus) {
			this.$list
				.find(`.list-tab-order-grip[data-name="${CSS.escape(focus)}"]`)
				.trigger("focus");
		}
	}

	draw_order_text(shown) {
		this.$help.text(
			this.scope === "team"
				? __("Drag to set the order for everyone. People can still change their own.")
				: __("Drag to put your tabs in order. All and the next {0} show as tabs.", [shown])
		);
		// always takes its room, so the dialog and its rows stay put
		this.$reset
			.toggleClass("invisible", this.scope !== "mine")
			.prop("disabled", !this.list_view.get_layout_order("mine").length);
	}

	get_empty_state() {
		if (this.has_order) {
			return $('<li class="list-tab-order-row text-ink-gray-5"></li>').text(
				this.scope === "team" ? __("No shared layouts yet") : __("No layouts yet")
			);
		}
		return $("<li></li>").html(
			frappe.ui.empty_state.html({
				icon: "layout-list",
				title: __("No saved layouts yet"),
				description: __("Layouts you create will show up here."),
			})
		);
	}

	make_row(layout, index, layouts) {
		const label = this.list_filter.get_layout_label(layout);
		return $('<li class="list-tab-order-row"></li>')
			.toggleClass("sortable", this.has_order)
			.attr("data-name", layout.name)
			.append(
				this.has_order ? this.make_grip(layout, label, index, layouts) : null,
				$('<span class="flex-1 truncate"></span>').text(label).attr("title", label),
				layout.for_user ? frappe.ui.badge({ label: __("Personal"), icon: "lock" }) : null,
				this.make_row_menu(layout, label)
			);
	}

	make_grip(layout, label, index, layouts) {
		return frappe.ui
			.button({
				icon: "grip-vertical",
				variant: "ghost",
				size: "xs",
				css_class: "list-tab-order-grip",
				attrs: {
					"data-name": layout.name,
					"aria-label": __(
						"Move {0}, position {1} of {2}. Use the up and down arrow keys.",
						[label, index + 1, layouts.length]
					),
				},
			})
			.on("keydown", (e) => {
				const step = { ArrowUp: -1, ArrowDown: 1 }[e.key];
				if (!step) return;
				e.preventDefault();
				this.move(layouts, index, index + step);
			});
	}

	move(layouts, from, to) {
		if (to < 0 || to >= layouts.length) return;
		const names = layouts.map((l) => l.name);
		const [name] = names.splice(from, 1);
		names.splice(to, 0, name);
		this.list_view.set_layout_order(this.scope, names);
		this.draw(name);
	}

	/** Someone else's shared layout, or one an app ships, can only be copied. */
	make_row_menu(layout, label) {
		const can_edit = this.list_filter.can_edit_layout(layout);
		const options = [
			{ label: __("Edit"), icon: "pencil", onclick: () => this.edit(layout) },
			{ label: __("Duplicate"), icon: "copy", onclick: () => this.duplicate(layout) },
			{
				label: __("Delete"),
				icon: "trash-2",
				theme: "red",
				onclick: () => this.confirm_delete(layout, label),
			},
		];
		return new frappe.ui.Dropdown({
			button: {
				icon: "ellipsis",
				variant: "ghost",
				css_class: "list-tab-order-menu",
				attrs: { "aria-label": __("Actions for {0}", [label]) },
			},
			align: "end",
			options: can_edit ? options : [options[1]],
		}).$trigger;
	}

	back() {
		this.list_filter.open_manage_layouts_dialog({ scope: this.scope });
	}

	edit(layout) {
		this.dialog.hide();
		this.list_filter.open_layout_dialog(layout, { on_back: () => this.back() });
	}

	duplicate(layout) {
		this.dialog.hide();
		this.list_filter.open_layout_dialog(null, {
			duplicate_from: layout,
			on_back: () => this.back(),
		});
	}

	confirm_delete(layout, label) {
		label = frappe.utils.escape_html(label);
		frappe.warn(
			__("Delete {0}?", [label]),
			layout.for_user ? __("Only you use this layout.") : __("It goes away for everyone."),
			() => {
				this.list_filter.delete_layout(layout).then(() => {
					frappe.show_alert({
						message: __("Layout <b>{0}</b> deleted", [label]),
						indicator: "green",
					});
					this.draw();
					this.list_filter.setup_layout_menu({ refetch: true });
				});
			},
			__("Delete")
		);
	}
}
