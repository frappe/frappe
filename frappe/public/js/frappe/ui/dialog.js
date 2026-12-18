import "#desk/frappe/ui/field_group.js";
import "#desk/frappe/dom.js";
import "#desk/frappe/ui/components/modal.js";

frappe.provide("frappe.ui");

window.cur_dialog = null;

frappe.ui.open_dialogs = [];

frappe.ui.Dialog = class Dialog extends frappe.ui.FieldGroup {
	constructor(opts) {
		super();
		this.display = false;
		this.is_dialog = true;
		this.last_focus = null;

		$.extend(
			this,
			{
				animate: true,
				size: null,
				auto_make: true,
				keep_grid_form_open: false,
				// on a phone, show as a frappe.ui.BottomSheet (static and minimizable dialogs
				// stay dialogs); set the actions before show()
				sheet_on_mobile: false,
			},
			opts
		);
		if (this.auto_make) {
			this.make();
		}
	}

	make() {
		if (!this.size) this.set_modal_size();
		this.$wrapper = frappe.get_modal("", "");
		this.modal = new frappe.ui.Modal({
			element: this.$wrapper,
			size: ["small", "large", "extra-large"].includes(this.size) ? this.size : null,
			position: this.position,
			dismissible: this.dismissible ?? (this.static ? "static" : true),
			backdrop: this.backdrop,
			show_close_button: this.show_close_button ?? !this.static,
			message: this.message,
			icon: this.icon,
			theme: this.theme,
			actions: this.actions?.map((action) => ({
				...action,
				onclick: (e) => (action.onclick ? action.onclick(e, this) : this.hide("action")),
			})),
			on_show: () => this.emit("show"),
			on_shown: () => this.emit("shown"),
			on_hide: (reason) => this.emit("hide", reason),
			on_hidden: (reason) => this.emit("hidden", reason),
		});
		this.wrapper = this.modal.dialog;

		this.make_head();
		this.modal_body = this.$wrapper.find(".modal-body");
		this.$body = $("<div></div>").appendTo(this.modal_body);
		this.body = this.$body.get(0);
		this.$message = $('<div class="hide modal-message"></div>').appendTo(this.modal_body);
		this.header = this.$wrapper.find(".modal-header");
		this.footer = this.$wrapper.find(".modal-footer");
		this.standard_actions = this.footer.find(".standard-actions");
		this.custom_actions = this.footer.find(".custom-actions");
		this.set_indicator();

		// make fields (if any)
		super.make();

		this.refresh_section_collapse();

		// show footer
		this.action = this.action || { primary: {}, secondary: {} };
		if (this.primary_action || (this.action.primary && this.action.primary.onsubmit)) {
			this.set_primary_action(
				this.primary_action_label ||
					this.action.primary.label ||
					__("Submit", null, "Primary action in dialog"),
				this.primary_action || this.action.primary.onsubmit
			);
		}

		if (this.secondary_action) {
			this.set_secondary_action(this.secondary_action);
		}

		if (
			this.secondary_action_label ||
			(this.action.secondary && this.action.secondary.label)
		) {
			this.set_secondary_action_label(
				this.secondary_action_label || this.action.secondary.label
			);
		}

		if (this.minimizable) {
			this.header
				.find(".title-section")
				.click(() => this.is_minimized && this.toggle_minimize());
			this.get_minimize_btn()
				.removeClass("hide")
				.on("click", () => this.toggle_minimize());
		}

		var me = this;
		this.on("hide", function () {
			me.display = false;
			me.is_minimized = false;
			me.hide_scrollbar(false);
			if (!me.keep_grid_form_open) {
				// hide any grid row form if open
				frappe.ui.form.get_open_grid_form?.()?.hide_form();
			}

			if (frappe.ui.open_dialogs[frappe.ui.open_dialogs.length - 1] === me) {
				frappe.ui.open_dialogs.pop();
				if (frappe.ui.open_dialogs.length) {
					window.cur_dialog = frappe.ui.open_dialogs[frappe.ui.open_dialogs.length - 1];
				} else {
					window.cur_dialog = null;
				}
			}
			me.onhide && me.onhide();
			me.on_hide && me.on_hide();
		})
			.on("hidden", function () {
				if (me.restore_focus) {
					$(document).off("escape", me.restore_focus);
					me.restore_focus = null;
					me.last_focus = null;
				}
				me.$wrapper.css("z-index", "");
			})
			.on("shown", function () {
				// focus on first input
				me.display = true;
				window.cur_dialog = me;
				frappe.ui.open_dialogs.push(me);
				// dialogs that were still fading in when show() ran are only listed now
				me.stack_above_open_dialogs();
				if (!me.sheet) me.focus_on_first_input();
				me.hide_scrollbar(true);
				me.on_page_show && me.on_page_show();
				$(document).trigger("frappe.ui.Dialog:shown");
			});

		this.$wrapper
			.on("scroll", function () {
				var $input = $("input:focus");
				if (
					$input.length &&
					["Date", "Datetime", "Time"].includes($input.attr("data-fieldtype"))
				) {
					$input.blur();
				}
			})
			.on("keydown", function (e) {
				if (e.key === "Escape" || e.keyCode === 27) {
					// _awesomplete_was_open is set in the capture-phase listener below, before
					// Awesomplete's own keydown handler closes the dropdown and clears aria-expanded.
					if (me._awesomplete_was_open) {
						me._awesomplete_was_open = false;
						e.stopImmediatePropagation();
					}
				}
			});

		// Runs in capture phase, before Awesomplete's bubble-phase keydown handler on the input,
		// so aria-expanded is still "true" when the dropdown is open.
		me.$wrapper[0].addEventListener(
			"keydown",
			function (e) {
				if (e.key === "Escape" || e.keyCode === 27) {
					me._awesomplete_was_open =
						me.display &&
						!!me.$wrapper.find(".awesomplete input[aria-expanded='true']").length;
				}
			},
			true // capture phase
		);
	}

	on(event, handler) {
		this.listeners = this.listeners || {};
		(this.listeners[event] = this.listeners[event] || []).push(handler);
		return this;
	}

	off(event, handler) {
		const handlers = this.listeners?.[event];
		if (handlers) this.listeners[event] = handlers.filter((h) => h !== handler);
		return this;
	}

	emit(event, reason) {
		for (const handler of [...(this.listeners?.[event] || [])]) {
			handler.call(this, reason, this);
		}
	}

	set_static_backdrop(on) {
		this.modal.dismissible = on ? "static" : true;
	}

	set_modal_size() {
		if (!this.fields) {
			this.size = "";
			return;
		}

		let col_brk = 0;
		let cur_col_brk = 0;

		// if fields have more than 2 Column Breaks before encountering Section Break, make it large
		this.fields.forEach((field) => {
			if (field.fieldtype == "Column Break") {
				cur_col_brk++;

				if (cur_col_brk > col_brk) {
					col_brk = cur_col_brk;
				}
			} else if (field.fieldtype == "Section Break") {
				cur_col_brk = 0;
			}
		});

		this.size = col_brk >= 4 ? "extra-large" : col_brk >= 2 ? "large" : "";
	}

	get_primary_btn() {
		return this.standard_actions.find(".btn-modal-primary");
	}

	// the footer buttons are es-buttons — swap only the label text so the
	// spinner/loading-label structure survives; when there's no label span
	// (empty initial label, or an external caller .html()'d the structure
	// away) rebuild it via dress, which leaves the other attributes alone
	set_btn_label($btn, label) {
		const $label = $btn.find(".es-button__label");
		if ($label.length) {
			$label.text(label);
		} else {
			frappe.ui.button.dress($btn, { label });
		}
	}

	get_minimize_btn() {
		return this.$wrapper.find(".modal-header .btn-modal-minimize");
	}

	set_alert(text, alert_class = "info") {
		this.clear_alert();
		const theme = {
			info: "blue",
			blue: "blue",
			warning: "yellow",
			yellow: "yellow",
			orange: "yellow",
			danger: "red",
			red: "red",
			success: "green",
			green: "green",
		}[alert_class];
		this.$alert = frappe.ui.alert({ theme }).prependTo(this.body);
		this.$alert.find(".es-alert__title").html(text);
		this.$message.text(text);
	}

	clear_alert() {
		if (this.$alert) {
			this.$alert.remove();
		}
	}

	set_message(text) {
		this.$message.removeClass("hide");
		this.$body.addClass("hide");
		this.$message.text(text);
	}

	clear_message() {
		this.$message.addClass("hide");
		this.$body.removeClass("hide");
	}

	clear() {
		super.clear();
		this.clear_message();
	}

	set_primary_action(label, click) {
		this.footer.removeClass("hide");
		this.has_primary_action = true;
		var me = this;
		// rebuild the es-button content so the spinner + loading-label
		// structure matches this action (replaces the old hand-rolled
		// spinner html; the busy visuals are pure CSS on aria-busy)
		const primary_btn = this.get_primary_btn().removeClass("hide");
		frappe.ui.button.dress(primary_btn, {
			label,
			loading_label: this.primary_action_loading_label || undefined,
			variant: "solid",
		});
		if (typeof click == "function") {
			primary_btn.off("click").on("click", function () {
				me.primary_action_fulfilled = true;
				// get values and send it
				// as first parameter to click callback
				// if no values then return
				var values = me.get_values();
				if (!values) return;
				const action = click.apply(me, [values]);
				if (action && typeof action.then === "function") {
					primary_btn.attr("aria-busy", "true");
					Promise.resolve(action).finally(() => {
						primary_btn.removeAttr("aria-busy");
					});
				}
			});
		}
		return primary_btn;
	}

	set_secondary_action(click) {
		this.footer.removeClass("hide");
		return this.get_secondary_btn().removeClass("hide").off("click").on("click", click);
	}

	set_secondary_action_label(label) {
		this.set_btn_label(this.get_secondary_btn().removeClass("hide"), label);
	}

	disable_primary_action() {
		// class kept in sync for callers that read .hasClass("disabled")
		this.get_primary_btn().prop("disabled", true).addClass("disabled");
	}

	enable_primary_action() {
		this.get_primary_btn().prop("disabled", false).removeClass("disabled");
	}

	make_head() {
		this.set_title(this.title);
	}

	set_title(t) {
		this.$wrapper.find(".modal-title").html(t);
		this.sheet?.set_title(this.$wrapper.find(".modal-title").text());
	}

	set_indicator() {
		if (this.indicator) {
			this.header
				.find(".indicator")
				.removeClass()
				.addClass("indicator " + this.indicator);
		}
	}

	show() {
		this.restore_from_sheet?.();
		if (this.sheet_on_mobile && !this.static && !this.minimizable && frappe.is_mobile())
			return this.show_as_sheet();

		// show it
		if (window.location.pathname.startsWith("/desk")) {
			this.handle_focus();
		}

		if (this.animate) {
			this.$wrapper.addClass("fade");
		} else {
			this.$wrapper.removeClass("fade");
		}
		const opening = !this.display;
		this.modal.show();
		if (opening) this.stack_above_open_dialogs();

		this.$wrapper.removeClass("modal-minimize");

		if (this.minimizable && this.is_minimized) {
			$(".modal-backdrop").toggle();
			this.is_minimized = false;
		}

		// clear any message
		this.clear_message();

		this.primary_action_fulfilled = false;
		this.is_visible = true;
		return this;
	}

	show_as_sheet() {
		this.clear_message();
		this.primary_action_fulfilled = false;
		this.is_visible = true;
		frappe.require(["bottom_sheet.bundle.js", "bottom_sheet.bundle.css"]).then(() => {
			if (this.is_visible && !this.sheet) this.open_sheet();
		});
		return this;
	}

	open_sheet() {
		const actions = this.footer.children();
		const buttons = actions.find(".es-button").attr("data-size", "md");
		this.sheet = new frappe.ui.BottomSheet({
			title: this.$wrapper.find(".modal-title").text(),
			content: this.modal_body.get(0),
			footer: this.footer.hasClass("hide") ? null : actions.get(),
			on_close: (reason) => {
				this.sheet = null;
				this.is_visible = false;
				// moved back on the next show: now, the sheet would slide out empty
				this.restore_from_sheet = () => {
					this.restore_from_sheet = null;
					buttons.removeAttr("data-size");
					this.header.after(this.modal_body);
					this.footer.append(actions);
				};
				this.emit("hide", reason);
				this.emit("hidden", reason);
			},
		});
		this.emit("show");
		this.sheet.open();
		this.emit("shown");
	}

	hide(reason) {
		if (this.sheet) {
			this.sheet.close();
			return;
		}
		this.modal.hide(reason);
		this.is_visible = false;
	}

	stack_above_open_dialogs() {
		// messages and progress sit at 2000; stacking over them would put a dialog
		// above the freeze, toasts and menus
		const below = frappe.ui.open_dialogs.filter(
			(d) =>
				d !== this &&
				d.display &&
				!d.is_minimized &&
				cint(d.$wrapper.css("z-index")) < 2000
		);
		if (!below.length) return;

		const top = Math.max(...below.map((d) => cint(d.$wrapper.css("z-index"))));
		this.$wrapper.css("z-index", Math.max(top + 2, cint(this.$wrapper.css("z-index"))));
		$(this.modal.backdrop).css("z-index", top + 1);
	}

	handle_focus() {
		if (frappe.get_route?.()?.[0] !== "Form" || this.restore_focus) return;
		this.last_focus = document.activeElement;
		this.restore_focus = () => {
			this.last_focus?.focus();
			this.last_focus = null;
		};
		$(document).on("escape", this.restore_focus);
	}

	get_close_btn() {
		return this.$wrapper.find(".btn-modal-close");
	}

	get_secondary_btn() {
		return this.standard_actions.find(".btn-modal-secondary");
	}

	no_cancel() {
		this.get_close_btn().toggle(false);
	}

	cancel() {
		this.get_close_btn().trigger("click");
	}

	toggle_minimize() {
		$(".modal-backdrop").toggle();
		let modal = this.$wrapper.closest(".modal").toggleClass("modal-minimize");
		modal.attr("tabindex") ? modal.removeAttr("tabindex") : modal.attr("tabindex", -1);
		this.is_minimized = !this.is_minimized;
		this.is_minimized ? this.modal.release_focus() : this.modal.trap_focus();
		const icon = this.is_minimized ? "expand" : "collapse";
		this.get_minimize_btn().html(frappe.utils.icon(icon));
		this.on_minimize_toggle && this.on_minimize_toggle(this.is_minimized);
		this.header.find(".modal-title").toggleClass("cursor-pointer");
		this.hide_scrollbar(!this.is_minimized);
	}

	hide_scrollbar(bool) {
		$("body").css("overflow", bool ? "hidden" : "auto");
	}

	add_custom_action(label, action, css_class = null) {
		this.footer.removeClass("hide");
		let action_button = frappe.ui.button({
			label,
			css_class: css_class || "",
			onclick: action,
		});
		this.custom_actions.append(action_button);
	}

	add_custom_button() {}
};

frappe.ui.hide_open_dialog = () => {
	// hide open dialog
	if (window.cur_dialog) {
		if (!cur_dialog.minimizable) {
			cur_dialog.hide("route");
		} else if (!cur_dialog.is_minimized) {
			cur_dialog.toggle_minimize();
		}
	}
};
