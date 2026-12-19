// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

frappe.provide("frappe.search");
frappe.provide("frappe.tags");

frappe.search.AwesomeBar = class AwesomeBar {
	setup(element) {
		$(".navbar-search-bar").removeClass("hidden");

		this.options = [];
		this.global_results = [];

		this.setup_search_modal(element);

		frappe.search.utils.setup_recent();
		this.setup_page_change_event();
	}

	setup_search_modal(element) {
		let $search_element = $(element);

		let search_modal = new frappe.get_modal("Search", "");
		this.search_modal = search_modal;
		search_modal.removeClass("fade");
		this.modal = new frappe.ui.Modal({
			element: search_modal,
			position: "top",
			on_shown: () => {
				const input = search_modal.find("#navbar-search").get(0);
				setTimeout(() => input.focus(), 10);
			},
			on_hide: () => {
				this._hook_search_seq = (this._hook_search_seq || 0) + 1;
				this.scope = null;
			},
		});

		let search_modal_body = `<div class="align-baseline flex p-2 relative navbar-modal-wrapper">
			<input
				id="navbar-search"
				type="text"
				class="form-control bg-transparent shadow-none" aria-haspopup="true"
				placeholder="${__("Search or type > for commands")}" autocomplete="off"
			/>
			<div class="modal-divider"></div>
		</div>`;

		let search_modal_footer = `<div class="awesomebar-modal-footer flex justify-between w-full">
			<div class="help-navigation">
				<span class="help-item-navigate">
					<span class="help-item">${frappe.utils.icon("arrow-up", "xs")}</span>
					<span class="help-item">${frappe.utils.icon("arrow-down", "xs")}</span>
					<span>${__("to navigate")}</span>
				</span>
				<span class="help-item-navigate awesomebar-hint-tab hide">
					<span class="help-item help-item-escape">Tab</span>
					<span class="awesomebar-hint-text"></span>
				</span>
				<span class="help-item-navigate awesomebar-hint-back hide">
					<span class="help-item help-item-escape">⌫</span>
					<span>${__("to go back")}</span>
				</span>
				<span class="help-item-navigate awesomebar-tip"></span>
			</div>
		</div>`;

		search_modal.find(".modal-body").css("padding", "0").html(search_modal_body);
		search_modal.find(".modal-header").css("display", "none");
		search_modal
			.find(".modal-footer")
			.removeClass("hide")
			.addClass("cool-awesomebar-modal-footer")
			.html(search_modal_footer);

		$(document).on("click", element, () => {
			if (this.is_open()) {
				this.close();
				return;
			}
			this.open();
		});
	}

	open(txt) {
		if (!this.modal) return;
		this.modal.show();
		this.setup_event_listeners(this.search_modal);
		this.set_scope(this.get_page_scope());
		this.load_form_connection_counts();
		this.show_next_tip();
		if (txt) {
			this.search_modal.find("#navbar-search").val(txt).trigger("input");
		}
	}

	get_page_scope() {
		const route = frappe.get_route();
		if (!["List", "Form", "Tree"].includes(route[0])) return null;
		return this.get_searchable_doctype(route[1]);
	}

	get_searchable_doctype(doctype) {
		if (!doctype || frappe.boot.single_types.includes(doctype)) return null;
		return frappe.boot.user.can_search.includes(doctype) ? doctype : null;
	}

	set_scope(doctype, from_tab = false) {
		this.scope = doctype || null;
		this.scope_from_tab = Boolean(this.scope && from_tab);
		this.search_modal
			.find(".awesomebar-scope-crumb")
			.text(this.scope_from_tab ? `${__(this.scope)} ›` : "")
			.toggleClass("hide", !this.scope_from_tab);
		this.search_modal
			.find("#navbar-search")
			.attr(
				"placeholder",
				this.scope && !this.scope_from_tab
					? __("Search {0} or type > for commands", [__(this.scope)])
					: __("Search or type > for commands")
			);
		this.update_hints();
	}

	show_next_tip() {
		const mod = frappe.utils.is_mac() ? "⌘" : "Ctrl+";
		const tips = [
			[`${mod}↵`, __("to open in a new tab")],
			[frappe.ui.keys.get_shortcut_label("shift+ctrl+k"), __("for page commands")],
			["Tab", __("on a list result to search its records")],
		];
		if (this.get_current_form()) {
			tips.push(["Aa", __("type a field name to jump to it")]);
		}
		this.tip_index = ((this.tip_index ?? -1) + 1) % tips.length;
		const [key, text] = tips[this.tip_index];
		this.search_modal
			.find(".awesomebar-tip")
			.empty()
			.append(
				$('<span class="help-item help-item-escape"></span>').text(key),
				$("<span></span>").text(text)
			);
	}

	update_hints() {
		const back = this.scope_from_tab && !this.search_modal.find("#navbar-search").val();
		const tab = !back && this.awesomplete && this.get_tab_scope(this.awesomplete);
		this.search_modal
			.find(".awesomebar-hint-tab")
			.toggleClass("hide", !tab)
			.find(".awesomebar-hint-text")
			.text(tab ? __("to search {0}", [__(tab)]) : "");
		this.search_modal.find(".awesomebar-hint-back").toggleClass("hide", !back);
		this.search_modal.find(".awesomebar-tip").toggleClass("hide", Boolean(tab || back));
	}

	close() {
		if (!this.is_open()) return;
		this.modal.hide();
	}

	is_open() {
		return Boolean(this.search_modal?.hasClass("show"));
	}

	setup_event_listeners(search_modal) {
		// Listeners and the Awesomplete dropdown only need to be set up once.
		// Re-running this on every open creates duplicate dropdowns and shows results twice.
		if (this.awesomplete) return;

		var me = this;
		let $input = search_modal.find("#navbar-search");
		let input = $input.get(0);

		var awesomplete = new Awesomplete(input, {
			minChars: 0,
			maxItems: 99,
			autoFirst: true,
			list: [],
			container: function (input) {
				let container = document.createElement("div");
				container.className = "awesomplete";
				let input_row = document.createElement("div");
				input_row.className = "awesomebar-input-row";
				let icon = document.createElement("span");
				icon.className = "awesomebar-search-icon";
				icon.setAttribute("aria-hidden", "true");
				icon.innerHTML = frappe.utils.icon("search", "sm");
				input.parentNode.insertBefore(container, input);
				let crumb = document.createElement("span");
				crumb.className = "awesomebar-scope-crumb hide";
				input_row.appendChild(icon);
				input_row.appendChild(crumb);
				input_row.appendChild(input);
				container.appendChild(input_row);
				return container;
			},
			filter: function (text, term) {
				return true;
			},
			data: function (item, input) {
				return {
					label: item.index || "",
					value: item.value,
				};
			},
			item: function (item, term) {
				const d = this.get_item(item.value);
				let target = "#";
				if (is_external_url(d.route) || is_in_app_path(d.route)) {
					target = first_route(d.route);
				} else if (d.route) {
					target = frappe.router.make_url(
						frappe.router.convert_from_standard_route(
							frappe.router.get_route_from_arguments(
								typeof d.route === "string" ? [d.route] : d.route
							)
						)
					);
				}
				let html = `<kbd class="awesomebar-enter-hint float-right">↵</kbd><span>${__(
					d.label || d.value
				)}</span>`;

				if (d.description && d.value !== d.description) {
					html +=
						'<br><span class="text-muted ellipsis">' + __(d.description) + "</span>";
				}

				const $li = $("<li></li>");
				if (d.group_heading) {
					$li.addClass("awesomebar-group-start").append(
						$('<div class="awesomebar-group-heading"></div>').text(d.group_heading)
					);
				}
				return $li
					.data("item.autocomplete", d)
					.append(`<a style="font-weight:normal" href="${target}">${html}</a>`)
					.get(0);
			},
			sort: function (a, b) {
				return b.label - a.label;
			},
		});

		// Added to aid UI testing of global search
		input.awesomplete = awesomplete;

		this.awesomplete = awesomplete;
		const fetch_records = frappe.utils.debounce(
			(txt, seq) => this.fetch_records(txt, seq),
			250
		);

		$input.on(
			"input",
			frappe.utils.debounce(function (e, keep_highlight) {
				var txt = e.target.value.trim().replace(/\s\s+/g, " ");
				const kept = keep_highlight && me.get_moved_key();
				me._hook_search_seq = (me._hook_search_seq || 0) + 1;
				me.txt = txt;
				me.highlight_moved = Boolean(kept);

				let options;
				if (txt.startsWith(">")) {
					options = me.options = me.get_page_actions(txt.slice(1).trim());
				} else {
					const page_options = me.scope_from_tab
						? []
						: [
								me.get_matching_page_actions(txt),
								me.get_form_fields(txt),
								me.get_form_connections(txt),
						  ];
					options = me.options = me.apply_picks(
						me.get_options(txt).concat(...page_options),
						txt
					);
					if (txt.length > 1 && frappe.boot.has_awesomebar_search) {
						me.fetch_hook_results(txt, me._hook_search_seq);
					}
					if (me.scope && (txt || me.scope_from_tab)) {
						fetch_records(txt, me._hook_search_seq);
					}
				}

				// hide footer and remove spacing when there are no results
				$(this.awesomplete.ul).toggleClass("p-0 m-0", cint(me.options?.length) == 0);
				search_modal
					.find(".cool-awesomebar-modal-footer")
					.toggleClass("hide", cint(me.options?.length) == 0);

				me.mark_groups(options);
				awesomplete.options_with_desc = me.create_options_with_descriptions(options);
				Awesomplete.prototype._itemCursor = 0;
				awesomplete.list = options;
				me.restore_highlight(kept);
				me.update_hints();
			}, 50)
		);

		var open_recent = function () {
			if (!this.autocomplete_open) {
				$(this).trigger("input");
			}
		};

		$input.on("focus", open_recent);

		$input.on("awesomplete-open", function (e) {
			me.autocomplete_open = e.target;
		});

		$input.on("awesomplete-highlight", () => this.update_hints());

		$input.on("awesomplete-close", function (e) {
			me.autocomplete_open = false;
		});

		$input.on("awesomplete-select", function (e) {
			var o = e.originalEvent;
			const item = awesomplete.get_item(o.text.value);
			me.remember_pick(me.txt, item);
			me.open_option(item, o.originalEvent);
			$input.val("");
			$input.trigger("blur");
			me.modal.hide();
		});

		$input.on("awesomplete-selectcomplete", function (e) {
			$input.val("");
		});

		$input.on("keydown", (e) => {
			if (e.key === "ArrowDown" || e.key === "ArrowUp") this.highlight_moved = true;
			if (e.key == "Escape") {
				$input.trigger("blur");
			} else if (e.key === "Backspace" && !$input.val() && this.scope_from_tab) {
				e.preventDefault();
				this.set_scope(this.get_page_scope());
				$input.trigger("input");
			} else if (e.key === "Tab" && !e.shiftKey) {
				const doctype = this.get_tab_scope(awesomplete);
				if (doctype) {
					e.preventDefault();
					this.set_scope(doctype, true);
					$input.val("").trigger("input");
				}
			}
		});
	}

	get_tab_scope(awesomplete) {
		if (!awesomplete.selected) return null;
		const item = $(awesomplete.ul.children[awesomplete.index]).data("item.autocomplete");
		return (
			(item?.route &&
				["List", "Tree"].includes(item.route[0]) &&
				this.get_searchable_doctype(item.route[1])) ||
			null
		);
	}

	get_current_form() {
		const frm = window.cur_frm;
		return frappe.get_route()[0] === "Form" && frm?.page === frappe.get_current_page()
			? frm
			: null;
	}

	get_form_fields(txt) {
		const frm = this.get_current_form();
		if (!txt || !frm) return [];
		const options = [];
		for (const field of frm.fields) {
			const df = field.df;
			if (
				!df?.label ||
				frappe.model.layout_fields.includes(df.fieldtype) ||
				field.disp_status === "None" ||
				field.tab?.is_hidden() ||
				field.$wrapper?.closest(".hide-control").length
			) {
				continue;
			}
			const label = __(df.label, null, df.parent);
			const match = frappe.search.utils.fuzzy_search(txt, label, true);
			if (!match?.score || !matches_word_starts(txt, label)) continue;
			const escaped = frappe.utils.escape_html(label);
			options.push({
				label: escaped === label ? match.marked_string : escaped,
				value: `${__(frm.doctype)} ${__("Field")} ${df.fieldname}`,
				group: __("Fields"),
				index: 20000 + match.score,
				onclick: () => setTimeout(() => frm.scroll_to_field(df.fieldname)),
			});
		}
		return options;
	}

	get_form_connections(txt) {
		const frm = this.get_current_form();
		const dashboard = frm?.dashboard;
		if (!dashboard?.data_rendered || frm.is_new()) return [];
		const options = [];
		dashboard.transactions_area.find(".document-link").each((i, link) => {
			const $link = $(link);
			if ($link.find(".badge-link").attr("disabled")) return;
			const doctype = $link.attr("data-doctype");
			const label = __(doctype);
			const count = $link.find(".count:not(.hidden)").text();
			const match = txt ? frappe.search.utils.fuzzy_search(txt, label, true) : null;
			if (txt ? !match?.score || !matches_word_starts(txt, label) : !cint(count)) return;
			const group = $link.closest(".col-md-4").find(".form-link-title").text().trim();
			const meta = [group, count].filter(Boolean).join(" · ");
			options.push({
				label:
					(meta
						? `<span class="awesomebar-record-meta">${frappe.utils.escape_html(
								meta
						  )}</span>`
						: "") + (match ? match.marked_string : frappe.utils.escape_html(label)),
				value: `${__(frm.doctype)} ${__("Connection")} ${doctype} ${i}`,
				group: __("Connections"),
				index: 15000 + (match ? match.score : 0) - i / 1000,
				onclick: (_, event) =>
					dashboard.open_in_new_tab_if_asked(event, () =>
						dashboard.open_document_list($link)
					),
			});
		});
		return options;
	}

	load_form_connection_counts() {
		const dashboard = this.get_current_form()?.dashboard;
		if (!dashboard?.data_rendered || dashboard._fetched_counts) return;
		const $input = this.search_modal.find("#navbar-search");
		dashboard.set_open_count()?.then(() => {
			if (this.is_open() && !$input.val().startsWith(">")) $input.trigger("input", [true]);
		});
	}

	fetch_records(txt, seq) {
		if (seq !== this._hook_search_seq) return;
		const doctype = this.scope;
		this.add_late_results(
			frappe
				.xcall("frappe.desk.search.search_link", {
					doctype,
					txt: txt.replace(/ /g, "%"),
					filters: { include_disabled: 1 },
					page_length: 5,
				})
				.then((rows) =>
					(rows || []).map((row, i) => this.make_record_option(doctype, row, i))
				),
			seq,
			true
		);
	}

	make_record_option(doctype, row, i) {
		const name = String(row.value);
		const text = (value) => (value == null ? "" : frappe.utils.html2text(String(value)));
		const title = text(row.label) || name;
		const description = text(row.description);
		const meta = [title !== name ? name : null, description !== title ? description : null]
			.filter(Boolean)
			.join(" · ");
		return {
			label:
				(meta
					? `<span class="awesomebar-record-meta">${frappe.utils.escape_html(
							meta
					  )}</span>`
					: "") + frappe.utils.escape_html(title),
			value: `${__(doctype)} ${name}`,
			route: ["Form", doctype, name],
			group: __(doctype),
			index: 10000 - i,
		};
	}

	mark_groups(options) {
		options.forEach((option) => delete option.group_heading);
		if (!options.some((option) => option.group)) return;
		let previous = null;
		let other_groups = 0;
		[...options]
			.sort((a, b) => b.index - a.index)
			.forEach((option) => {
				if (option.group && option.group !== previous?.group) {
					option.group_heading = option.group;
				} else if (!option.group && (!previous || previous.group)) {
					option.group_heading = other_groups++ ? __("More") : __("Go to");
				}
				previous = option;
			});
	}

	get_matching_page_actions(txt) {
		const actions = txt
			? this.get_page_actions(txt).filter((option) =>
					matches_word_starts(txt, option.value.slice(2))
			  )
			: this.get_page_actions("")
					.filter((option) => option.suggest)
					.slice(0, 3);
		return actions.map((option) => ({ ...option, index: 25000 + option.index }));
	}

	get_page_actions(txt) {
		const page = frappe.get_current_page();
		if (!page?.page_actions?.is(":visible")) return [];

		const actions = [];
		let from_menu = false;
		const add = (label, onclick, shortcut, suggest = !from_menu) => {
			if (label) actions.push({ label, onclick, shortcut, suggest });
		};
		const add_options = (options, prefix) => {
			for (const option of options) {
				if (option.options) {
					add_options(option.options, prefix);
				} else if (option.submenu) {
					add_options(option.submenu, option.label);
				} else if (!option.disabled) {
					const label = prefix ? `${prefix} > ${option.label}` : option.label;
					add(label, option.onclick, option.shortcut);
				}
			}
		};
		const button_label = ($btn) => $btn.get(0).innerText.trim();

		if (page.btn_primary.is(":visible")) {
			add(
				button_label(page.btn_primary),
				() => page.btn_primary.trigger("click"),
				window.cur_frm?.page === page ? "ctrl+s" : null
			);
		}
		if (page.btn_secondary.is(":visible")) {
			add(
				button_label(page.btn_secondary),
				() => page.btn_secondary.trigger("click"),
				null,
				false
			);
		}
		page.inner_toolbar.children("button:visible").each((_, btn) => {
			add(button_label($(btn)), () => $(btn).trigger("click"));
		});
		page.inner_toolbar.children(".inner-group-button:visible").each((_, group) => {
			add_options(
				page.build_inner_group_options($(group).children(".dropdown-menu")),
				decodeURIComponent($(group).attr("data-label"))
			);
		});
		from_menu = true;
		for (const [$group, $store] of [
			[page.actions_btn_group, page.actions],
			[page.menu_btn_group, page.menu],
		]) {
			if (!$group.hasClass("hide")) add_options(page.build_dropdown_options($store));
		}
		page.icon_group.children("button:visible:not([aria-haspopup])").each((_, btn) => {
			add($(btn).attr("aria-label"), () => $(btn).trigger("click"));
		});

		const seen = new Set();
		const options = [];
		actions.forEach((action, i) => {
			const label = frappe.utils.escape_html(action.label);
			const match = txt ? frappe.search.utils.fuzzy_search(txt, action.label, true) : null;
			if ((match && !match.score) || seen.has(action.label)) return;
			seen.add(action.label);
			const shortcut = action.shortcut
				? `<kbd class="awesomebar-shortcut">${frappe.ui.keys.get_shortcut_label(
						action.shortcut
				  )}</kbd>`
				: "";
			options.push({
				label: shortcut + (match && label === action.label ? match.marked_string : label),
				value: `> ${action.label}`,
				group: __("Commands"),
				suggest: action.suggest,
				is_command: true,
				index: match ? match.score : actions.length - i,
				onclick: () => setTimeout(() => action.onclick()),
			});
		});
		return options;
	}

	get_moved_key() {
		const { index, ul } = this.awesomplete;
		return (
			this.highlight_moved &&
			index > -1 &&
			get_pick_key($(ul.children[index]).data("item.autocomplete"))
		);
	}

	restore_highlight(key) {
		const index = key
			? [...this.awesomplete.ul.children].findIndex(
					(li) => get_pick_key($(li).data("item.autocomplete")) === key
			  )
			: -1;
		if (index > -1) this.awesomplete.goto(index);
		else this.highlight_default();
	}

	highlight_default() {
		if (this.txt) return;
		const items = [...this.awesomplete.ul.children];
		this.awesomplete.goto(
			items.findIndex((li) => !$(li).data("item.autocomplete")?.is_command)
		);
	}

	get_picks_key() {
		return `awesomebar_picks:${frappe.session.user}`;
	}

	get_picks() {
		try {
			return JSON.parse(localStorage.getItem(this.get_picks_key())) || {};
		} catch (e) {
			return {};
		}
	}

	remember_pick(txt, item) {
		const key = get_pick_key(item);
		if (!txt || txt.startsWith(">") || !key) return;
		let picks = this.get_picks();
		picks[txt.toLowerCase()] = { key, at: Date.now() };
		picks = Object.fromEntries(
			Object.entries(picks)
				.sort((a, b) => b[1].at - a[1].at)
				.slice(0, 200)
		);
		try {
			localStorage.setItem(this.get_picks_key(), JSON.stringify(picks));
		} catch (e) {
			return;
		}
	}

	apply_picks(options, txt) {
		if (!txt) return options;
		const query = txt.toLowerCase();
		const picks = this.get_picks();
		const exact = picks[query]?.key;
		const related =
			query.length > 1 &&
			!frappe.boot.user.can_read.some((doctype) => doctype.toLowerCase() === query) &&
			Object.entries(picks)
				.filter(([q]) => q !== query && q.startsWith(query))
				.sort((a, b) => b[1].at - a[1].at)[0]?.[1].key;
		options.forEach((option) => {
			const key = get_pick_key(option);
			if (key && key === exact) option.index = (option.index || 0) + 100000;
			else if (
				!this.scope &&
				typeof option.match === "string" &&
				option.match.toLowerCase() === query &&
				frappe.boot.user.can_read.includes(option.match)
			) {
				option.index = (option.index || 0) + 70000;
			} else if (key && key === related) option.index = (option.index || 0) + 50000;
		});
		return options;
	}

	// What the modal lists for `txt`, which has its spaces already squeezed, before any
	// results from the `awesomebar_search` hook. The search page lists the same.
	get_options(txt) {
		const last_space = txt.lastIndexOf(" ");
		this.global_results = [];
		this.options = [];

		if (txt.length > 1) {
			if (last_space !== -1) {
				this.set_specifics(txt.slice(0, last_space), txt.slice(last_space + 1));
			}
			this.add_defaults(txt);
			this.options = this.options.concat(this.build_options(txt));
			this.options = this.options.concat(this.global_results);
		} else {
			this.options = this.options.concat(
				this.deduplicate(frappe.search.utils.get_recent_pages(txt))
			);
			this.options = this.options.concat(frappe.search.utils.get_frequent_links());
		}

		return this.deduplicate(this.options);
	}

	// Go where an option leads. `event` is the click or keypress that picked it.
	open_option(item, event) {
		if (item.route_options) {
			frappe.route_options = item.route_options;
		}

		if (item.onclick) {
			item.onclick(item.match, event);
		} else if (is_external_url(item.route)) {
			window.open(first_route(item.route), "_blank");
		} else if (is_in_app_path(item.route)) {
			navigate_in_app_path(first_route(item.route), event);
		} else {
			if (event.ctrlKey || event.metaKey) {
				frappe.open_in_new_tab = true;
			}
			frappe.route_flags.jump = true;
			frappe.set_route(item.route);
		}
	}

	create_options_with_descriptions(options) {
		let options_with_desc = {};
		options.forEach((opt) => {
			if (opt.description) {
				if (!options_with_desc[opt.value]) {
					options_with_desc[opt.value] = [];
				}
				options_with_desc[opt.value].push(opt);
			}
		});
		return options_with_desc;
	}

	set_specifics(txt, end_txt) {
		var me = this;
		var results = this.build_options(txt);
		results.forEach(function (r) {
			if (r.type && r.type.toLowerCase().indexOf(end_txt.toLowerCase()) === 0) {
				me.options.push(r);
			}
		});
	}

	add_defaults(txt) {
		this.make_global_search(txt);
		this.make_search_in_current(txt);
		this.make_calculator(txt);
		this.make_random(txt);
	}

	build_options(txt) {
		var options = frappe.search.utils
			.get_creatables(txt)
			.concat(
				frappe.search.utils.get_search_in_list(txt),
				frappe.search.utils.get_doctypes(txt),
				frappe.search.utils.get_doctype_layouts(txt),
				frappe.search.utils.get_reports(txt),
				frappe.search.utils.get_pages(txt),
				frappe.search.utils.get_workspaces(txt),
				frappe.search.utils.get_dashboards(txt),
				frappe.search.utils.get_recent_pages(txt || ""),
				frappe.search.utils.get_executables(txt)
			);
		if (txt.charAt(0) === "#") {
			options = frappe.tags.utils.get_tags(txt);
		}
		var out = this.deduplicate(options);
		return out.sort(function (a, b) {
			return b.index - a.index;
		});
	}

	deduplicate(options) {
		var out = [],
			routes = [];
		options.forEach(function (option) {
			if (option.route) {
				if (
					option.route[0] === "List" &&
					option.route[2] !== "Report" &&
					option.route[2] !== "Inbox"
				) {
					option.route.splice(2);
				}

				var str_route =
					typeof option.route === "string" ? option.route : option.route.join("/");
				if (option.description || routes.indexOf(str_route) === -1) {
					out.push(option);
					routes.push(str_route);
				} else {
					var old = routes.indexOf(str_route);
					if (out[old].index < option.index && !option.recent) {
						out[old] = option;
					}
				}
			} else {
				out.push(option);
				routes.push("");
			}
		});
		return out;
	}

	set_global_results(global_results, txt) {
		this.global_results = this.global_results.concat(global_results);
	}

	// Results apps add through the `awesomebar_search` hook. Fetched, so they arrive late.
	get_hook_results(txt) {
		return frappe
			.call({ method: "frappe.desk.search.awesomebar_search", args: { txt } })
			.then((r) => r.message || []);
	}

	merge_hook_results(options, results) {
		return this.deduplicate(options.concat(results)).sort((a, b) => b.index - a.index);
	}

	fetch_hook_results(txt, seq) {
		this.add_late_results(this.get_hook_results(txt), seq);
	}

	add_late_results(promise, seq, replace_same_route = false) {
		promise.then((results) => {
			if (seq !== this._hook_search_seq || !results.length) return;
			this.apply_picks(results, this.txt);
			if (replace_same_route) {
				const keys = new Set(results.map(get_pick_key));
				this.options = this.options.filter((option) => !keys.has(get_pick_key(option)));
			}
			this.options = this.merge_hook_results(this.options, results);
			this.mark_groups(this.options);
			$(this.awesomplete.ul).toggleClass("p-0 m-0", cint(this.options?.length) == 0);
			this.search_modal
				.find(".cool-awesomebar-modal-footer")
				.toggleClass("hide", cint(this.options?.length) == 0);
			this.awesomplete.options_with_desc = this.create_options_with_descriptions(
				this.options
			);
			const kept = this.get_moved_key();
			this.awesomplete.list = this.options;
			this.restore_highlight(kept);
			this.update_hints();
		});
	}

	make_global_search(txt) {
		// let search_text = $(this.awesomplete.ul).find('.search-text');

		// if (txt.charAt(0) === "#" || !txt) {
		// 	search_text && search_text.remove();
		// 	return;
		// }

		// if (!search_text.length) {
		// 	search_text = $(this.awesomplete.ul).prepend(`
		// 		<div class="search-text">
		// 			<span class="search-text"></span>
		// 		<div>`
		// 	).find(".search-text");
		// }

		// search_text.html(`
		// 	<span class="flex justify-between">
		// 		<span class="ellipsis">Search for ${frappe.utils.xss_sanitise(txt).bold()}</span>
		// 		<kbd>↵</kbd>
		// 	</span>
		// `);

		// search_text.click(() => {
		// 	frappe.searchdialog.search.init_search(txt, "global_search");
		// });

		// REDESIGN TODO: Remove this as a selectable option
		if (txt.charAt(0) === "#") {
			return;
		}

		this.options.push({
			label: `
				<span class="flex justify-between text-medium">
					<span class="ellipsis">${__("Search for {0}", [frappe.utils.xss_sanitise(txt).bold()])}</span>
				</span>
			`,
			value: __("Search for {0}", [frappe.utils.xss_sanitise(txt)]),
			match: txt,
			index: 100,
			default: "Search",
			onclick: function () {
				frappe.searchdialog.search.init_search(txt, "global_search");
			},
		});
	}

	make_search_in_current(txt) {
		var route = frappe.get_route();
		if (route[0] === "List" && txt.indexOf(" in") === -1) {
			// search in title field
			const doctype = frappe.container.page?.list_view?.doctype;
			if (!doctype || (this.scope && this.scope !== doctype)) return;
			var meta = frappe.get_meta(doctype);
			var search_field = meta.title_field || "name";
			var options = {};
			options[search_field] = ["like", "%" + txt + "%"];
			this.options.push({
				label: __("Find {0} in {1}", [
					frappe.utils.xss_sanitise(txt).bold(),
					__(route[1]).bold(),
				]),
				value: __("Find {0} in {1}", [frappe.utils.xss_sanitise(txt), __(route[1])]),
				route_options: options,
				onclick: function () {
					cur_list.show();
				},
				index: 90,
				default: "Current",
				match: txt,
			});
		}
	}

	make_calculator(txt) {
		const decimalStr = get_number_format_info().decimal_str;
		const first = txt.substr(0, 1);

		if (first == parseInt(first) || first === "(" || first === "=") {
			if (first === "=") {
				txt = txt.substr(1);
			}
			try {
				// Split the input to find the numbers and their decimal places
				const numbers = txt.match(/[+-]?([0-9]*[.,])?[0-9]+/g);

				let maxDecimalPlaces = 0;
				if (numbers) {
					maxDecimalPlaces = Math.max(
						...numbers.map((num) => num.split(decimalStr)[1]?.length || 0)
					);
				}

				// Find the result to the appropriate number of decimal places
				const val = frappe.utils.eval_expression(txt);
				const result = format_number(val, null, maxDecimalPlaces);
				const formatted_value = __("{0} = {1}", [
					frappe.utils.xss_sanitise(txt),
					result.bold(),
				]);
				this.options.push({
					label: formatted_value,
					value: __("{0} = {1}", [frappe.utils.xss_sanitise(txt), result]),
					match: result,
					index: 80,
					default: "Calculator",
					onclick: function () {
						frappe.msgprint(formatted_value, __("Result"));
					},
				});
			} catch (e) {
				// pass
			}
		}
	}

	make_random(txt) {
		if (txt.toLowerCase().includes("random")) {
			this.options.push({
				label: __("Generate Random Password"),
				value: frappe.utils.get_random(16),
				onclick: function () {
					frappe.msgprint(frappe.utils.get_random(16), __("Result"));
				},
			});
		}
	}

	setup_correct_button(wrapper) {
		$(wrapper).find("#full-search-button").toggleClass("hidden", frappe.is_mobile());
	}
	setup_page_change_event() {
		const me = this;
		$(document).on("page-change", function (event, data) {
			me.setup_correct_button(data);
		});

		$(document).on("form-refresh", function (event, data) {
			me.setup_correct_button(data.wrapper);
		});
	}
};

function matches_word_starts(txt, label) {
	const words = String(label)
		.toLowerCase()
		.split(/[^\p{L}\p{N}]+/u)
		.filter(Boolean);
	return txt
		.toLowerCase()
		.split(" ")
		.filter(Boolean)
		.every((part) => words.some((word) => word.startsWith(part)));
}

function get_pick_key(option) {
	if (!option) return null;
	if (option.route) return Array.isArray(option.route) ? option.route.join("/") : option.route;
	return option.value || null;
}

function first_route(route) {
	return Array.isArray(route) ? route[0] : route;
}

function is_external_url(route) {
	const first = first_route(route);
	return (
		typeof first === "string" && (first.startsWith("https://") || first.startsWith("http://"))
	);
}

function is_in_app_path(route) {
	const first = first_route(route);
	return typeof first === "string" && first.startsWith("/") && !first.startsWith("//");
}

function is_desk_path(path) {
	const pathname = path.split(/[?#]/)[0];
	return (
		pathname === "/desk" ||
		pathname.startsWith("/desk/") ||
		pathname === "/app" ||
		pathname.startsWith("/app/")
	);
}

function navigate_in_app_path(path, event) {
	if (is_desk_path(path)) {
		if (event.ctrlKey || event.metaKey) {
			frappe.open_in_new_tab = true;
		}
		frappe.route_flags.jump = true;
		frappe.set_route(path);
	} else if (event.ctrlKey || event.metaKey) {
		window.open(path, "_blank");
	} else {
		window.location.href = path;
	}
}
