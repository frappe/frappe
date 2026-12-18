// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

frappe.provide("frappe.tags");

const tint = (hue) => [
	`--surface-${hue}-2`,
	`--ink-${hue}-8`,
	`--surface-${hue}-3`,
	`--surface-${hue}-4`,
];
// Tag `color` option -> [fill, text, hover, pressed] tokens; Gray and Black match the badge's gray.
const TAG_COLOR_TOKENS = {
	Gray: ["--surface-gray-2", "--ink-gray-6", "--surface-gray-3", "--surface-gray-4"],
	Black: ["--surface-gray-10", "--ink-base", "--surface-gray-9", "--surface-gray-8"],
	...Object.fromEntries(
		[
			"Blue",
			"Green",
			"Red",
			"Pink",
			"Orange",
			"Amber",
			"Yellow",
			"Cyan",
			"Teal",
			"Violet",
			"Purple",
		].map((name) => [name, tint(name.toLowerCase())])
	),
};
const TAG_COLOR_VARS = ["--tg-fill", "--tg-fg", "--tg-hover", "--tg-press"];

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

	/** The same colour for a frappe.ui.tag, with its hover and pressed shades. */
	tag_style(tag) {
		const tokens = TAG_COLOR_TOKENS[frappe.tags.colors[tag]];
		return tokens
			? TAG_COLOR_VARS.map((name, i) => `${name}: var(${tokens[i]});`).join(" ")
			: "";
	},

	/** The colour a tag shows until its stored one loads; desk_tag_color in tag.py stores the same. */
	theme(tag) {
		const themes = ["blue", "green", "amber", "red", "violet"];
		let hash = 0;
		for (let i = 0; i < tag.length; i++) {
			hash = (hash * 31 + tag.charCodeAt(i)) % 997;
		}
		return themes[hash % themes.length];
	},

	tag_opts(tag, opts = {}) {
		const style = frappe.tags.tag_style(tag);
		return {
			label: tag,
			title: tag,
			theme: style ? undefined : frappe.tags.theme(tag),
			...opts,
			attrs: { "data-tag": tag, ...(style && { style }), ...opts.attrs },
		};
	},

	/** A user tag as markup (frappe.ui.tag.html options); paint() gives it its stored colour later. */
	html(tag, opts) {
		return frappe.ui.tag.html(frappe.tags.tag_opts(tag, opts));
	},

	/** A user tag as an element (frappe.ui.tag options), in its stored colour once that loads. */
	make(tag, opts) {
		const $tag = frappe.ui.tag(frappe.tags.tag_opts(tag, opts));
		frappe.tags.paint($tag);
		return $tag;
	},

	/** Gives the tags in $tags (`[data-tag]`) their stored colours once those load. */
	paint($tags) {
		if (!$tags.length) return;
		frappe.tags.load_colors().then(() => {
			$tags.each((_, el) => {
				const style = frappe.tags.tag_style(el.dataset.tag);
				if (!style) return;
				el.removeAttribute("data-theme");
				el.setAttribute("style", style);
			});
		});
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
			$(`<button type="button" class="es-button add-tags-btn" data-variant="ghost" data-icon-button="true" title="${__(
				"Add Tags"
			)}" aria-label="${__("Add Tags")}">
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
		// invisible, not hidden: the Tags row keeps its height
		this.$placeholder.addClass("invisible");
		this.$inputWrapper.show();
	}

	deactivate() {
		this.$inputWrapper.hide();
		this.$placeholder.removeClass("invisible");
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
		const $tag = frappe.tags.make(label, {
			css_class: "form-tag",
			dismissible: true,
			ondismiss: () => {
				const had_focus = $tag[0].contains(document.activeElement);
				const $row = $tag.closest(".form-tag-row");
				const $near = $row.next(".form-tag-row").length
					? $row.next()
					: $row.prev(".form-tag-row");
				this.removeTag(label);
				$row.remove();
				if (had_focus) ($near.find(".form-tag")[0] || this.$placeholder[0]).focus();
			},
			onclick: this.onTagClick && (() => this.onTagClick(label)),
		});
		return $tag;
	}
};
