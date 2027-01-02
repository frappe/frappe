// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

const PEOPLE_SHOWN = 6;
// stands in for a user in the Shared With list
const EVERYONE = Symbol("everyone");

const ROW_ICONS = {
	"Copy to Clipboard": "clipboard",
	Print: "printer",
	Email: "mail",
	Follow: "bell",
	Unfollow: "bell-off",
	Delete: "trash",
	Discard: "x",
	Rename: "pencil",
	"Remind Me": "alarm-clock",
	Duplicate: "copy",
	Reload: "refresh-cw",
	"Show Links": "link",
	"Request via Web Form": "globe",
	Templates: "layout-template",
};

const GROUP_ICONS = {
	Create: "file-plus-corner",
	View: "eye",
	Status: "circle-dot",
};

const find_by_label = (map, label) => Object.entries(map).find(([key]) => __(key) === label)?.[1];

const format_time = (value) =>
	cint(frappe.boot.user.show_absolute_datetime_in_timeline) ||
	frappe.defaults.is_enabled("show_absolute_datetime_in_timeline")
		? frappe.datetime.str_to_user(value)
		: frappe.datetime.prettyDate(value);

/**
 * The form's "..." menu on a phone: one bottom sheet with tabs. Actions holds
 * the doctype's own buttons and the standard actions; Assigned, Files, Tags
 * and Shared hold the sidebar's sections; Info holds who changed the record.
 * Groups, searches and the uploader open as sheets on top of it. Built from
 * the page's menu store on every open, so buttons added or removed by client
 * scripts show as they do in the menu.
 */
frappe.ui.form.MobileMenu = class MobileMenu {
	constructor(frm) {
		this.frm = frm;
	}

	get_sheet_options(rows) {
		const frm = this.frm;
		const flat = (rows || [])
			.flatMap((row) => (row && row.options ? row.options : [row]))
			.filter(Boolean)
			.map((row) => ({ ...row, icon: row.icon || find_by_label(ROW_ICONS, row.label) }));
		const custom_buttons = flat
			.filter((row) => row.user_action)
			.map((row) => ({ ...row, icon: row.mobile_icon || row.icon }));
		const hidden = this.get_hidden_labels();
		const standard = flat.filter((row) => !row.user_action && !hidden.includes(row.label));
		const find_row = (label) => standard.find((row) => row.label === label);
		const danger = [find_row(__("Discard")), find_row(__("Delete"))]
			.filter(Boolean)
			.map((row) => ({ ...row, theme: "red" }));
		const new_doc = find_row(__("New {0}", [__(frm.doctype)]));
		const copy = find_row(__("Copy to Clipboard"));
		const ordered = [
			new_doc && { ...new_doc, icon: "plus" },
			...["Print", "Email", "Remind Me", "Rename", "Duplicate"].map((label) =>
				find_row(__(label))
			),
			find_row(__("Follow")) || find_row(__("Unfollow")),
			this.make_like_row(),
		].filter(Boolean);
		const placed = [copy, ...danger, ...ordered].map((row) => row?.label);
		const actions = [...ordered, ...standard.filter((row) => !placed.includes(row.label))];

		return {
			...(frm.is_new()
				? { title: this.get_title(), subtitle: __(frm.doctype) }
				: {
						header: () =>
							[this.make_heading(), copy && this.make_copy_button(copy)].filter(
								Boolean
							),
				  }),
			show_close: true,
			content: (sheet) => {
				this.sheet = sheet;
				return this.render({ custom_buttons, actions, danger });
			},
			on_close: () => (this.sheet = null),
		};
	}

	make_copy_button(row) {
		return frappe.ui.button({
			icon: row.icon,
			variant: "ghost",
			title: __("Copy Name"),
			css_class: "form-menu-sheet__copy",
			onclick: () => {
				frappe.utils.copy_to_clipboard(this.frm.docname);
				this.sheet.close("option");
			},
		});
	}

	get_hidden_labels() {
		const labels = [
			__("Jump to field"),
			__("Undo"),
			__("Redo"),
			__("Reload"),
			__("Show Links"),
			__("Attach PDF"),
			__("Repeat"),
			__("Unlink Auto Repeat"),
			__("View Audit Trail"),
			__("Settings"),
			__("Customize"),
			__("Edit DocType"),
			__("Documentation"),
		];
		if (!this.frm.is_new()) return [...labels, __("Templates")];
		return [
			...labels,
			__("New {0}", [__(this.frm.doctype)]),
			__("Print"),
			__("Email"),
			__("Follow"),
			__("Unfollow"),
			__("Discard"),
			__("Rename"),
			__("Remind Me"),
			__("Duplicate"),
			__("Copy to Clipboard"),
		];
	}

	get_title() {
		const frm = this.frm;
		if (frm.is_new()) return __("New {0}", [__(frm.doctype)]);
		const value = frm.meta.title_field && frm.doc[frm.meta.title_field];
		return strip_html(String(value || frm.docname));
	}

	render({ custom_buttons, actions, danger }) {
		const root = document.createElement("div");
		root.className = "form-menu-sheet flex flex-col";
		// iOS Safari applies :active only inside an element that listens for touches
		root.addEventListener("touchstart", () => {}, { passive: true });

		const action_rows = this.make_action_rows({ custom_buttons, actions, danger });
		if (this.frm.is_new() || !this.frm.sidebar) {
			root.append(action_rows);
			return root;
		}

		const tabs = [
			{ id: "actions", label: __("Actions") },
			{ id: "assigned", label: __("Assigned") },
			{ id: "files", label: __("Files") },
			!this.frm.meta.issingle && this.frm.tags && { id: "tags", label: __("Tags") },
			{ id: "shared", label: __("Shared") },
			{ id: "info", label: __("Info") },
		].filter(Boolean);
		root.append(...this.render_tabs(tabs));
		this.panels.actions.append(action_rows);
		this.refresh_details();
		return root;
	}

	render_tabs(tabs) {
		const tablist = document.createElement("div");
		tablist.className = "form-menu-sheet__tabs flex";
		tablist.setAttribute("role", "tablist");
		tablist.setAttribute("aria-label", __("Document menu"));
		const holder = document.createElement("div");
		holder.className = "form-menu-sheet__tab-panels";
		this.panels = {};
		const buttons = [];

		const select_tab = (id, focus) => {
			this.tab = id;
			for (const button of buttons) {
				const on = button.dataset.tab === id;
				button.setAttribute("aria-selected", String(on));
				button.tabIndex = on ? 0 : -1;
				if (on && focus) button.focus();
			}
			for (const [key, panel] of Object.entries(this.panels)) panel.hidden = key !== id;
			holder.scrollTop = 0;
			if (id === "tags") this.load_tag_counts();
		};

		for (const tab of tabs) {
			const id = `form-menu-sheet-${tab.id}-${frappe.utils.get_random(6)}`;
			const button = document.createElement("button");
			button.type = "button";
			button.className = "form-menu-sheet__tab";
			button.id = `${id}-tab`;
			button.dataset.tab = tab.id;
			button.textContent = tab.label;
			button.setAttribute("role", "tab");
			button.setAttribute("aria-controls", id);
			button.addEventListener("click", () => select_tab(tab.id));
			buttons.push(button);

			const panel = document.createElement("div");
			panel.className = "form-menu-sheet__tab-panel flex flex-col";
			panel.id = id;
			panel.setAttribute("role", "tabpanel");
			panel.setAttribute("aria-labelledby", button.id);
			this.panels[tab.id] = panel;
		}

		tablist.addEventListener("keydown", (e) => {
			const index = buttons.findIndex((button) => button.dataset.tab === this.tab);
			const step = { ArrowRight: 1, ArrowLeft: -1 }[e.key];
			const rtl = frappe.utils.is_rtl() ? -1 : 1;
			let next;
			if (step) next = (index + step * rtl + buttons.length) % buttons.length;
			else if (e.key === "Home") next = 0;
			else if (e.key === "End") next = buttons.length - 1;
			else return;
			e.preventDefault();
			select_tab(buttons[next].dataset.tab, true);
		});

		tablist.append(...buttons);
		holder.append(...Object.values(this.panels));
		select_tab(tabs[0].id);
		return [tablist, holder];
	}

	make_action_rows({ custom_buttons, actions, danger }) {
		const wrap = document.createElement("div");
		wrap.className = "form-menu-sheet__actions flex flex-col";

		if (custom_buttons.length) {
			const in_tab = (row) => Array.isArray(row.submenu) && row.label === __("Actions");
			const loose = custom_buttons
				.flatMap((row) => (in_tab(row) ? row.submenu : row))
				.filter((row) => !Array.isArray(row.submenu))
				.map((row) => ({ ...row, icon: row.icon || "square-mouse-pointer" }));
			const groups = custom_buttons.filter(
				(row) => Array.isArray(row.submenu) && !in_tab(row)
			);
			if (loose.length) wrap.append(this.sheet.build_options(loose));
			wrap.append(...groups.map((row) => this.make_group_row(row)));
		}
		if (actions.length) wrap.append(this.sheet.build_options(actions));
		if (danger.length) wrap.append(this.sheet.build_options(danger));
		return wrap;
	}

	make_group_row(row) {
		const button = document.createElement("button");
		button.type = "button";
		button.className = "form-menu-sheet__group-row flex items-center";
		button.setAttribute("aria-haspopup", "dialog");
		const icon = row.icon || find_by_label(GROUP_ICONS, row.label) || "square-mouse-pointer";
		button.innerHTML = `
			${frappe.utils.icon(icon, "sm", "", "", "form-menu-sheet__icon")}
			<span class="form-menu-sheet__label"></span>
			<span class="form-menu-sheet__count"></span>
			${frappe.utils.icon("chevron-right", "sm", "", "", "form-menu-sheet__chevron")}`;
		button.querySelector(".form-menu-sheet__label").textContent = row.label;
		button.querySelector(".form-menu-sheet__count").textContent = String(row.submenu.length);
		button.addEventListener("click", () => this.open_group(row));
		return button;
	}

	// a row of the group closes the menu with it: the action runs on the form
	open_group(row) {
		const menu = this.sheet;
		new frappe.ui.BottomSheet({
			title: row.label,
			options: row.submenu.map((item) => ({
				...item,
				onclick:
					item.onclick &&
					((e, sheet) => {
						item.onclick(e, sheet);
						menu.close("option");
					}),
			})),
		}).open();
	}

	refresh_details() {
		if (!this.panels || !this.sheet) return;
		const frm = this.frm;
		const docinfo = frm.get_docinfo() || {};
		const fill_panel = (id, parts) => this.panels[id]?.replaceChildren(...parts);

		const assigned = (docinfo.assignments || []).map((a) => a.owner);
		const assign = () => this.pick_people("assign");
		fill_panel(
			"assigned",
			assigned.length
				? [
						this.make_tab_head(this.summarize_people(assigned), assign, __("Assign")),
						this.make_people_list(
							assigned,
							(user) => this.unassign_user(user),
							(user) => user === frappe.session.user || frm.has_perm("write")
						),
				  ]
				: [
						this.make_empty_state({
							icon: "user-plus",
							title: __("Nobody is assigned"),
							action: __("Assign"),
							onclick: assign,
						}),
				  ]
		);

		const files = frm.attachments ? frm.attachments.get_attachments() : [];
		const can_attach = frm.has_perm("write") && !frm.attachments?.max_reached();
		const attach = can_attach && (() => this.open_uploader());
		fill_panel(
			"files",
			files.length
				? [
						this.make_tab_head(this.summarize_files(files), attach, __("Attach File")),
						this.make_file_list(files),
				  ]
				: [
						this.make_empty_state({
							icon: "paperclip",
							title: __("No files attached"),
							action: __("Attach File"),
							onclick: attach,
						}),
				  ]
		);

		const tags = (frm.doc._user_tags || "").split(",").filter(Boolean);
		const add_tag = () => this.pick_tags();
		const board = this.make_tag_board(tags);
		fill_panel("tags", [
			tags.length
				? this.make_tab_head(__("On this record"), add_tag, __("Add Tag"))
				: this.make_empty_state({
						icon: "tag",
						title: __("No tags yet"),
						action: __("Add Tag"),
						onclick: add_tag,
				  }),
			...(board.childElementCount ? [board] : []),
		]);

		const can_share = frappe.model.can_share(null, frm);
		const shares = (docinfo.shared || []).filter(Boolean);
		const has_everyone = shares.some((s) => s.everyone);
		const shared = shares.filter((s) => s.user && !s.everyone).map((s) => s.user);
		if (has_everyone) shared.unshift(EVERYONE);
		const share = can_share && (() => this.pick_people("share"));
		fill_panel(
			"shared",
			shared.length
				? [
						this.make_tab_head(
							has_everyone ? __("Everyone") : this.summarize_people(shared),
							share,
							__("Share")
						),
						this.make_people_list(
							shared,
							can_share && ((user) => this.remove_share(user))
						),
				  ]
				: [
						this.make_empty_state({
							icon: "share-2",
							title: __("Not shared with anyone"),
							description: __("Only people with the role can see this."),
							action: __("Share"),
							onclick: share,
						}),
				  ]
		);

		fill_panel("info", [this.make_history(docinfo)]);
	}

	make_tab_head(summary, add, add_label) {
		const head = document.createElement("div");
		head.className = "form-menu-sheet__head flex items-center";
		const text = document.createElement("span");
		text.className = "form-menu-sheet__summary";
		text.textContent = summary || "";
		head.append(text);
		if (add) {
			head.append(
				frappe.ui.button({
					icon: "plus",
					variant: "ghost",
					title: add_label,
					onclick: add,
				})[0]
			);
		}
		return head;
	}

	summarize_people(users) {
		if (!users.length) return "";
		return users.length === 1 ? __("1 person") : __("{0} people", [users.length]);
	}

	summarize_files(files) {
		if (!files.length) return "";
		return files.length === 1 ? __("1 file") : __("{0} files", [files.length]);
	}

	make_people_list(users, remove, can_remove = () => true) {
		const wrap = document.createElement("div");
		wrap.className = "form-menu-sheet__pills flex flex-wrap";
		const draw_people = (all) => {
			wrap.replaceChildren();
			for (const user of all ? users : users.slice(0, PEOPLE_SHOWN)) {
				const everyone = user === EVERYONE;
				const name = everyone ? __("Everyone") : frappe.user.full_name(user);
				const pill = document.createElement("span");
				pill.className = "form-menu-sheet__pill flex items-center";
				pill.title = name;
				pill.append(
					frappe.ui.avatar({
						label: name,
						image: everyone ? undefined : frappe.user.image(user),
						theme: everyone ? "blue" : undefined,
						size: "sm",
					})[0],
					document.createTextNode(everyone ? name : name.split(" ")[0])
				);
				if (remove && can_remove(user))
					pill.append(this.make_remove_button(name, () => remove(user)));
				wrap.append(pill);
			}
			const hidden = users.length - PEOPLE_SHOWN;
			if (hidden > 0) {
				const more = document.createElement("button");
				more.type = "button";
				more.className = "form-menu-sheet__pill form-menu-sheet__pill-more";
				more.setAttribute("aria-expanded", String(all));
				more.textContent = all ? __("Show less") : __("{0} more", [hidden]);
				more.addEventListener("click", () => draw_people(!all));
				wrap.append(more);
			}
		};
		draw_people(false);
		return wrap;
	}

	make_remove_button(name, onclick) {
		const x = document.createElement("button");
		x.type = "button";
		x.className = "form-menu-sheet__pill-remove";
		x.setAttribute("aria-label", __("Remove {0}", [name]));
		x.innerHTML = frappe.utils.icon("x", "xs");
		x.addEventListener("click", onclick);
		return x;
	}

	make_empty_state({ icon, title, description, action, onclick }) {
		return frappe.ui.empty_state({
			icon,
			title,
			description,
			actions: onclick ? [{ label: action, icon: "plus", onclick }] : [],
			css_class: "form-menu-sheet__empty",
		})[0];
	}

	make_file_list(files) {
		const wrap = document.createElement("div");
		wrap.className = "flex flex-col";
		const can_delete = files.length && this.frm.attachments.can_delete_attachment();
		for (const file of files) {
			const name = file.file_name || file.file_url;
			const item = document.createElement("div");
			item.className = "flex items-center";
			const row = document.createElement("a");
			row.className = "form-menu-sheet__file flex flex-1 items-center";
			const file_url = this.frm.attachments.get_file_url(file);
			row.href = file_url;
			row.target = "_blank";
			row.rel = "noopener noreferrer";
			row.innerHTML = `${this.frm.attachments.get_file_icon_html(
				file,
				file_url
			)}<span class="form-menu-sheet__file-name"></span>`;
			row.querySelector(".form-menu-sheet__file-name").textContent = name;
			row.addEventListener("click", (event) => {
				if (!this.frm.attachments.opens_in_preview(event, file_url)) return;
				event.preventDefault();
				this.sheet?.close("option");
				this.frm.attachments.show_attachment_preview(file, file_url);
			});
			if (cint(file.is_private)) {
				row.insertAdjacentHTML("beforeend", this.frm.attachments.get_lock_icon_html());
			}
			item.append(row);
			if (can_delete) {
				const x = frappe.ui.button({
					icon: "x",
					title: __("Remove {0}", [name]),
					variant: "ghost",
				})[0];
				x.addEventListener("click", () => {
					this.sheet?.close("option");
					this.frm.attachments.confirm_remove([file.name]);
				});
				item.append(x);
			}
			wrap.append(item);
		}
		return wrap;
	}

	make_tag_board(tags) {
		const wrap = document.createElement("div");
		wrap.className = "form-menu-sheet__tag-board flex flex-col";
		const counts = this.tag_counts || new Map();
		const count_records = (tag) => {
			const span = document.createElement("span");
			span.className = "form-menu-sheet__tag-count";
			span.textContent = counts.has(tag) ? String(counts.get(tag)) : "";
			return span;
		};

		const on = document.createElement("div");
		on.className = "form-menu-sheet__tags flex flex-wrap";
		for (const tag of tags) {
			const chip = document.createElement("span");
			chip.className = "form-menu-sheet__tag flex items-center";
			chip.innerHTML = frappe.utils.icon("hash", "xs");
			chip.append(document.createTextNode(tag), count_records(tag));
			chip.append(this.make_remove_button(tag, () => this.set_tags(tag, "remove_tag")));
			on.append(chip);
		}
		if (tags.length) wrap.append(on);

		const suggested = [...counts.keys()]
			.filter((tag) => !tags.includes(tag))
			.sort((a, b) => counts.get(b) - counts.get(a));
		if (!suggested.length) return wrap;

		const label = document.createElement("p");
		label.className = "form-menu-sheet__tags-label";
		label.textContent = __("Used on other records");
		const others = document.createElement("div");
		others.className = "form-menu-sheet__tags flex flex-wrap";
		for (const tag of suggested) {
			const chip = document.createElement("button");
			chip.type = "button";
			chip.className =
				"form-menu-sheet__tag form-menu-sheet__tag-suggested flex items-center";
			chip.setAttribute("aria-label", __("Add {0}", [tag]));
			chip.innerHTML = frappe.utils.icon("plus", "xs");
			chip.append(document.createTextNode(tag), count_records(tag));
			chip.addEventListener("click", () => this.set_tags(tag, "add_tag"));
			others.append(chip);
		}
		wrap.append(label, others);
		return wrap;
	}

	load_tag_counts() {
		if (this.tag_counts || this.loading_tags) return;
		this.loading_tags = frappe
			.xcall("frappe.desk.reportview.get_stats", {
				stats: ["_user_tags"],
				doctype: this.frm.doctype,
			})
			.then((stats) => {
				const rows = (stats?._user_tags || []).filter(([tag]) => tag !== __("No Tags"));
				this.tag_counts = new Map(rows);
				this.refresh_details();
			})
			.finally(() => (this.loading_tags = null));
	}

	make_history(docinfo) {
		const { doc } = this.frm;
		const rows = (docinfo.versions || []).map((v) => ({ user: v.owner, at: v.creation }));
		if (!rows.length && doc.modified !== doc.creation) {
			rows.push({ user: doc.modified_by, at: doc.modified });
		}
		rows.push({ user: doc.owner, at: doc.creation, created: true });

		const list = document.createElement("ol");
		list.className = "form-menu-sheet__history flex flex-col";
		for (const row of rows) {
			const mine = row.user === frappe.session.user;
			const name = frappe.user.full_name(row.user);
			let text;
			if (row.created) text = mine ? __("You created this") : __("{0} created this", [name]);
			else text = mine ? __("You edited this") : __("{0} edited this", [name]);

			const item = document.createElement("li");
			item.className = "flex items-center";
			const label = document.createElement("p");
			label.textContent = text;
			const time = document.createElement("span");
			time.textContent = format_time(row.at);
			time.title = frappe.datetime.str_to_user(row.at);
			item.append(
				frappe.ui.avatar({
					label: name,
					image: frappe.user.image(row.user),
					size: "md",
				})[0],
				label,
				time
			);
			list.append(item);
		}
		return list;
	}

	make_like_row() {
		const frm = this.frm;
		if (frm.is_new()) return null;
		const liked = frappe.ui.is_liked(frm.doc);
		return {
			label: liked ? __("Unlike") : __("Like"),
			icon: "heart",
			css_class: liked ? "form-menu-sheet__liked" : undefined,
			onclick: () => {
				const $state = $("<span>").addClass(liked ? "liked" : "not-liked");
				frappe.ui.toggle_like($state, frm.doctype, frm.docname, () =>
					frm.sidebar?.refresh_like()
				);
			},
		};
	}

	make_heading() {
		const title = this.get_title();
		const section = document.createElement("div");
		section.className = "es-bottom-sheet__titles flex flex-col min-w-0";
		section.innerHTML = `
			<div class="es-bottom-sheet__title"></div>
			<div class="es-bottom-sheet__subtitle"></div>`;
		section.querySelector(".es-bottom-sheet__title").textContent = title;
		// Customer, Supplier and the like are named after their title, so the doctype says more
		section.querySelector(".es-bottom-sheet__subtitle").textContent =
			title === this.frm.docname ? __(this.frm.doctype) : this.frm.docname;
		return section;
	}

	pick_people(kind) {
		const frm = this.frm;
		const get_current_users = () => {
			const docinfo = frm.get_docinfo() || {};
			return kind === "assign"
				? (docinfo.assignments || []).map((a) => a.owner)
				: (docinfo.shared || [])
						.filter((s) => s && s.user && !s.everyone)
						.map((s) => s.user);
		};

		this.open_search_sheet({
			title: kind === "assign" ? __("Assign To") : __("Share With"),
			placeholder: __("Search people"),
			fetch: (txt) =>
				frappe.xcall("frappe.desk.search.search_link", {
					doctype: "User",
					txt,
					filters: { enabled: 1, user_type: "System User" },
					page_length: 20,
				}),
			options: (users) => {
				const chosen = get_current_users();
				return users.map(({ value: user }) => ({
					label: frappe.user.full_name(user),
					description: frappe.user.full_name(user) === user ? undefined : user,
					avatar: user,
					selected: chosen.includes(user),
					onclick: () => {
						if (kind === "assign") {
							return chosen.includes(user)
								? this.unassign_user(user)
								: this.assign_user(user);
						}
						return chosen.includes(user)
							? this.remove_share(user)
							: this.add_share(user);
					},
				}));
			},
		});
	}

	pick_tags() {
		const get_current_tags = () => (this.frm.doc._user_tags || "").split(",").filter(Boolean);
		const create_tag = (tag) => this.set_tags(tag, "add_tag");
		const search = this.open_search_sheet({
			title: __("Add Tag"),
			placeholder: __("Search or create a tag"),
			fetch: (txt) =>
				frappe.xcall("frappe.desk.doctype.tag.tag.get_tags", {
					doctype: this.frm.doctype,
					txt: txt.toLowerCase(),
				}),
			options: (tags, txt) => {
				const chosen = get_current_tags();
				const known = txt ? tags : [...new Set([...chosen, ...tags])];
				const rows = known.map((tag) => ({
					label: tag,
					selected: chosen.includes(tag),
					onclick: () =>
						this.set_tags(tag, chosen.includes(tag) ? "remove_tag" : "add_tag"),
				}));
				const exists = known.some((tag) => tag.toLowerCase() === txt.toLowerCase());
				if (txt && !exists) {
					rows.unshift({
						label: __("Create {0}", [txt]),
						icon: "plus",
						onclick: () => create_tag(txt).then(() => search.clear()),
					});
				}
				return rows;
			},
			on_enter: (txt) =>
				!get_current_tags().includes(txt) && create_tag(txt).then(() => search.clear()),
		});
	}

	/**
	 * A sheet on top of the menu: a search box over rows that toggle. A tap keeps it
	 * open and redraws it. The box waits for a tap, so the keyboard doesn't cover the list.
	 */
	open_search_sheet({ title, placeholder, fetch, options, on_enter }) {
		const field = document.createElement("div");
		field.className = "form-menu-sheet__search-field";
		const list = document.createElement("div");
		list.className = "form-menu-sheet__search flex flex-col";
		const search = frappe.ui.form.make_control({
			df: { fieldtype: "Data", fieldname: "search", placeholder, input_class: "input-sm" },
			parent: $(field),
			only_input: true,
			render_input: true,
		});
		const sheet = new frappe.ui.BottomSheet({
			title,
			header: field,
			content: list,
			height: "full",
		});

		const get_query = () => (search.$input.val() || "").trim();
		const draw_results = (results, txt) => {
			// a reply can arrive after the sheet is closed, or after more typing
			if (!sheet.is_open || get_query() !== txt) return;
			const rows = options(results, txt).map((row) => ({
				...row,
				onclick: () =>
					Promise.resolve(row.onclick()).then(() => {
						draw_results(results, txt);
						return false;
					}),
			}));
			const built = sheet.build_options(rows);
			built.querySelectorAll(".es-bottom-sheet__option").forEach((el, i) => {
				const user = rows[i].avatar;
				if (!user) return;
				const name = frappe.user.full_name(user);
				el.prepend(
					frappe.ui.avatar({
						label: name,
						image: frappe.user.image(user),
						size: "sm",
					})[0]
				);
			});
			list.replaceChildren(built);
		};
		const run_search = () => {
			const txt = get_query();
			return fetch(txt).then((results) => draw_results(results || [], txt));
		};
		search.$input.on("input", frappe.utils.debounce(run_search, 200));
		if (on_enter) {
			search.$input.on("keydown", (e) => {
				if (e.key !== "Enter" || e.originalEvent?.isComposing || !get_query()) return;
				e.preventDefault();
				on_enter(get_query());
			});
		}
		sheet.open();
		run_search();
		return {
			clear: () => {
				search.$input.val("");
				return run_search();
			},
		};
	}

	open_uploader() {
		const menu = this.sheet;
		const attachments = this.frm.attachments;
		const body = document.createElement("div");
		body.className = "form-menu-sheet__upload";
		let sheet;
		const file_uploader = attachments.new_attachment(null, {
			wrapper: body,
			on_success: (file) => {
				attachments.attachment_uploaded(file);
				this.apply_change();
				const done = file_uploader.uploader.files.every((f) => f.request_succeeded);
				if (done) sheet?.close("option");
			},
			// Google Drive and other apps open a window of their own, which the sheets would cover
			before_other_picker: () => menu.close("option"),
		});
		return file_uploader.ready.then(() => {
			if (this.sheet !== menu) return;
			sheet = new frappe.ui.BottomSheet({
				title: __("Upload"),
				subtitle: this.get_title(),
				content: body,
			});
			sheet.open();
		});
	}

	assign_user(user) {
		const frm = this.frm;
		return frappe
			.xcall("frappe.desk.form.assign_to.add", {
				args: { assign_to: [user], doctype: frm.doctype, name: frm.docname },
			})
			.then((assignments) => this.apply_change(() => frm.assign_to.render(assignments)));
	}

	unassign_user(user) {
		return Promise.resolve(this.frm.assign_to.remove(user)).then(() => this.apply_change());
	}

	add_share(user) {
		const frm = this.frm;
		return frappe
			.xcall("frappe.share.add", {
				doctype: frm.doctype,
				name: frm.docname,
				user,
				read: 1,
				notify: 1,
			})
			.then(() => this.reload_docinfo());
	}

	remove_share(user) {
		const frm = this.frm;
		const everyone = user === EVERYONE;
		return frappe
			.xcall("frappe.share.set_permission", {
				doctype: frm.doctype,
				name: frm.docname,
				user: everyone ? "" : user,
				everyone: everyone ? 1 : 0,
				permission_to: "read",
				value: 0,
			})
			.then(() => this.reload_docinfo());
	}

	// the same calls and bookkeeping as TagEditor, which keeps the sidebar's pills in step
	set_tags(tag, method) {
		const editor = this.frm.tags;
		return frappe
			.xcall(`frappe.desk.doctype.tag.tag.${method}`, editor.get_args(tag))
			.then((stored) => {
				const tags = (this.frm.doc._user_tags || "").split(",").filter(Boolean);
				const counts = this.tag_counts;
				if (method === "add_tag") {
					const added = stored || tag;
					if (!(added in frappe.tags.colors)) frappe.tags.reset_colors();
					if (!tags.includes(added)) {
						tags.push(added);
						counts?.set(added, (counts.get(added) || 0) + 1);
					}
				} else if (tags.includes(tag)) {
					tags.splice(tags.indexOf(tag), 1);
					const left = (counts?.get(tag) || 1) - 1;
					if (left > 0) counts?.set(tag, left);
					else counts?.delete(tag);
				}
				editor.update_user_tags(tags.join(","));
				this.apply_change();
			});
	}

	reload_docinfo() {
		return new Promise((resolve) =>
			this.frm.sidebar.reload_docinfo(() => {
				this.frm.shared?.refresh();
				this.apply_change();
				resolve();
			})
		);
	}

	apply_change(update) {
		update && update();
		this.refresh_details();
	}
};
