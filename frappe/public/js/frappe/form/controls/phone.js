import { get_country_flag_url } from "../../utils/country_flag_url.js";

frappe.ui.form.ControlPhone = class ControlPhone extends frappe.ui.form.ControlData {
	async make_input() {
		const [{ default: PhonePicker }] = await Promise.all([
			import("../../phone_picker/phone_picker.js"),
			this.setup_country_codes(),
		]);
		// The field may have refreshed again while the picker was loading.
		if (this.has_input) return;
		super.make_input();
		this.setup_country_code_picker(PhonePicker);
		this.input_events();
		this.set_formatted_input(this.value);
		this.set_default_country();
	}

	async setup_country_codes() {
		const key = "country_code_info";
		let cached = null;
		try {
			cached = JSON.parse(localStorage.getItem(key));
		} catch (e) {
			console.warn(e);
		}
		if (cached?.version && cached.version === window._version_number) {
			this.country_codes = cached.country_codes;
		} else {
			const data = await frappe.xcall(
				"frappe.geo.country_info.get_country_timezone_info",
				undefined,
				"GET"
			);
			this.country_codes = data?.country_info;
			try {
				localStorage.setItem(
					key,
					JSON.stringify({
						version: window._version_number,
						country_codes: this.country_codes,
					})
				);
			} catch (e) {
				console.warn(e);
			}
		}
	}

	set_default_country() {
		if (!this.get_value()) {
			const default_country = frappe.sys_defaults?.country || "India";
			if (this.country_code_picker && this.country_codes?.[default_country]) {
				this.country_code_picker.on_change(default_country, false);
			}
		}
	}

	input_events() {
		this.$input.keydown((e) => {
			const key_code = e.keyCode;
			if ([frappe.ui.keyCode.BACKSPACE].includes(key_code)) {
				if (this.$input.val().length == 0) {
					this.country_code_picker.reset();
				}
			}
		});

		// Replaces code when selected and removes previously selected.
		this.country_code_picker.on_change = (country, focus = true) => {
			if (!country) {
				return this.reset_input();
			}
			this.selected_country = country;
			const country_code = this.country_codes[country].code;
			const country_isd = this.country_codes[country].isd;
			this.set_flag(country_code);
			this.$icon = this.selected_icon.find("svg");
			this.$flag = this.selected_icon.find("img");

			if (!this.$icon.hasClass("hide")) {
				this.$icon.toggleClass("hide");
			}
			if (!this.$flag.length) {
				this.selected_icon.prepend(this.get_country_flag(country));
			}
			if (!this.$isd.length) {
				this.selected_icon.append($(`<span class= "country"> ${country_isd}</span>`));
			} else {
				this.$isd.text(country_isd);
			}
			if (this.$input.val()) {
				this.set_value(this.get_country(country) + "-" + this.$input.val());
			}
			this.update_padding();
			// hide popover and focus input
			this.popover?.close();
			if (focus) {
				this.$input.focus();
			}
		};

		this.$wrapper.find(".selected-phone").on("click", (e) => e.stopPropagation());
	}

	setup_country_code_picker(PhonePicker) {
		let picker_wrapper = $("<div>");
		this.country_code_picker = new PhonePicker({
			parent: picker_wrapper,
			countries: this.country_codes,
		});

		// Default icon when nothing is selected.
		this.selected_icon = this.$wrapper.find(".selected-phone");
		if (!this.selected_icon.length) {
			this.selected_icon = $(
				`<div class="selected-phone">${frappe.utils.icon("chevron-down", "sm")}</div>`
			);
			this.selected_icon.insertAfter(this.$input);
			this.selected_icon.append($(`<span class= "country"></span>`));
			this.$isd = this.selected_icon.find(".country");
		}

		this.popover = new frappe.ui.Popover({
			trigger: this.selected_icon,
			content: () => picker_wrapper[0],
			offset: 9,
			css_class: "phone-picker-popover",
			on_open: () => {
				this.country_code_picker.refresh();
				this.country_code_picker.search_input.focus();
				$(window).on("hashchange.phone-popover", () => this.popover.close());
			},
			on_close: () => $(window).off("hashchange.phone-popover"),
		});
	}

	refresh() {
		if (this.docname !== this.last_docname) {
			this.last_docname = this.docname;
			this.reset_input();
		}
		super.refresh();
		// Previously opened doc values showing up on a new doc
		// Previously opened doc values showing up on other docs where phone fields is empty

		if (!this.get_value()) {
			this.reset_input();
			this.set_default_country();
		}
	}

	reset_input() {
		if (!this.$input) return;
		this.selected_country = null;
		this.$input.val("");
		this.$wrapper.find(".country").text("");
		if (this.selected_icon.find("svg").hasClass("hide")) {
			this.selected_icon.find("svg").toggleClass("hide");
			this.selected_icon.find("img").addClass("hide");
		}
		this.$input.css("padding-left", 30);
	}

	parse(value) {
		const { isd, number } = this.split_isd(value);
		return isd ? `${isd}-${number}` : value;
	}

	set_formatted_input(value) {
		if (!this.selected_icon) return;
		const { isd, number } = this.split_isd(value);
		if (isd) {
			if (!this.selected_icon.find("svg").hasClass("hide")) {
				this.selected_icon.find("svg").toggleClass("hide");
			}
			this.get_country_code_and_change_flag(isd);
			this.country_code_picker.set_country(isd);
			this.country_code_picker.refresh();
			if (
				this.country_code_picker.country &&
				this.country_code_picker.country !== this.$isd.text()
			) {
				this.$isd.length && this.$isd.text(isd);
			}
			this.update_padding();
		} else if (this.$isd.text().trim() && number && !number.startsWith("+")) {
			let code_number = this.$isd.text() + "-" + number;
			this.set_value(code_number);
		} else if (number) {
			this.reset_input();
		}
		this.$input.val(number);
	}

	split_isd(value) {
		value = cstr(value).trim();
		const isds = Object.values(this.country_codes || {})
			.map((info) => info.isd)
			.filter(Boolean);
		const [before_hyphen, ...after_hyphen] = value.split("-");
		if (after_hyphen.length && isds.includes(before_hyphen)) {
			return { isd: before_hyphen, number: after_hyphen.join("-") };
		}
		const isd = isds
			.filter((code) => value.startsWith(code) && value.length > code.length)
			.sort((a, b) => b.length - a.length)[0];
		if (isd) return { isd, number: value.slice(isd.length).trim() };
		return { isd: "", number: value };
	}

	get_value() {
		return this.value;
	}

	set_flag(country_code) {
		this.selected_icon.find("img").attr("src", get_country_flag_url(country_code));
		this.$icon = this.selected_icon.find("img");
		this.$icon.hasClass("hide") && this.$icon.toggleClass("hide");
	}

	// country_code for India is 'in'
	get_country_code_and_change_flag(isd) {
		const country = this.get_country_for_isd(isd);
		if (!country) return;
		if (this.selected_icon.find("img").length) {
			this.set_flag(this.country_codes[country].code);
		} else {
			this.selected_icon.prepend(this.get_country_flag(country));
			this.selected_icon.find("svg").addClass("hide");
		}
	}

	get_country_for_isd(isd) {
		const matches = Object.keys(this.country_codes).filter(
			(country) => this.country_codes[country].isd === isd
		);
		// several countries share an ISD (+1, +7): keep the one the user picked
		for (const country of [this.selected_country, frappe.sys_defaults?.country]) {
			if (matches.includes(country)) return country;
		}
		return matches.at(-1);
	}

	get_country(country) {
		const country_codes = this.country_codes;
		return country_codes[country].isd;
	}

	get_country_flag(country) {
		const country_codes = this.country_codes;
		let code = country_codes[country].code;
		return frappe.utils.flag(code);
	}

	update_padding() {
		let len = this.$isd.text().length;
		let diff = len - 2;
		let prop = frappe.utils.is_rtl() ? "padding-right" : "padding-left";
		this.$input.css(prop, len > 2 ? 60 + diff * 7 : 60);
	}
};
