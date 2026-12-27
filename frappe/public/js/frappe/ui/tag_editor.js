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
		frappe.model.set_value(
			this.frm.doctype,
			this.frm.docname,
			"_user_tags",
			this.user_tags,
			null,
			true
		);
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
					me.queue_call("add_tag", tag, (editor, message) => {
						// The server reuses an existing Tag's spelling, so the pill must show it
						const stored = message || tag;
						// add_tag may have created the Tag with a colour; refresh() repaints from the cache
						if (!(stored in frappe.tags.colors)) frappe.tags.reset_colors();
						const user_tags = editor.user_tags ? editor.user_tags.split(",") : [];
						if (!user_tags.includes(stored)) user_tags.push(stored);
						editor.update_user_tags(user_tags.join(","));
					});
				}
			},
			onTagRemove: (tag) => {
				if (!me.refreshing) {
					me.queue_call("remove_tag", tag, (editor) => {
						const user_tags = editor.user_tags.split(",");
						const index = user_tags.indexOf(tag);
						if (index !== -1) user_tags.splice(index, 1);
						editor.update_user_tags(user_tags.join(","));
					});
				}
			},
		});
		if (frappe.ui.form.is_combobox_link_enabled()) this.setup_combobox();
		else this.setup_awesomplete();
		this.setup_complete = true;
	}
	// one call at a time per form: add_tag and remove_tag each rewrite _user_tags on the server.
	// The reply goes to the form's editor of that time (frm.refresh() builds a new one),
	// and is dropped once another document is open.
	queue_call(method, tag, on_done) {
		const frm = this.frm;
		const args = this.get_args(tag);
		const editor = () => (frm.docname === args.dn ? frm.tags : null);
		frm.tag_calls = (frm.tag_calls || Promise.resolve()).then(
			() =>
				new Promise((resolve) =>
					frappe.call({
						method: `frappe.desk.doctype.tag.tag.${method}`,
						args,
						callback: (r) => editor() && on_done(editor(), r.message),
						error: () => editor()?.refresh(editor().user_tags),
						// also on a deadlock or an expired session, which call neither
						always: () => setTimeout(resolve),
					})
				)
		);
	}
	setup_combobox() {
		const combobox = (this.combobox = new frappe.ui.Combobox({
			value_input: true,
			open_on_focus: true,
			label: __("Add a tag"),
			placeholder: __("Add a tag"),
			search_placeholder: __("Search or create a tag"),
			clear_button: false,
			chevron: false,
			filterable: false,
			options: (query) => this.get_tag_options(query),
			on_change: (value) => value && this.pick_tag(value),
			on_close: (reason) => {
				const had_focus = combobox.trigger_el.contains(document.activeElement);
				this.tags.deactivate();
				if (had_focus && !["outside", "tab"].includes(reason))
					this.tags.$placeholder.focus();
			},
		}));
		combobox.$trigger.addClass("tags-combobox mt-2");
		this.tags.$input.replaceWith(combobox.$trigger);
		const activate = () => {
			this.tags.activate();
			combobox.focus();
			combobox.open();
		};
		this.tags.$placeholder.off("click").on("click", activate);
		this.wrapper.find(".tags-label").off("click").on("click", activate);
	}
	get_tag_options(query) {
		return frappe
			.xcall("frappe.desk.doctype.tag.tag.get_tags", {
				doctype: this.frm.doctype,
				txt: query.toLowerCase(),
			})
			.then((tags) => {
				tags = tags || [];
				const options = tags
					.filter((tag) => !this.tags.tagsList.includes(tag))
					.map((tag) => ({ label: tag, value: tag }));
				const typed = query.trim();
				const same = (tag) => tag.toLowerCase() === typed.toLowerCase();
				// the tag that was typed in full comes first, so Enter adds it;
				// already on the document, nothing else is offered in its place
				if (typed && tags.some(same)) {
					if (this.tags.tagsList.some(same)) return [];
					return options.sort((a, b) => same(b.value) - same(a.value));
				}
				if (!typed) return options;
				const create = {
					label: __("Create tag {0}", [typed]),
					value: typed,
					icon: "plus",
					...this.get_create_block(typed),
				};
				// a refused name lists nothing Enter could pick instead;
				// else first, so Enter adds what was typed, even before the list loads
				return create.disabled ? [create] : [create, ...options];
			});
	}
	// names the server refuses
	get_create_block(name) {
		let reason;
		if (name.includes(",")) reason = __("Cannot contain a comma");
		else if (/[<>]/.test(name)) reason = __("Cannot contain {0} or {1}", ["<", ">"]);
		else if (name.startsWith("New Tag")) reason = __("Cannot start with {0}", ["New Tag"]);
		return reason ? { disabled: true, description: reason } : {};
	}
	pick_tag(tag) {
		this.combobox.set_value("");
		tag = tag.trim();
		if (tag) this.tags.addTag(tag);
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
		const focused = document.activeElement?.closest(".form-tag")?.dataset.tag;
		try {
			me.tags.clearTags();
			if (user_tags) {
				me.user_tags = user_tags;
				me.tags.addTags(user_tags.split(","));
			}
			if (focused) {
				me.wrapper
					.find(".form-tag")
					.filter((_, el) => el.dataset.tag === focused)
					.trigger("focus");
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
