// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

frappe.provide("frappe.tags");

const tint = (hue) => [`--surface-${hue}-2`, `--ink-${hue}-8`];
// Tag `color` option -> [background, text] tokens; Gray and Black match the badge's gray.
const TAG_COLOR_TOKENS = {
	Gray: ["--surface-gray-2", "--ink-gray-6"],
	Black: ["--surface-gray-10", "--ink-base"],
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
		let $tag = frappe.ui.badge({
			label: label,
			theme: this.get_tag_theme(label),
			size: "lg",
			icon_right: "x",
			css_class: "form-tag",
			title: label,
		});

		// the badge's label span; also the onTagClick target
		$tag.find(".es-badge__label").addClass("pill-label ellipsis");

		// the ✕ is the only click target — the badge itself stays inert
		const $remove = $tag.find(".es-badge__affix");
		$remove
			.attr({ role: "button", tabindex: 0, "aria-label": __("Remove") })
			.on("click", () => {
				this.removeTag(label);
				$tag.closest(".form-tag-row").remove();
			})
			.on("keydown", (e) => {
				if (e.key === "Enter" || e.key === " ") {
					e.preventDefault();
					$remove.trigger("click");
				}
			});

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

	get_tag_theme(label) {
		// same tag → same color; desk_tag_color in tag.py stores this colour on new Desk tags
		const themes = ["blue", "green", "amber", "red", "violet"];
		let hash = 0;
		for (let i = 0; i < label.length; i++) {
			hash = (hash * 31 + label.charCodeAt(i)) % 997;
		}
		return themes[hash % themes.length];
	}
};

frappe.ui.TagEditor = class TagEditor {
	constructor(opts) {
		/* docs:
		Arguments

		- parent
		- user_tags
		- doctype
		- docname
		*/
		$.extend(this, opts);

		this.setup_tags();

		if (!this.user_tags) {
			this.user_tags = "";
		}
		this.initialized = true;
		this.refresh(this.user_tags);
	}
	update_user_tags(tags_string) {
		this.user_tags = tags_string;
		frappe.model.set_value(this.frm.doctype, this.frm.docname, "_user_tags", this.user_tags);
		this.on_change && this.on_change(this.user_tags);
		frappe.tags.utils.fetch_tags();
	}
	setup_tags() {
		var me = this;

		// hidden form, does not have parent
		if (!this.parent) {
			return;
		}

		this.wrapper = this.parent;
		if (!this.wrapper.length) return;

		this.tags = new frappe.ui.Tags({
			parent: this.wrapper,
			placeholder: frappe.utils.icon("plus", "sm"),
			onTagAdd: (tag) => {
				if (me.initialized && !me.refreshing) {
					return frappe.call({
						method: "frappe.desk.doctype.tag.tag.add_tag",
						args: me.get_args(tag),
						callback: function (r) {
							// The server reuses an existing Tag's spelling, so the pill must show r.message
							const stored = r.message || tag;
							// add_tag may have created the Tag with a colour; refresh() repaints from the cache
							if (!(stored in frappe.tags.colors)) frappe.tags.reset_colors();
							var user_tags = me.user_tags ? me.user_tags.split(",") : [];
							if (!user_tags.includes(stored)) user_tags.push(stored);
							me.update_user_tags(user_tags.join(","));
						},
					});
				}
			},
			onTagRemove: (tag) => {
				if (!me.refreshing) {
					return frappe.call({
						method: "frappe.desk.doctype.tag.tag.remove_tag",
						args: me.get_args(tag),
						callback: function (r) {
							var user_tags = me.user_tags.split(",");
							user_tags.splice(user_tags.indexOf(tag), 1);
							me.update_user_tags(user_tags.join(","));
						},
					});
				}
			},
		});
		this.setup_awesomplete();
		this.setup_complete = true;
	}
	setup_awesomplete() {
		var me = this;
		var $input = this.wrapper.find("input.tags-input");
		var input = $input.get(0);
		this.awesomplete = new Awesomplete(input, {
			minChars: 0,
			maxItems: 99,
			list: [],
		});
		$input.on("awesomplete-open", function (e) {
			$input.attr("state", "open");
		});
		$input.on("awesomplete-close", function (e) {
			$input.attr("state", "closed");
		});
		$input.on("input", function (e) {
			var value = e.target.value;
			frappe.call({
				method: "frappe.desk.doctype.tag.tag.get_tags",
				args: {
					doctype: me.frm.doctype,
					txt: value.toLowerCase(),
				},
				type: "QUERY",
				callback: function (r) {
					me.awesomplete.list = r.message;
				},
			});
		});
		$input.on("focus", function (e) {
			if ($input.attr("state") != "open") {
				$input.trigger("input");
			}
		});
		$input.on("enter-pressed-in-addtag", function (e) {
			var value = e.target.value;
			// If user typed something, use exactly what they typed
			// Don't override with suggestions - let user create new tags
			if (value && value.trim()) {
				$input.trigger("input-selected");
				return;
			}
			// Only fetch suggestions if input is empty
			frappe.call({
				method: "frappe.desk.doctype.tag.tag.get_tags",
				args: {
					doctype: me.frm.doctype,
					txt: value.toLowerCase(),
				},
				type: "QUERY",
				callback: function (r) {
					// Updates input to suggestion value (if any) on <enter>
					if (r.message.length) $input.val(r.message[0]);
					$input.trigger("input-selected");
				},
			});
		});
	}
	get_args(tag) {
		return {
			tag: tag,
			dt: this.frm.doctype,
			dn: this.frm.docname,
		};
	}
	refresh(user_tags) {
		var me = this;
		if (!this.initialized || !this.setup_complete || this.refreshing) return;

		me.refreshing = true;
		try {
			me.tags.clearTags();
			if (user_tags) {
				me.user_tags = user_tags;
				me.tags.addTags(user_tags.split(","));
			}
		} catch (e) {
			me.refreshing = false;
			// wtf bug
			setTimeout(function () {
				me.refresh();
			}, 100);
		}
		me.refreshing = false;
	}
};
