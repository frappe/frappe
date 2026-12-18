frappe.ui.form.ControlInt = class ControlInt extends frappe.ui.form.ControlData {
	static trigger_change_on_input_event = false;
	static trigger_dirty_on_input_event = true; // mark dirty without reformatting
	static input_mode = "numeric";
	make() {
		super.make();
	}
	make_input() {
		super.make_input();
		this.$input.on("focus", () => {
			document.activeElement?.select?.();
			return false;
		});
	}
	validate(value) {
		return this.parse(value);
	}
	eval_expression(value, number_format) {
		return typeof value === "string"
			? frappe.utils.eval_expression(value, number_format)
			: value;
	}
	parse(value) {
		return cint(this.eval_expression(value), null);
	}
};

frappe.ui.form.ControlLongInt = frappe.ui.form.ControlInt;

frappe.ui.form.ControlFloat = class ControlFloat extends frappe.ui.form.ControlInt {
	static input_mode = "decimal";
	parse(value) {
		value = this.eval_expression(value);
		return isNaN(parseFloat(value)) ? null : flt(value, this.get_precision());
	}

	eval_expression(value) {
		return super.eval_expression(value, this.get_number_format());
	}

	format_for_input(value) {
		if (value === null || value === undefined || isNaN(Number(value))) {
			return "";
		}

		return format_number(value, this.get_number_format(), this.get_precision());
	}

	get_number_format() {
		if (
			this.df.fieldtype === "Rating" ||
			(this.df.fieldtype === "Float" && (!this.df.options?.trim() || this.df.is_virtual))
		)
			return;

		const currency = frappe.meta.get_field_currency(this.df, this.get_doc());
		return get_number_format(currency);
	}

	get_precision() {
		// round based on field precision or float precision, else don't round
		return this.df.precision || cint(frappe.boot.sysdefaults.float_precision, null);
	}
};

frappe.ui.form.ControlPercent = class ControlPercent extends frappe.ui.form.ControlFloat {
	format_for_input(value) {
		if (value === null || value === undefined || isNaN(Number(value))) {
			return "";
		}
		const precision = value.toString().split(".")[1]?.length || 0;
		return format_number(
			value,
			this.get_number_format(),
			Math.min(this.get_precision(), precision)
		);
	}
};

frappe.ui.form.ControlCurrency = class ControlCurrency extends frappe.ui.form.ControlFloat {
	get_precision() {
		// always round based on field precision or currency's precision
		// this method is also called in this.parse()
		if (typeof this.df.precision == "number" || this.df.precision) {
			return this.df.precision;
		}

		return (
			frappe.boot.sysdefaults.currency_precision ||
			get_number_format_info(this.get_number_format()).precision
		);
	}
};
