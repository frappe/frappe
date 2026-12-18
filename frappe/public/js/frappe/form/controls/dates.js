frappe.ui.form.ControlDate = class ControlDate extends frappe.ui.form.ControlData {
	static trigger_change_on_input_event = false;
	make_input() {
		super.make_input();
		this.make_picker();
		this.$input[0].addEventListener(
			"change",
			(e) => this._suppress_change && e.stopImmediatePropagation(),
			true
		);
	}
	make_picker() {
		this.set_date_options();
		this.set_datepicker();
		this.set_t_for_today();
	}
	set_formatted_input(value) {
		if (value === "Today") {
			value = this.get_now_date();
		}

		super.set_formatted_input(value);
		if (this.timepicker_only) return;
		if (!this.datepicker) return;
		if (!value) {
			this.clear_datepicker();
			this.datepicker.setViewDate(this.get_now_date());
			return;
		}

		let should_refresh = this.last_value && this.last_value !== value;

		if (!should_refresh) {
			if (this.datepicker.selectedDates.length > 0) {
				// if date is selected but different from value, refresh
				const selected_date = moment(this.datepicker.selectedDates[0]).format(
					this.date_format
				);

				should_refresh = selected_date !== value;
			} else {
				// if datepicker has no selected date, refresh
				should_refresh = true;
			}
		}

		if (should_refresh) {
			const date = frappe.datetime.str_to_obj(value);
			this.select_date_silently(date);
			this.datepicker.setViewDate(date);
		}
	}
	select_date_silently(date, opts) {
		this.update_datepicker_silently(() =>
			this.datepicker.selectDate(date, { silent: true, ...opts })
		);
	}
	clear_datepicker() {
		if (!this.datepicker.selectedDates.length) return;
		this.update_datepicker_silently(() => this.datepicker.clear({ silent: true }));
	}
	update_datepicker_silently(fn) {
		this._suppress_change = true;
		fn();
		setTimeout(() => (this._suppress_change = false));
	}
	set_date_options() {
		this.today_text = __("Today");
		this.date_format = frappe.defaultDateFormat;
		this.datepicker_options = {
			locale: frappe.ui.form.get_datepicker_locale(),
			autoClose: true,
			buttons: [this.get_today_button()],
			dateFormat: (date) => frappe.datetime.obj_to_user(date),
			startDate: this.get_start_date(),
			keyboardNav: false,
			minDate: this.df.min_date,
			maxDate: this.df.max_date,
			firstDay: frappe.datetime.get_first_day_of_the_week_index(),
			position: frappe.ui.form.position_datepicker,
			onRenderCell: ({ date, cellType }) => {
				if (cellType === "day" && this.df.disabled_dates) {
					const formattedDate = moment(date).format("YYYY-MM-DD");
					if (this.df.disabled_dates.includes(formattedDate)) {
						return {
							disabled: true,
							classes: "disabled",
						};
					}
				}
			},
			...this.get_df_options(),
		};
	}

	get_today_button() {
		return {
			content: () => this.today_text,
			onClick: (datepicker) => {
				datepicker.selectDate(this.get_now_date(), { updateTime: true });
				if (datepicker.visible) datepicker.hide();
			},
		};
	}

	get_start_date() {
		return this.get_now_date();
	}

	release_datepicker() {
		release_datepicker.call(this);
	}
	set_datepicker() {
		this.datepicker = new AirDatepicker(this.$input[0], this.datepicker_options);
	}
	get_now_date() {
		return frappe.datetime
			.convert_to_system_tz(frappe.datetime.now_date(true), false)
			.toDate();
	}
	set_t_for_today() {
		var me = this;
		this.$input.on("keydown", function (e) {
			if (e.which === 84) {
				// 84 === t
				if (me.df.fieldtype == "Date") {
					me.set_value(frappe.datetime.nowdate());
				}
				if (me.df.fieldtype == "Datetime") {
					me.set_value(frappe.datetime.now_datetime());
				}
				if (me.df.fieldtype == "Time") {
					me.set_value(frappe.datetime.now_time());
				}
				return false;
			}
		});
	}

	eval_expression(value, type) {
		if (!value || !type) {
			return value;
		}
		const parsed_components = value.match(/[\+\-]\s*\d*\.?\d+\s*[a-zA-Z]/g);

		let system_fmt;
		switch (type) {
			case "date":
				system_fmt = "YYYY-MM-DD";
				value = frappe.datetime.user_to_str(value, false);
				break;

			case "time":
				system_fmt = "HH:mm:ss";
				value = frappe.datetime.user_to_str(value, true);
				break;

			case "datetime":
				system_fmt = "YYYY-MM-DD HH:mm:ss";
				value = frappe.datetime.user_to_str(value, false);
				break;
		}

		if (!parsed_components) {
			return value;
		}

		let time_to_add = {};
		parsed_components.forEach((component) => {
			let operator = component.match(/[\+\-]/)[0];
			let number = flt(component.match(/\d*\.?\d+/)[0]);
			let unit = component.match(/[a-zA-Z]+/)[0];
			let period;

			if (operator === "-") {
				number = -number;
			}

			if (["datetime", "date"].includes(type)) {
				if (unit.toLowerCase() === "d") {
					period = "days";
				} else if (unit === "M") {
					period = "months";
				} else if (unit.toLowerCase() === "y") {
					period = "years";
				}
			}

			if (["datetime", "time"].includes(type)) {
				if (unit.toLowerCase() === "h") {
					period = "hours";
				} else if (unit === "m") {
					period = "minutes";
				} else if (unit.toLowerCase() === "s") {
					period = "seconds";
				}
			}

			if (period) {
				time_to_add[period] = (time_to_add[period] || 0) + number;
			}
		});

		if (Object.keys(time_to_add).length) {
			value = moment(value, system_fmt).add(time_to_add).format(system_fmt);
		}

		return value;
	}

	parse(value) {
		if (value) {
			if (value == "Invalid date") {
				return "";
			}
			return this.eval_expression(value, "date");
		}
		return value;
	}
	format_for_input(value) {
		if (value) {
			return frappe.datetime.str_to_user(value, false, true);
		}
		return "";
	}
	validate(value) {
		if (value && !frappe.datetime.validate(value)) {
			let sysdefaults = frappe.sys_defaults;
			let date_format =
				sysdefaults && sysdefaults.date_format ? sysdefaults.date_format : "yyyy-mm-dd";
			frappe.msgprint(__("Date {0} must be in format: {1}", [value, date_format]));
			return "";
		}
		return value;
	}
	get_df_options() {
		let df_options = this.df.options;
		if (!df_options) return {};

		let options = {};
		if (typeof df_options === "string") {
			try {
				options = JSON.parse(df_options);
			} catch (error) {
				console.warn(`Invalid JSON in options of "${this.df.fieldname}"`);
			}
		} else if (typeof df_options === "object") {
			options = df_options;
		}
		return options;
	}
};

frappe.ui.form.add_seconds_slider = (datepicker) => {
	const time_format = frappe.boot.sysdefaults?.time_format || "HH:mm:ss";
	if (!datepicker.opts.timepicker || !time_format.includes("ss")) return;

	let render;
	const add_slider = () => {
		const { timepicker } = datepicker;
		if (!timepicker || timepicker.$el.querySelector('[name="seconds"]')) return;

		const minutes_text = timepicker.$minutesText;
		const colon = minutes_text.previousElementSibling.cloneNode(true);
		const seconds_text = minutes_text.cloneNode();
		minutes_text.after(colon, seconds_text);

		const row = timepicker.$minutes.parentElement.cloneNode(true);
		const slider = row.querySelector("input");
		Object.assign(slider, { name: "seconds", min: 0, max: 59, step: 1 });
		timepicker.$minutes.parentElement.after(row);

		const change_time = () =>
			datepicker.trigger("changeTime", {
				hours: timepicker.hours,
				minutes: timepicker.minutes,
			});
		slider.addEventListener("input", () => {
			const seconds = Number(slider.value);
			if (!datepicker.lastSelectedDate) change_time();
			datepicker.lastSelectedDate.setSeconds(seconds);
			change_time();
			render(datepicker.lastSelectedDate);
		});
		for (const event of ["mousedown", "focus"]) {
			slider.addEventListener(event, () => (datepicker.timepickerIsActive = true));
		}
		slider.addEventListener("blur", () => (datepicker.timepickerIsActive = false));
		for (const event of ["mouseenter", "mouseleave"]) {
			slider.addEventListener(event, () => seconds_text.classList.toggle("-focus-"));
		}

		render = (date) => {
			const seconds = date ? date.getSeconds() : 0;
			slider.value = seconds;
			seconds_text.textContent = String(seconds).padStart(2, "0");
		};
		render(datepicker.lastSelectedDate);
	};

	datepicker.on("changeLastSelectedDate", (date) => render?.(date));
	const show = datepicker.show.bind(datepicker);
	datepicker.show = () => {
		show();
		add_slider();
	};
	add_slider();
};

// AirDatepicker listens on window even when the input is detached.
function release_datepicker() {
	if (!this.datepicker) return;
	if (positioned_datepicker?.$target === this.$input[0]) positioned_datepicker = null;
	this.datepicker.destroy();
	this.datepicker = null;
}

let positioned_datepicker;
document.addEventListener(
	"scroll",
	() => {
		if (!positioned_datepicker?.$datepicker.classList.contains("-active-")) return;
		const { $target } = positioned_datepicker;
		const input = $target.getBoundingClientRect();
		if (document.elementFromPoint(input.left + 1, input.top + input.height / 2) !== $target) {
			$target.blur();
			return;
		}
		frappe.ui.form.position_datepicker(positioned_datepicker);
	},
	{ capture: true, passive: true }
);

frappe.ui.form.position_datepicker = ({ $datepicker, $target }) => {
	positioned_datepicker = { $datepicker, $target };
	const offset = 4;
	const input = $target.getBoundingClientRect();
	const picker = $datepicker.getBoundingClientRect();
	const visible_top = document.querySelector(".page-head")?.getBoundingClientRect().bottom || 0;
	const space_below = window.innerHeight - input.bottom;
	const space_above = input.top - Math.max(visible_top, 0);
	const above = space_below < picker.height + offset && space_above > picker.height + offset;
	const top = above ? input.top - picker.height - offset : input.bottom + offset;
	const left = frappe.utils.is_rtl() ? input.right - picker.width : input.left;
	$datepicker.style.top = `${top + window.scrollY}px`;
	$datepicker.style.left = `${Math.max(left, 0) + window.scrollX}px`;
};

frappe.ui.form.ControlTime = class ControlTime extends frappe.ui.form.ControlDate {
	set_formatted_input(value) {
		super.set_formatted_input(value);
	}
	make_input() {
		this.timepicker_only = true;
		super.make_input();
	}
	make_picker() {
		this.set_time_options();
		this.set_datepicker();
		this.refresh();
	}
	set_time_options() {
		let sysdefaults = frappe.boot.sysdefaults;

		let time_format =
			sysdefaults && sysdefaults.time_format ? sysdefaults.time_format : "HH:mm:ss";

		this.time_format = frappe.defaultTimeFormat;
		this.today_text = __("Now");
		this.datepicker_options = {
			locale: frappe.ui.form.get_datepicker_locale("en"),
			timepicker: true,
			onlyTimepicker: true,
			timeFormat: time_format.replace(":ss", ""),
			dateFormat: (date) => moment(date).format(time_format),
			startDate: frappe.datetime.now_time(true),
			position: frappe.ui.form.position_datepicker,
			keyboardNav: false,
			buttons: [this.get_today_button()],
		};
	}
	set_datepicker() {
		super.set_datepicker();
		frappe.ui.form.add_seconds_slider(this.datepicker);
	}
	get_now_date() {
		return frappe.datetime.now_time(true);
	}
	set_input(value) {
		super.set_input(value);
		if (!this.datepicker) {
			return;
		}
		if (!value) {
			this.clear_datepicker();
			return;
		}

		// sync the picker, else it writes its stale time back into the input when shown
		const selected_date = this.datepicker.selectedDates[0];
		const selected_time =
			selected_date && moment(selected_date).format(frappe.defaultTimeFormat);
		const time = moment(value, frappe.defaultTimeFormat);
		if (selected_time !== time.format(frappe.defaultTimeFormat)) {
			this.select_date_silently(frappe.datetime.moment_to_date_obj(time), {
				updateTime: true,
			});
		}
	}
	set_description() {
		const description = this.df.description
			? __(this.df.description, null, this.df.parent)
			: this.df.description;
		const { time_zone } = frappe.sys_defaults;
		if (!frappe.datetime.is_system_time_zone()) {
			if (!description) {
				this.df.description = time_zone;
			} else if (!description.includes(time_zone)) {
				this.df.description = description + "<br>" + time_zone;
			}
		}
		super.set_description();
	}
	parse(value) {
		if (value) {
			if (value == "Invalid date") {
				value = "";
			}
			return this.eval_expression(value, "time");
		}
		return value;
	}
	format_for_input(value) {
		if (value) {
			return frappe.datetime.str_to_user(value, true);
		}
		return "";
	}
	validate(value) {
		if (value && !frappe.datetime.validate(value)) {
			let sysdefaults = frappe.sys_defaults;
			let time_format =
				sysdefaults && sysdefaults.time_format ? sysdefaults.time_format : "HH:mm:ss";
			frappe.msgprint(__("Time {0} must be in format: {1}", [value, time_format]));
			return "";
		}
		return value;
	}
};

frappe.ui.form.ControlDatetime = class ControlDatetime extends frappe.ui.form.ControlDate {
	set_formatted_input(value) {
		if (this.timepicker_only) return;
		if (!this.datepicker) return;
		if (!value) {
			this.clear_datepicker();
			this.datepicker.setViewDate(this.get_now_date());
			return;
		} else if (value.toLowerCase() === "today") {
			value = this.get_now_date();
		} else if (value.toLowerCase() === "now") {
			value = frappe.datetime.now_datetime();
		}
		value = this.format_for_input(value);
		this.$input && this.$input.val(value);
		if (value) {
			this.sync_datepicker_state(frappe.datetime.user_to_obj(value));
		}
	}

	sync_datepicker_state(date) {
		const selected_date = this.datepicker.selectedDates[0];
		if (selected_date && selected_date.getTime() === date.getTime()) return;
		this.select_date_silently(date, { updateTime: true });
		this.datepicker.setViewDate(date);
	}

	set_datepicker() {
		super.set_datepicker();
		frappe.ui.form.add_seconds_slider(this.datepicker);
	}

	get_start_date() {
		this.value = this.value == null || this.value == "" ? undefined : this.value;
		let value = frappe.datetime.convert_to_user_tz(this.value);
		return frappe.datetime.str_to_obj(value);
	}
	set_date_options() {
		super.set_date_options();
		this.today_text = __("Now");
		let sysdefaults = frappe.boot.sysdefaults;
		this.date_format = frappe.defaultDatetimeFormat;
		let time_format =
			sysdefaults && sysdefaults.time_format ? sysdefaults.time_format : "HH:mm:ss";
		$.extend(this.datepicker_options, {
			timepicker: true,
			timeFormat: time_format.replace(":ss", ""),
			dateFormat: (date) =>
				frappe.datetime.obj_to_user(date) + " " + moment(date).format(time_format),
			onBeforeSelect: ({ date, datepicker }) => {
				const last = datepicker.lastSelectedDate;
				if (last && date.getTime() === moment(date).startOf("day").valueOf()) {
					date.setSeconds(last.getSeconds());
				}
				return true;
			},
		});
	}
	get_now_date() {
		return frappe.datetime.now_datetime(true);
	}
	parse(value) {
		if (value) {
			value = this.eval_expression(value, "datetime");

			if (!frappe.datetime.is_system_time_zone()) {
				value = frappe.datetime.convert_to_system_tz(value, true);
			}

			if (value == "Invalid date") {
				value = "";
			}
		}
		return value;
	}
	format_for_input(value) {
		if (!value) return "";
		return frappe.datetime.str_to_user(value, false);
	}
	set_description() {
		const description = this.df.description
			? __(this.df.description, null, this.df.parent)
			: this.df.description;
		const time_zone = this.get_user_time_zone();

		if (!this.df.hide_timezone) {
			// Always show the timezone when rendering the Datetime field since the datetime value will
			// always be in system_time_zone rather then local time.

			if (!description) {
				this.df.description = time_zone;
			} else if (!description.includes(time_zone)) {
				this.df.description = description + "<br>" + time_zone;
			}
		}
		super.set_description();
	}
	get_user_time_zone() {
		return frappe.boot.time_zone ? frappe.boot.time_zone.user : frappe.sys_defaults.time_zone;
	}
	get_model_value() {
		let value = super.get_model_value();
		if (!value && !this.doc) {
			value = this.last_value;
		}
		return !value ? "" : frappe.datetime.get_datetime_as_string(value);
	}
};

frappe.ui.form.ControlDateRange = class ControlDateRange extends frappe.ui.form.ControlData {
	make_input() {
		super.make_input();
		this.make_picker();
		this.refresh();
	}

	make_picker() {
		this.set_date_options();
		this.set_datepicker();
	}

	set_date_options() {
		const to = __("{0} to {1}").replace("{0}", "").replace("{1}", "");
		this.datepicker_options = {
			locale: frappe.ui.form.get_datepicker_locale(),
			range: true,
			autoClose: true,
			toggleSelected: false,
			minDate: this.df.min_date,
			maxDate: this.df.max_date,
			firstDay: frappe.datetime.get_first_day_of_the_week_index(),
			position: frappe.ui.form.position_datepicker,
			dateFormat: frappe.datetime.get_user_date_fmt().replace("mm", "MM"),
			multipleDatesSeparator: to,
		};
	}
	release_datepicker() {
		release_datepicker.call(this);
	}
	set_datepicker() {
		this.datepicker = new AirDatepicker(this.$input[0], this.datepicker_options);
	}
	set_input(value, value2) {
		this.last_value = this.value;
		if (value && value2) {
			this.value = [value, value2];
		} else {
			this.value = value;
		}
		if (this.value) {
			let formatted = this.format_for_input(this.value[0], this.value[1]);
			this.$input && this.$input.val(formatted);
		} else {
			this.$input && this.$input.val("");
		}
		this.set_disp_area(value || "");
		this.set_mandatory && this.set_mandatory(value);
	}
	parse(value) {
		if (value == undefined || typeof value == "object") return value;

		// replace the separator (which can be in user language) with comma
		const to = __("{0} to {1}").replace("{0}", "").replace("{1}", "");
		value = value && value.replace(to, ",");

		if (value && value.includes(",")) {
			var vals = value.split(",");
			var from_date = moment(frappe.datetime.user_to_obj(vals[0])).format("YYYY-MM-DD");
			var to_date = moment(frappe.datetime.user_to_obj(vals[vals.length - 1])).format(
				"YYYY-MM-DD"
			);
			return [from_date, to_date];
		}
	}
	validate(value) {
		if (Array.isArray(value) && !value.every((date) => frappe.datetime.validate(date))) {
			return "";
		}
		return super.validate(value);
	}
	format_for_input(value1, value2) {
		if (value1 && value2) {
			value1 = frappe.datetime.str_to_user(value1, false, true);
			value2 = frappe.datetime.str_to_user(value2, false, true);
			return __("{0} to {1}", [value1, value2]);
		}
		return "";
	}
};
