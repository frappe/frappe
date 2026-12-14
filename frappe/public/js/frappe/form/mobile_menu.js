// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

const PEOPLE_SHOWN = 6;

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
		const flat = (rows || []).flatMap((row) => (row && row.options ? row.options : [row]));
		const own = flat.filter((row) => row && row.user_action);
		const keyboard_only = [__("Jump to field"), __("Undo"), __("Redo")];
		const standard = flat.filter(
			(row) => row && !row.user_action && !keyboard_only.includes(row.label)
		);
		const del = standard.find((row) => row.label === __("Delete"));
		const primary_labels = [
			__("Print"),
			__("Email"),
			__("Duplicate"),
			__("Follow"),
			__("Unfollow"),
			__("New {0}", [__(frm.doctype)]),
		];
		const primary = standard.filter((row) => primary_labels.includes(row.label));
		const more = standard.filter((row) => row !== del && !primary.includes(row));

		return {
			title: this.title(),
			subtitle: frm.is_new() ? __(frm.doctype) : `${__(frm.doctype)} · ${frm.docname}`,
			show_close: true,
			content: (sheet) => {
				this.sheet = sheet;
				return this.render({ own, primary, more, del });
			},
			on_close: () => (this.sheet = null),
		};
	}

	title() {
		const frm = this.frm;
		if (frm.is_new()) return __("New {0}", [__(frm.doctype)]);
		const value = frm.meta.title_field && frm.doc[frm.meta.title_field];
		return strip_html(String(value || frm.docname));
	}

	render({ own, primary, more, del }) {
		const sheet = this.sheet;
		const root = document.createElement("div");
		root.className = "form-menu-sheet flex flex-col";

		if (own.length) root.append(this.own_actions(own));

		this.details = document.createElement("div");
		this.details.className = "form-menu-sheet__details flex flex-col";
		root.append(this.details);
		this.refresh_details();

		const like = this.like_row();
		const actions = like ? [...primary, like] : primary;
		if (actions.length) root.append(sheet.build_options(actions));
		if (more.length) {
			root.append(this.disclosure({ label: __("More"), body: sheet.build_options(more) }));
		}
		if (del) root.append(sheet.build_options([del]));
		if (!this.frm.is_new()) root.append(this.meta_lines());
		return root;
	}

	own_actions(rows) {
		const wrap = document.createElement("div");
		wrap.className = "flex flex-col";
		const loose = rows.filter((row) => !Array.isArray(row.submenu));
		if (loose.length) wrap.append(this.sheet.build_options(loose));
		for (const row of rows.filter((row) => Array.isArray(row.submenu))) {
			wrap.append(
				this.disclosure({
					label: row.label,
					summary: String(row.submenu.length),
					body: this.sheet.build_options(row.submenu),
				})
			);
		}
		return wrap;
	}

	disclosure({ label, summary, body, add, add_label }) {
		const section = document.createElement("section");
		section.className = "form-menu-sheet__section";
		const panel_id = frappe.utils.get_random(8);

		const head = document.createElement("div");
		head.className = "form-menu-sheet__head flex items-center";
		const toggle = document.createElement("button");
		toggle.type = "button";
		toggle.className = "form-menu-sheet__toggle flex items-center";
		toggle.setAttribute("aria-expanded", "false");
		toggle.setAttribute("aria-controls", panel_id);
		toggle.innerHTML = `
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
		panel.inert = true;
		const inner = document.createElement("div");
		inner.className = "form-menu-sheet__panel-inner";
		inner.append(body);
		panel.append(inner);

		toggle.addEventListener("click", () => {
			const open = toggle.getAttribute("aria-expanded") !== "true";
			toggle.setAttribute("aria-expanded", String(open));
			section.toggleAttribute("data-open", open);
			panel.inert = !open;
		});

		section.append(head, panel);
		return section;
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
				summary: this.people_summary(assigned),
				body: this.people(assigned, (user) => this.unassign(user)),
				add: () => this.pick_people("assign"),
				add_label: __("Assign"),
			})
		);

		const files = frm.attachments ? frm.attachments.get_attachments() : [];
		this.details.append(
			this.disclosure({
				label: __("Attachments"),
				summary: files.length ? __("{0} files", [files.length]) : "",
				body: this.files(files),
				add: () => {
					this.sheet?.close("option");
					frm.attachments.new_attachment();
				},
				add_label: __("Attach File"),
			})
		);

		if (!frm.meta.issingle && frm.tags) {
			const tags = (frm.doc._user_tags || "").split(",").filter(Boolean);
			this.details.append(
				this.disclosure({
					label: __("Tags"),
					summary: tags.join(", "),
					body: this.tags(tags),
					add: () => this.add_tag(),
					add_label: __("Add Tag"),
				})
			);
		}

		const shared = (docinfo.shared || [])
			.filter((s) => s && s.user && !s.everyone)
			.map((s) => s.user);
		this.details.append(
			this.disclosure({
				label: __("Shared With"),
				summary: shared.length ? __("{0} people", [shared.length]) : "",
				body: this.people(shared, (user) => this.unshare(user)),
				add: () => this.pick_people("share"),
				add_label: __("Share"),
			})
		);
	}

	people_summary(users) {
		if (!users.length) return "";
		if (users.length > 2) return __("{0} people", [users.length]);
		return users.map((user) => frappe.user.full_name(user)).join(", ");
	}

	people(users, remove) {
		const wrap = document.createElement("div");
		wrap.className = "form-menu-sheet__pills flex flex-wrap";
		const draw = (all) => {
			wrap.replaceChildren();
			for (const user of all ? users : users.slice(0, PEOPLE_SHOWN)) {
				const name = frappe.user.full_name(user);
				const pill = document.createElement("span");
				pill.className = "form-menu-sheet__pill flex items-center";
				pill.title = name;
				pill.append(
					frappe.ui.avatar({
						label: name,
						image: frappe.user.image(user),
						size: "sm",
					})[0],
					document.createTextNode(name.split(" ")[0])
				);
				const x = document.createElement("button");
				x.type = "button";
				x.className = "form-menu-sheet__pill-remove";
				x.setAttribute("aria-label", __("Remove {0}", [name]));
				x.innerHTML = frappe.utils.icon("x", "xs");
				x.addEventListener("click", () => remove(user));
				pill.append(x);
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
				empty.textContent = __("Nobody yet");
				wrap.append(empty);
			}
		};
		draw(false);
		return wrap;
	}

	files(files) {
		const wrap = document.createElement("div");
		wrap.className = "flex flex-col";
		for (const file of files) {
			const name = file.file_name || file.file_url;
			const row = document.createElement("a");
			row.className = "form-menu-sheet__file flex items-center";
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
			wrap.append(row);
		}
		if (!files.length) {
			const empty = document.createElement("p");
			empty.className = "form-menu-sheet__empty";
			empty.textContent = __("No files attached");
			wrap.append(empty);
		}
		return wrap;
	}

	tags(tags) {
		const wrap = document.createElement("div");
		wrap.className = "form-menu-sheet__pills flex flex-wrap";
		for (const tag of tags) {
			const pill = document.createElement("span");
			pill.className = "form-menu-sheet__pill flex items-center";
			pill.append(document.createTextNode(tag));
			const x = document.createElement("button");
			x.type = "button";
			x.className = "form-menu-sheet__pill-remove";
			x.setAttribute("aria-label", __("Remove {0}", [tag]));
			x.innerHTML = frappe.utils.icon("x", "xs");
			x.addEventListener("click", () => this.remove_tag(tag));
			pill.append(x);
			wrap.append(pill);
		}
		if (!tags.length) {
			const empty = document.createElement("p");
			empty.className = "form-menu-sheet__empty";
			empty.textContent = __("No tags yet");
			wrap.append(empty);
		}
		return wrap;
	}

	like_row() {
		const frm = this.frm;
		if (frm.is_new()) return null;
		const liked = frappe.ui.is_liked(frm.doc);
		return {
			label: liked ? __("Unlike") : __("Like"),
			onclick: () => {
				const $state = $("<span>").addClass(liked ? "liked" : "not-liked");
				frappe.ui.toggle_like($state, frm.doctype, frm.docname, () =>
					frm.sidebar?.refresh_like()
				);
			},
		};
	}

	meta_lines() {
		const doc = this.frm.doc;
		const when = (value) =>
			cint(frappe.boot.user.show_absolute_datetime_in_timeline) ||
			frappe.defaults.is_enabled("show_absolute_datetime_in_timeline")
				? frappe.datetime.str_to_user(value)
				: frappe.datetime.prettyDate(value);
		const line = (user, mine, theirs, value) => {
			const p = document.createElement("p");
			const who = user === frappe.session.user ? mine : theirs;
			p.textContent = `${who} · ${when(value)}`;
			return p;
		};
		const wrap = document.createElement("div");
		wrap.className = "form-menu-sheet__meta";
		wrap.append(
			line(
				doc.modified_by,
				__("Last Edited By You"),
				__("Last Edited By {0}", [frappe.user.full_name(doc.modified_by)]),
				doc.modified
			),
			line(
				doc.owner,
				__("Created By You"),
				__("Created By {0}", [frappe.user.full_name(doc.owner)]),
				doc.creation
			)
		);
		return wrap;
	}

	pick_people(kind) {
		const frm = this.frm;
		const current = () => {
			const docinfo = frm.get_docinfo() || {};
			return kind === "assign"
				? (docinfo.assignments || []).map((a) => a.owner)
				: (docinfo.shared || []).filter((s) => s && s.user).map((s) => s.user);
		};

		const body = document.createElement("div");
		body.className = "flex flex-col";
		const list = document.createElement("div");
		list.className = "flex flex-col";

		const search = frappe.ui.form.make_control({
			df: {
				fieldtype: "Data",
				fieldname: "search",
				placeholder: __("Search people"),
				input_class: "input-sm",
			},
			parent: $(body),
			render_input: true,
		});
		body.append(list);

		const draw = (results) => {
			const chosen = current();
			list.replaceChildren(
				this.sheet.build_options(
					results.map((r) => ({
						label: frappe.user.full_name(r.value),
						description: r.value,
						image: frappe.user.image(r.value) || undefined,
						selected: chosen.includes(r.value),
						onclick: () => {
							const done = chosen.includes(r.value)
								? kind === "assign"
									? this.unassign(r.value)
									: this.unshare(r.value)
								: kind === "assign"
								? this.assign(r.value)
								: this.share(r.value);
							return Promise.resolve(done).then(() => {
								draw(results);
								return false;
							});
						},
					}))
				)
			);
		};

		const find = frappe.utils.debounce((txt) => {
			frappe
				.xcall("frappe.desk.search.search_link", {
					doctype: "User",
					txt: txt || "",
					filters: { enabled: 1, user_type: "System User" },
					page_length: 20,
				})
				.then((results) => draw(results || []));
		}, 200);
		search.$input.on("input", () => find(search.get_input_value()));
		find("");

		this.sheet.push({
			title: kind === "assign" ? __("Assign To") : __("Share With"),
			content: body,
			on_show: () => search.$input.trigger("focus"),
		});
		this.sheet.set_height?.("full");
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
		return frappe
			.xcall("frappe.share.set_permission", {
				doctype: frm.doctype,
				name: frm.docname,
				user,
				permission_to: "read",
				value: 0,
			})
			.then(() => this.reload_docinfo());
	}

	add_tag() {
		frappe.prompt(
			{ fieldtype: "Data", fieldname: "tag", label: __("Tag"), reqd: 1 },
			({ tag }) => this.set_tags(tag.trim(), "add_tag"),
			__("Add Tag"),
			__("Add")
		);
	}

	remove_tag(tag) {
		return this.set_tags(tag, "remove_tag");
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
