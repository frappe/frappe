// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

frappe.provide("frappe.tags");

const avatar = (hue) => [`--${hue}-avatar-bg`, `--${hue}-avatar-color`];
// Tag `color` option -> [background, text] tokens. The avatar pairs are the ones
// frappe.get_palette draws tags in, so a stored Desk colour looks as it did before.
const TAG_COLOR_TOKENS = {
	Gray: avatar("gray"),
	Black: ["--bg-dark-gray", "--text-on-dark-gray"],
	Blue: avatar("blue"),
	Green: avatar("green"),
	Teal: avatar("dark-green"),
	Red: avatar("red"),
	Pink: avatar("pink"),
	Orange: avatar("orange"),
	Amber: avatar("yellow"),
	Yellow: avatar("yellow"),
	Cyan: ["--bg-cyan", "--text-on-cyan"],
	Violet: avatar("purple"),
	Purple: avatar("purple"),
};

Object.assign(frappe.tags, {
	colors: {},

	// One call per page; reset_colors() makes the next call fetch again.
	load_colors() {
		if (!frappe.tags._colors_promise) {
			frappe.tags._colors_promise = frappe
				.xcall("frappe.desk.doctype.tag.tag.get_tag_colors", {}, "GET")
				.then((colors) => (frappe.tags.colors = colors || {}))
				.catch(() => (frappe.tags._colors_promise = null));
		}
		return frappe.tags._colors_promise;
	},

	reset_colors() {
		frappe.tags._colors_promise = null;
	},

	/** Inline style for a tag pill in its stored colour, or "" when the tag has none. */
	color_style(tag) {
		const tokens = TAG_COLOR_TOKENS[frappe.tags.colors[tag]];
		return tokens ? `background-color: var(${tokens[0]}); color: var(${tokens[1]});` : "";
	},
});

frappe.ui.Tags = class {
	constructor({ parent, placeholder, tagsList, onTagAdd, onTagRemove, onTagClick, onChange }) {
		this.tagsList = tagsList || [];
		this.onTagAdd = onTagAdd;
		this.onTagRemove = onTagRemove;
		this.onTagClick = onTagClick;
		this.onChange = onChange;

		this.setup(parent, placeholder);
	}

	setup(parent, placeholder) {
		this.$ul = parent;
		this.$input = $(`<input class="tags-input form-control mt-2"></input>`);

		this.$inputWrapper = this.get_list_element(this.$input);
		this.$placeholder =
			$(`<button class="add-tags-btn text-muted btn btn-link icon-btn" id="add_tags">
				${__(placeholder)}
			</button>`);
		this.$placeholder.appendTo(this.$ul.find(".form-sidebar-items"));
		this.$inputWrapper.appendTo(this.$ul);

		this.deactivate();
		this.bind();
		this.boot();
	}

	bind() {
		const me = this;
		const select_tag = function () {
			const tagValue = frappe.utils.xss_sanitise(me.$input.val());
			me.addTag(tagValue);
			me.$input.val("");
		};

		const activate_input = () => {
			this.activate();
			this.$input.focus();
		};

		this.$input.keypress((e) => {
			if (e.which == 13 || e.keyCode == 13) {
				// Triggers event when <enter> is pressed
				this.$input.trigger("enter-pressed-in-addtag");
			}
		});
		this.$input.focusout(select_tag);

		this.$input.on("input-selected", () => {
			// Adds tag if a input is selected
			select_tag();
			this.deactivate();
		});

		this.$input.on("blur", () => {
			this.deactivate();
		});

		this.$placeholder.on("click", activate_input);
		this.$ul.find(".tags-label").on("click", activate_input);
	}

	boot() {
		this.addTags(this.tagsList);
	}

	activate() {
		this.$placeholder.hide();
		this.$inputWrapper.show();
	}

	deactivate() {
		this.$inputWrapper.hide();
		this.$placeholder.show();
	}

	addTag(label) {
		if (label && label !== "" && !this.tagsList.includes(label)) {
			let $tag = this.get_tag(label);
			let row = this.get_list_element($tag, "form-tag-row");
			row.insertAfter(this.$inputWrapper);
			this.tagsList.push(label);
			this.onTagAdd && this.onTagAdd(label);
		}
	}

	removeTag(label) {
		label = frappe.utils.xss_sanitise(label);
		if (this.tagsList.includes(label)) {
			this.tagsList.splice(this.tagsList.indexOf(label), 1);
			this.onTagRemove && this.onTagRemove(label);
		}
	}

	addTags(labels) {
		labels.map(this.addTag.bind(this));
	}

	clearTags() {
		this.$ul.find(".form-tag-row").remove();
		this.tagsList = [];
	}

	get_list_element($element, class_name = "") {
		let $li = $(`<div class="${class_name}"></div>`);
		$element.appendTo($li);
		return $li;
	}

	get_tag(label) {
		let colored = true;
		let $tag = frappe.get_data_pill(
			label,
			label,
			(target, pill_wrapper) => {
				this.removeTag(target);
				pill_wrapper.closest(".form-tag-row").remove();
			},
			null,
			colored
		);
		if (this.onTagClick) {
			$tag.on("click", ".pill-label", () => {
				this.onTagClick(label);
			});
		}
		const paint = () => {
			const style = frappe.tags.color_style(label);
			if (style) $tag.removeAttr("data-theme").attr("style", style);
		};
		paint();
		frappe.tags.load_colors().then(paint);
		return $tag;
	}
};
