// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

const PEOPLE_SHOWN = 6;
const TAGS_SHOWN = 4;
const TILES_PER_ROW = 4;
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
	Actions: "zap",
};

// what fits on a tile; screen readers still get the full label
const short_labels = () => ({
	"Request via Web Form": __("Web Form"),
});

const lookup = (map, label) => Object.entries(map).find(([key]) => __(key) === label)?.[1];

/**
 * The form's "..." menu on a phone: one bottom sheet with the doctype's own
 * buttons, the sidebar's assignments, attachments, tags and shares, then the
 * standard actions. Built from the page's menu store on every open, so
 * buttons added or removed by client scripts show as they do in the menu.
 */
frappe.ui.form.MobileMenu = class MobileMenu {
	constructor(frm) {
		this.frm = frm;
	}

	sheet_opts(rows) {
		const frm = this.frm;
		const flat = (rows || [])
			.flatMap((row) => (row && row.options ? row.options : [row]))
			.filter(Boolean)
			.map((row) => ({ ...row, icon: row.icon || lookup(ROW_ICONS, row.label) }));
		const custom_buttons = flat
			.filter((row) => row.user_action)
			.map((row) => ({ ...row, icon: row.mobile_icon || row.icon }));
		const hidden = this.hidden_labels();
		const standard = flat.filter((row) => !row.user_action && !hidden.includes(row.label));
		const take = (label) => standard.find((row) => row.label === label);
		const danger = [take(__("Discard")), take(__("Delete"))]
			.filter(Boolean)
			.map((row) => ({ ...row, theme: "red" }));
		const new_doc = take(__("New {0}", [__(frm.doctype)]));
		const copy = take(__("Copy to Clipboard"));
		const follow = take(__("Follow")) || take(__("Unfollow"));
		const like = this.like_row();
		const ordered = [
			new_doc && { ...new_doc, icon: "plus", short_label: __("New") },
			...["Print", "Email", "Remind Me", "Rename"].map((label) => take(__(label))),
			follow,
			like,
		].filter(Boolean);
		const placed = [copy, ...danger, ...ordered].map((row) => row?.label);
		const actions = this.fill_rows({
			rows: [...ordered, ...standard.filter((row) => !placed.includes(row.label))],
			danger,
			optional: [like, follow].filter(Boolean),
			spare: ["Duplicate", "Reload", "Show Links"]
				.map((label) => flat.find((row) => !row.user_action && row.label === __(label)))
				.filter(Boolean),
		});

		return {
			...(frm.is_new()
				? { title: this.title(), subtitle: __(frm.doctype) }
				: {
						header: () =>
							[this.heading(), copy && this.copy_button(copy)].filter(Boolean),
				  }),
			show_close: true,
			content: (sheet) => {
				this.sheet = sheet;
				return this.render({ custom_buttons, actions });
			},
			on_close: () => (this.sheet = null),
		};
	}

	// full rows of tiles only: past two rows the optional ones go, before that spare ones are added
	fill_rows({ rows, danger, optional, spare }) {
		const count = rows.length + danger.length;
		const extra = count % TILES_PER_ROW;
		if (this.frm.is_new() || !extra) return [...rows, ...danger];
		const missing = TILES_PER_ROW - extra;
		const can_drop = optional.length >= extra;
		const can_add = spare.length >= missing;
		if (can_drop && (count > 2 * TILES_PER_ROW || !can_add)) {
			const dropped = optional.slice(0, extra);
			return [...rows.filter((row) => !dropped.includes(row)), ...danger];
		}
		return [...rows, ...spare.slice(0, missing), ...danger];
	}

	copy_button(row) {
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

	// these stay in the desktop menu, or fill up a row of tiles
	hidden_labels() {
		const labels = [
			__("Jump to field"),
			__("Undo"),
			__("Redo"),
			__("Reload"),
			__("Show Links"),
			__("Attach PDF"),
			__("Duplicate"),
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
			__("Copy to Clipboard"),
		];
	}

	title() {
		const frm = this.frm;
		if (frm.is_new()) return __("New {0}", [__(frm.doctype)]);
		const value = frm.meta.title_field && frm.doc[frm.meta.title_field];
		return strip_html(String(value || frm.docname));
	}

	render({ custom_buttons, actions }) {
		const sheet = this.sheet;
		const root = document.createElement("div");
		root.className = "form-menu-sheet flex flex-col";
		// iOS Safari applies :active only inside an element that listens for touches
		root.addEventListener("touchstart", () => {}, { passive: true });

		if (custom_buttons.length) root.append(this.group_custom_buttons(custom_buttons));

		this.details = document.createElement("div");
		this.details.className = "form-menu-sheet__details flex flex-col";
		root.append(this.details);
		this.refresh_details();

		if (actions.length === 1) root.append(sheet.build_options(actions));
		else if (actions.length) root.append(this.tiles(actions));

		return root;
	}

	group_custom_buttons(rows) {
		const wrap = document.createElement("div");
		wrap.className = "flex flex-col";
		const loose = rows.filter((row) => !Array.isArray(row.submenu));
		let groups = rows.filter((row) => Array.isArray(row.submenu));
		let folded;
		if (loose.length > 1) {
			const actions = groups.find((row) => row.label === __("Actions"));
			folded = {
				label: __("Actions"),
				icon: actions?.icon,
				submenu: [...loose, ...(actions ? actions.submenu : [])],
			};
			groups = [folded, ...groups.filter((row) => row !== actions)];
		} else if (loose.length) {
			wrap.append(
				this.sheet.build_options(
					loose.map((row) => ({ ...row, icon: row.icon || "square-mouse-pointer" }))
				)
			);
		}
		for (const row of groups) {
			wrap.append(
				this.disclosure({
					label: row.label,
					icon: row.icon || lookup(GROUP_ICONS, row.label) || "square-mouse-pointer",
					summary: String(row.submenu.length),
					body: this.sheet.build_options(row.submenu),
					open: row === folded,
				})
			);
		}
		return wrap;
	}

	disclosure({ label, icon, summary, body, add, add_label, open = false }) {
		const section = document.createElement("section");
		section.className = "form-menu-sheet__section";
		const panel_id = frappe.utils.get_random(8);

		const head = document.createElement("div");
		head.className = "form-menu-sheet__head flex items-center";
		const toggle = document.createElement("button");
		toggle.type = "button";
		toggle.className = "form-menu-sheet__toggle flex items-center";
		toggle.setAttribute("aria-controls", panel_id);
		toggle.innerHTML = `
			${icon ? frappe.utils.icon(icon, "sm", "", "", "form-menu-sheet__icon") : ""}
			<span class="form-menu-sheet__label"></span>
			<span class="form-menu-sheet__summary"></span>
			${frappe.utils.icon("chevron-down", "sm", "", "", "form-menu-sheet__chevron")}`;
		toggle.querySelector(".form-menu-sheet__label").textContent = label;
		toggle.querySelector(".form-menu-sheet__summary").textContent = summary || "";
		head.append(toggle);

		if (add) {
			const plus = frappe.ui.button({
				icon: "plus",
				variant: "ghost",
				title: add_label || label,
				onclick: add,
			});
			head.append(plus[0]);
		}

		const panel = document.createElement("div");
		panel.className = "form-menu-sheet__panel";
		panel.id = panel_id;
		const inner = document.createElement("div");
		inner.className = "form-menu-sheet__panel-inner";
		inner.append(body);
		panel.append(inner);

		section.append(head, panel);
		this.bind_toggle({ section, toggle, panel, open });
		return section;
	}

	bind_toggle({ section, toggle, panel, open = false }) {
		const set_open = (value) => {
			toggle.setAttribute("aria-expanded", String(value));
			section.toggleAttribute("data-open", value);
			panel.inert = !value;
		};
		set_open(open);
		toggle.addEventListener("click", () =>
			set_open(toggle.getAttribute("aria-expanded") !== "true")
		);
	}

	refresh_details() {
		if (!this.details) return;
		const frm = this.frm;
		this.details.replaceChildren();
		if (frm.is_new() || !frm.sidebar) return;
		const docinfo = frm.get_docinfo() || {};

		const assigned = (docinfo.assignments || []).map((a) => a.owner);
		this.details.append(
			this.disclosure({
				label: __("Assigned To"),
				icon: "users",
				summary: this.people_summary(assigned),
				body: this.people(
					assigned,
					(user) => this.unassign(user),
					__("Nobody is assigned yet.")
				),
				add: () => this.pick_people("assign"),
				add_label: __("Assign"),
			})
		);

		const files = frm.attachments ? frm.attachments.get_attachments() : [];
		const can_attach = frm.has_perm("write") && !frm.attachments?.max_reached();
		this.details.append(
			this.disclosure({
				label: __("Attachments"),
				icon: "paperclip",
				summary: this.files_summary(files),
				body: this.files(files),
				add: can_attach && (() => this.upload()),
				add_label: __("Attach File"),
			})
		);

		if (!frm.meta.issingle && frm.tags) {
			const tags = (frm.doc._user_tags || "").split(",").filter(Boolean);
			this.details.append(
				this.disclosure({
					label: __("Tags"),
					icon: "tag",
					summary: this.count_summary(tags, __("1 tag"), __("{0} tags", [tags.length])),
					body: this.tags(tags),
					add: () => this.pick_tags(),
					add_label: __("Add Tag"),
				})
			);
		}

		const can_share = frappe.model.can_share(null, frm);
		const shares = (docinfo.shared || []).filter(Boolean);
		const has_everyone = shares.some((s) => s.everyone);
		const shared = shares.filter((s) => s.user && !s.everyone).map((s) => s.user);
		if (has_everyone) shared.unshift(EVERYONE);
		this.details.append(
			this.disclosure({
				label: __("Shared With"),
				icon: "share-2",
				summary: has_everyone ? __("Everyone") : this.people_summary(shared),
				body: this.people(
					shared,
					can_share && ((user) => this.unshare(user)),
					__("Only people with the role can see this.")
				),
				add: can_share && (() => this.pick_people("share")),
				add_label: __("Share"),
			})
		);
	}

	people_summary(users) {
		if (!users.length) return "";
		return users.length === 1 ? __("1 person") : __("{0} people", [users.length]);
	}

	files_summary(files) {
		return this.count_summary(files, __("1 file"), __("{0} files", [files.length]));
	}

	count_summary(items, one, many) {
		if (!items.length) return "";
		return items.length === 1 ? one : many;
	}

	people(users, remove, empty_text) {
		const wrap = document.createElement("div");
		wrap.className = "form-menu-sheet__pills flex flex-wrap";
		const draw = (all) => {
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
				if (remove) {
					const x = document.createElement("button");
					x.type = "button";
					x.className = "form-menu-sheet__pill-remove";
					x.setAttribute("aria-label", __("Remove {0}", [name]));
					x.innerHTML = frappe.utils.icon("x", "xs");
					x.addEventListener("click", () => remove(user));
					pill.append(x);
				}
				wrap.append(pill);
			}
			const hidden = users.length - PEOPLE_SHOWN;
			if (hidden > 0) {
				const more = document.createElement("button");
				more.type = "button";
				more.className = "form-menu-sheet__pill form-menu-sheet__pill-more";
				more.setAttribute("aria-expanded", String(all));
				more.textContent = all ? __("Show less") : __("{0} more", [hidden]);
				more.addEventListener("click", () => draw(!all));
				wrap.append(more);
			}
			if (!users.length) {
				const empty = document.createElement("p");
				empty.className = "form-menu-sheet__empty";
				empty.textContent = empty_text;
				wrap.append(empty);
			}
		};
		draw(false);
		return wrap;
	}

	files(files) {
		const wrap = document.createElement("div");
		wrap.className = "flex flex-col";
		const can_delete = files.length && this.frm.attachments.can_delete_attachment();
		for (const file of files) {
			const name = file.file_name || file.file_url;
			const item = document.createElement("div");
			item.className = "flex items-center";
			const row = document.createElement("a");
			row.className = "form-menu-sheet__file flex flex-1 items-center";
			row.href = this.frm.attachments.get_file_url(file);
			row.target = "_blank";
			row.rel = "noopener noreferrer";
			row.innerHTML = `${frappe.utils.icon(
				"file",
				"sm"
			)}<span class="form-menu-sheet__file-name"></span>`;
			row.querySelector(".form-menu-sheet__file-name").textContent = name;
			if (cint(file.is_private)) {
				const lock = $(frappe.utils.icon("lock", "xs"))[0];
				lock.setAttribute("role", "img");
				lock.setAttribute("aria-label", __("Private"));
				row.append(lock);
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
		if (!files.length) {
			const empty = document.createElement("p");
			empty.className = "form-menu-sheet__empty";
			empty.textContent = __("No files attached.");
			wrap.append(empty);
		}
		return wrap;
	}

	tags(tags) {
		const wrap = document.createElement("div");
		wrap.className = "form-menu-sheet__tag-text flex flex-wrap items-baseline";
		if (!tags.length) {
			const empty = document.createElement("p");
			empty.className = "form-menu-sheet__empty";
			empty.textContent = __("No tags yet.");
			wrap.append(empty);
			return wrap;
		}
		const draw = (all) => {
			const list = document.createElement("span");
			list.textContent = (all ? tags : tags.slice(0, TAGS_SHOWN)).join(", ");
			wrap.replaceChildren(list);
			const hidden = tags.length - TAGS_SHOWN;
			if (hidden > 0) {
				const more = document.createElement("button");
				more.type = "button";
				more.className = "form-menu-sheet__tag-more";
				more.setAttribute("aria-expanded", String(all));
				more.textContent = all ? __("Show less") : __("{0} more", [hidden]);
				more.addEventListener("click", () => draw(!all));
				wrap.append(more);
			}
		};
		draw(false);
		return wrap;
	}

	tiles(rows) {
		const grid = document.createElement("div");
		grid.className = "form-menu-sheet__tiles";
		grid.append(...rows.map((row) => this.tile(row)));
		return grid;
	}

	tile(row) {
		const button = document.createElement("button");
		button.type = "button";
		button.className = "form-menu-sheet__tile flex flex-col items-center justify-center";
		if (row.css_class) button.classList.add(row.css_class);
		if (row.theme) button.dataset.theme = row.theme;
		button.innerHTML = `${row.icon ? frappe.utils.icon(row.icon, "sm") : ""}<span></span>`;
		const short_label = row.short_label || lookup(short_labels(), row.label);
		button.querySelector("span").textContent = short_label || row.label;
		if (short_label) button.setAttribute("aria-label", row.label);
		button.disabled = !!row.disabled;
		button.addEventListener("click", (e) => {
			if (row.onclick?.(e, this.sheet) !== false) this.sheet?.close("option");
		});
		return button;
	}

	like_row() {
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

	heading() {
		const { doc, doctype, docname } = this.frm;
		const when = (value) =>
			cint(frappe.boot.user.show_absolute_datetime_in_timeline) ||
			frappe.defaults.is_enabled("show_absolute_datetime_in_timeline")
				? frappe.datetime.str_to_user(value)
				: frappe.datetime.prettyDate(value);
		const by = (user, mine, theirs) => (user === frappe.session.user ? mine : theirs);
		const edited = by(
			doc.modified_by,
			__("You edited this {0}", [when(doc.modified)]),
			__("{0} edited this {1}", [frappe.user.full_name(doc.modified_by), when(doc.modified)])
		);
		const created = by(
			doc.owner,
			__("You created this {0}", [when(doc.creation)]),
			__("{0} created this {1}", [frappe.user.full_name(doc.owner), when(doc.creation)])
		);

		const section = document.createElement("div");
		section.className = "form-menu-sheet__heading";
		const panel_id = frappe.utils.get_random(8);
		section.innerHTML = `
			<div class="es-bottom-sheet__title"></div>
			<button type="button" class="form-menu-sheet__meta-toggle flex items-center gap-1" aria-controls="${panel_id}">
				<span></span>
				${frappe.utils.icon("chevron-down", "xs", "", "", "form-menu-sheet__chevron")}
			</button>
			<div class="form-menu-sheet__panel" id="${panel_id}">
				<div class="form-menu-sheet__panel-inner"><p></p><p></p></div>
			</div>`;
		const toggle = section.querySelector("button");
		const lines = section.querySelectorAll("p");
		section.querySelector(".es-bottom-sheet__title").textContent = this.title();
		toggle.querySelector("span").textContent = edited;
		lines[0].textContent = created;
		lines[1].textContent = `${__(doctype)} · ${docname}`;
		this.bind_toggle({
			section,
			toggle,
			panel: section.querySelector(".form-menu-sheet__panel"),
		});
		return section;
	}

	pick_people(kind) {
		const frm = this.frm;
		const current = () => {
			const docinfo = frm.get_docinfo() || {};
			return kind === "assign"
				? (docinfo.assignments || []).map((a) => a.owner)
				: (docinfo.shared || [])
						.filter((s) => s && s.user && !s.everyone)
						.map((s) => s.user);
		};

		this.search_step({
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
				const chosen = current();
				return users.map(({ value: user }) => ({
					label: frappe.user.full_name(user),
					description: user,
					image: frappe.user.image(user) || undefined,
					selected: chosen.includes(user),
					onclick: () => {
						if (kind === "assign") {
							return chosen.includes(user) ? this.unassign(user) : this.assign(user);
						}
						return chosen.includes(user) ? this.unshare(user) : this.share(user);
					},
				}));
			},
		});
	}

	pick_tags() {
		const current = () => (this.frm.doc._user_tags || "").split(",").filter(Boolean);
		const create = (tag) => this.set_tags(tag, "add_tag");
		const step = this.search_step({
			title: __("Add Tag"),
			placeholder: __("Search or create a tag"),
			fetch: (txt) =>
				frappe.xcall("frappe.desk.doctype.tag.tag.get_tags", {
					doctype: this.frm.doctype,
					txt: txt.toLowerCase(),
				}),
			options: (tags, txt) => {
				const chosen = current();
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
						onclick: () => create(txt).then(() => step.clear()),
					});
				}
				return rows;
			},
			on_enter: (txt) => !current().includes(txt) && create(txt).then(() => step.clear()),
		});
	}

	/** A step with a search box over rows that toggle: a tap keeps the step open and redraws it. */
	search_step({ title, placeholder, fetch, options, on_enter }) {
		const sheet = this.sheet;
		const body = document.createElement("div");
		body.className = "form-menu-sheet__search flex flex-col";
		const list = document.createElement("div");
		list.className = "flex flex-col";
		const search = frappe.ui.form.make_control({
			df: { fieldtype: "Data", fieldname: "search", placeholder, input_class: "input-sm" },
			parent: $(body),
			render_input: true,
		});
		body.append(list);

		const value = () => (search.$input.val() || "").trim();
		const draw = (results, txt) => {
			// a reply can arrive after the sheet is closed, or after more typing
			if (this.sheet !== sheet || value() !== txt) return;
			const rows = options(results, txt).map((row) => ({
				...row,
				onclick: () =>
					Promise.resolve(row.onclick()).then(() => {
						draw(results, txt);
						return false;
					}),
			}));
			list.replaceChildren(sheet.build_options(rows));
		};
		const find = () => {
			const txt = value();
			return fetch(txt).then((results) => draw(results || [], txt));
		};
		search.$input.on("input", frappe.utils.debounce(find, 200));
		if (on_enter) {
			search.$input.on("keydown", (e) => {
				if (e.key !== "Enter" || e.originalEvent?.isComposing || !value()) return;
				e.preventDefault();
				on_enter(value());
			});
		}
		find();

		sheet.push({
			title,
			content: body,
			on_show: () => search.$input.trigger("focus"),
		});
		sheet.set_height("full");
		return {
			clear: () => {
				search.$input.val("");
				return find();
			},
		};
	}

	upload() {
		const sheet = this.sheet;
		const attachments = this.frm.attachments;
		const body = document.createElement("div");
		body.className = "form-menu-sheet__upload";
		const file_uploader = attachments.new_attachment(null, {
			wrapper: body,
			on_success: (file) => {
				attachments.attachment_uploaded(file);
				this.after_change();
				const done = file_uploader.uploader.files.every((f) => f.request_succeeded);
				if (done && body.isConnected) sheet.pop();
			},
			// Google Drive and other apps open a window of their own, which the sheet would cover
			before_other_picker: () => sheet.close("option"),
		});
		return file_uploader.ready.then(() => {
			if (this.sheet !== sheet) return;
			sheet.push({ title: __("Upload"), subtitle: this.title(), content: body });
		});
	}

	assign(user) {
		const frm = this.frm;
		return frappe
			.xcall("frappe.desk.form.assign_to.add", {
				args: { assign_to: [user], doctype: frm.doctype, name: frm.docname },
			})
			.then((assignments) => this.after_change(() => frm.assign_to.render(assignments)));
	}

	unassign(user) {
		return Promise.resolve(this.frm.assign_to.remove(user)).then(() => this.after_change());
	}

	share(user) {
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

	unshare(user) {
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
				if (method === "add_tag") {
					if (!((stored || tag) in frappe.tags.colors)) frappe.tags.reset_colors();
					if (!tags.includes(stored || tag)) tags.push(stored || tag);
				} else if (tags.includes(tag)) {
					tags.splice(tags.indexOf(tag), 1);
				}
				editor.update_user_tags(tags.join(","));
				this.after_change();
			});
	}

	reload_docinfo() {
		return new Promise((resolve) =>
			this.frm.sidebar.reload_docinfo(() => {
				this.frm.shared?.refresh();
				this.after_change();
				resolve();
			})
		);
	}

	after_change(update) {
		update && update();
		this.refresh_details();
	}
};
