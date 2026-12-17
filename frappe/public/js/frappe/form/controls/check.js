frappe.ui.form.ControlCheck = class ControlCheck extends frappe.ui.form.ControlData {
	static html_element = "input";
	static input_type = "checkbox";
	static trigger_change_on_input_event = false;
	make_wrapper() {
		this.$wrapper = $(`<div class="form-group frappe-control">
			<div class="checkbox">
				<label>
					<span class="input-area"></span>
					<span class="disp-area"></span>
					<span class="label-area"></span>
					<span class="ml-1 help"></span>
				</label>
				<p class="help-box small text-extra-muted"></p>
			</div>
		</div>`).appendTo(this.parent);
	}
	set_input_areas() {
		this.input_area = this.$wrapper.find(".input-area").get(0);
		if (this.only_input) return;

		this.label_area = this.label_span = this.$wrapper.find(".label-area").get(0);
		this.disp_area = this.$wrapper.find(".disp-area").get(0);
	}
	make_input() {
		super.make_input();
		this.$input.removeClass("form-control");
	}
	get_input_value() {
		return this.input && this.input.checked ? 1 : 0;
	}
	validate(value) {
		return cint(value);
	}
	set_input(value) {
		this.last_value = this.value;
		value = cint(value);
		this.value = value;
		if (this.input) {
			this.input.checked = value ? 1 : 0;
		}
		this.set_mandatory(value);
		this.set_disp_area(value);
	}
};

// A sliding toggle. Reuses ControlCheck wholesale — same checkbox input and
// 0/1 value semantics (get_values() returns 1/0, validate, set_input, read-only
// disp) — and only swaps the markup so CSS can skin it as a switch. Usable
// anywhere a control is built (FieldGroup, Dialog, forms) via fieldtype "Switch".
frappe.ui.form.ControlSwitch = class ControlSwitch extends frappe.ui.form.ControlCheck {
	make_input() {
		super.make_input();
		// Communicate toggle-switch semantics to assistive technology (otherwise
		// the underlying checkbox is announced as a checkbox, not a switch).
		this.$input.attr("role", "switch");
	}

	make_wrapper() {
		// Everything is inside the <label>, so clicking the text toggles the switch.
		// The real checkbox lives in `.input-area` (visually hidden via CSS); the
		// `.switch-visual` sibling reflects its :checked state with `:has()`.
		// set_label() fills `.label-area`; set_description() fills `.help-box`.
		this.$wrapper = $(`<div class="form-group frappe-control">
			<label class="switch-control">
				<span class="switch-text">
					<span class="label-area"></span>
					<span class="disp-area"></span>
					<div class="help-box small text-extra-muted hide"></div>
				</span>
				<span class="input-area"></span>
				<span class="switch-visual" aria-hidden="true">
					<span class="switch-thumb"></span>
				</span>
				<span class="ml-1 help"></span>
			</label>
		</div>`).appendTo(this.parent);
	}
};
