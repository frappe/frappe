// Copyright (c) 2026, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt

// The parts of the form timeline that only run after the first render or a
// click: comment edit, delete and publish, email compose, filters, menus and
// scroll anchoring. Kept out of form.bundle.js; FormTimeline mixes them in on
// first use (see load_timeline_actions).

const timelines_with_pending_deletes = new Set();
let pending_delete_listeners = false;
function track_pending_deletes(timeline) {
	timelines_with_pending_deletes.add(timeline);
	if (pending_delete_listeners) return;
	pending_delete_listeners = true;
	const flush = (method) => {
		timelines_with_pending_deletes.forEach((t) => t[method]());
		timelines_with_pending_deletes.clear();
	};
	frappe.router.on("change", () => flush("flush_comment_deletes"));
	window.addEventListener("pagehide", () => flush("send_pending_deletes"));
}

function get_scroll_parent(el) {
	for (let node = el.parentElement; node; node = node.parentElement) {
		const overflow = getComputedStyle(node).overflowY;
		if (/(auto|scroll)/.test(overflow) && node.scrollHeight > node.clientHeight) {
			return node;
		}
	}
	return document.scrollingElement;
}

frappe.ui.form.form_timeline_actions = {
	edit_comment(comment_wrapper, doc) {
		let editor = comment_wrapper.data("comment-editor");
		if (!editor) {
			editor = this.make_comment_editor(comment_wrapper, doc);
			comment_wrapper.data("comment-editor", editor);
		}
		this.start_comment_edit(editor);
	},

	make_comment_editor(comment_wrapper, doc) {
		let edit_wrapper = $(`<div class="comment-edit-box">`).hide();
		let edit_box = this.make_editable(edit_wrapper);
		let content_wrapper = comment_wrapper.find(".content");
		let more_actions_wrapper = comment_wrapper.find(".more-actions");

		let dismiss_button = frappe.ui
			.button({
				label: __("Cancel"),
				css_class: "action-btn",
				onclick: () => edit_button.toggle_edit_mode(),
			})
			.hide();

		edit_box.set_value(doc.content);

		edit_box.on_submit = (value) => {
			content_wrapper.empty();
			content_wrapper.append(value);
			edit_button.prop("disabled", true);
			edit_box.quill.enable(false);

			doc.content = value;
			this.update_comment(doc.name, value)
				.then(() => {
					edit_button.toggle_edit_mode();
					frappe.ui.toast({ message: __("Comment updated"), type: "success" });
					this.highlight_timeline_item("Comment", doc.name);
				})
				.finally(() => {
					edit_button.prop("disabled", false);
					edit_box.quill.enable(true);
				});
		};

		content_wrapper.after(edit_wrapper);

		const edit_button = frappe.ui
			.button({
				label: __("Save"),
				variant: "solid",
				css_class: "edit action-btn",
				onclick: () => edit_box.submit(),
			})
			.hide();

		const editor = {
			is_open: () => Boolean(edit_button.edit_mode),
			open: () => !edit_button.edit_mode && edit_button.toggle_edit_mode(),
			close: () => edit_button.edit_mode && edit_button.toggle_edit_mode(),
			has_changes: () =>
				edit_button.edit_mode && edit_button.initial_value !== edit_box.get_value(),
			focus: () => edit_box.quill?.focus(),
		};

		edit_button.toggle_edit_mode = () => {
			edit_button.edit_mode = !edit_button.edit_mode;
			if (edit_button.edit_mode) {
				edit_button.initial_value = edit_box.get_value();
			} else if (this.active_comment_edit === editor) {
				this.active_comment_edit = null;
			}
			edit_button.toggle(edit_button.edit_mode);
			more_actions_wrapper.toggle(!edit_button.edit_mode);
			dismiss_button.toggle(edit_button.edit_mode);
			edit_wrapper.toggle(edit_button.edit_mode);
			content_wrapper.toggle(!edit_button.edit_mode);
			comment_wrapper
				.find(".timeline-message-card")
				.toggleClass("timeline-message-card-editing", edit_button.edit_mode);
			if (edit_button.edit_mode) {
				const quill = edit_box.quill;
				setTimeout(() => {
					quill?.focus();
					quill?.setSelection(quill.getLength(), 0);
				});
			}
			if (!edit_button.edit_mode && this.refresh_pending && !this.active_comment_edit) {
				this.refresh();
			}
		};
		comment_wrapper.find(".custom-actions").append(dismiss_button, edit_button);
		return editor;
	},

	start_comment_edit(editor) {
		const current = this.active_comment_edit;
		const open = () => {
			// set first, so closing the other editor doesn't run a pending refresh
			this.active_comment_edit = editor;
			if (current !== editor) current?.close();
			editor.open();
		};
		if (!current || current === editor || !current.has_changes()) {
			return open();
		}
		frappe.confirm(__("Discard your unsaved changes to the other comment?"), open, () =>
			current.focus()
		);
	},

	delete_comment(comment_name) {
		this.pending_deletes = this.pending_deletes || {};
		if (this.pending_deletes[comment_name]) return;
		const toast = frappe.ui.toast({
			message: __("Comment deleted"),
			icon: "trash-2",
			icon_class: "timeline-toast-danger-icon",
			duration: 5000,
			action: { label: __("Undo"), onclick: () => this.undo_comment_delete(comment_name) },
		});
		const pending = { toast };
		const start_timer = () => {
			clearTimeout(pending.timer);
			pending.timer = setTimeout(() => {
				this.pending_deletes[comment_name] === pending &&
					this.finish_comment_delete(comment_name);
			}, 5000);
		};
		toast.$el.on("mouseenter focusin", () => clearTimeout(pending.timer));
		toast.$el.on("mouseleave focusout", start_timer);
		start_timer();
		this.pending_deletes[comment_name] = pending;
		track_pending_deletes(this);
		this.find_timeline_item("Comment", comment_name)?.classList.add("timeline-item-deleted");
		this.update_filter_empty_state();
	},

	finish_comment_delete(comment_name) {
		const pending = this.pending_deletes?.[comment_name];
		if (!pending) return;
		clearTimeout(pending.timer);
		pending.toast.dismiss();
		delete this.pending_deletes[comment_name];
		return frappe.db
			.delete_doc("Comment", comment_name)
			.then(() => frappe.utils.play_sound("delete"))
			.catch(() => this.render_timeline_items());
	},

	undo_comment_delete(comment_name) {
		const pending = this.pending_deletes?.[comment_name];
		if (!pending) return;
		clearTimeout(pending.timer);
		pending.toast.dismiss();
		delete this.pending_deletes[comment_name];
		const el = this.find_timeline_item("Comment", comment_name);
		el ? el.classList.remove("timeline-item-deleted") : this.render_timeline_items();
		this.update_filter_empty_state();
		this.highlight_timeline_item("Comment", comment_name);
	},

	send_pending_deletes() {
		// the page is going away: a request that outlives it, since a normal
		// call would be cancelled and the comment would come back
		Object.keys(this.pending_deletes || {}).forEach((name) => {
			clearTimeout(this.pending_deletes[name].timer);
			delete this.pending_deletes[name];
			fetch(`/api/v2/document/Comment/${encodeURIComponent(name)}/`, {
				method: "DELETE",
				keepalive: true,
				headers: { "X-Frappe-CSRF-Token": frappe.csrf_token },
			});
		});
	},

	flush_comment_deletes() {
		Object.keys(this.pending_deletes || {}).forEach((name) =>
			this.finish_comment_delete(name)
		);
	},

	update_comment_publicity(comment_name, publish) {
		let message;
		if (publish) {
			message = __(
				"Would you like to publish this comment? This means it will become visible to website/portal users."
			);
		} else {
			message = __(
				"Would you like to unpublish this comment? This means it will no longer be visible to website/portal users."
			);
		}

		frappe.confirm(message, () => {
			return frappe
				.xcall("frappe.desk.form.utils.update_comment_publicity", {
					name: comment_name,
					publish,
				})
				.then(() => {
					frappe.utils.play_sound("click");
				});
		});
	},

	compose_mail(communication_doc = null, reply_all = false) {
		const args = {
			doc: this.frm.doc,
			frm: this.frm,
			recipients:
				communication_doc && communication_doc.sender != frappe.session.user_email
					? communication_doc.sender
					: this.get_recipient(),
			is_a_reply: Boolean(communication_doc),
			title: communication_doc ? __("Reply") : null,
			last_email: communication_doc,
			subject: communication_doc && communication_doc.subject,
			reply_all: reply_all,
			sender: communication_doc?.sender,
		};

		const email_accounts = frappe.boot.email_accounts
			.filter((account) => {
				return (
					!["All Accounts", "Sent", "Spam", "Trash"].includes(account.email_account) &&
					account.enable_outgoing
				);
			})
			.map((e) => e.email_id);

		if (communication_doc && args.is_a_reply) {
			args.cc = "";
			if (
				email_accounts.includes(frappe.session.user_email) &&
				communication_doc.sender != frappe.session.user_email
			) {
				// add recipients to cc if replying sender is different from last email
				const recipients = communication_doc.recipients.split(",").map((r) => r.trim());
				args.cc =
					recipients.filter((r) => r != frappe.session.user_email).join(", ") + ", ";
			}
			if (reply_all) {
				// if reply_all then add cc and bcc as well.
				args.cc += cstr(communication_doc.cc);
				args.bcc = cstr(communication_doc.bcc);
			}
		}

		if (this.frm.doctype === "Communication") {
			args.message = "";
			args.last_email = this.frm.doc;
			args.recipients = this.frm.doc.sender;
			args.subject = this.frm.doc.subject;
		} else {
			const comment_value = frappe.markdown(this.frm.comment_box.get_value());
			args.message = strip_html(comment_value) ? comment_value : "";
		}

		new frappe.views.CommunicationComposer(args);
	},

	is_header_pinned() {
		const header = this.timeline_wrapper.find(".activity-title")[0];
		if (!header) return false;
		const sticky_top = parseFloat(getComputedStyle(header).top);
		return (
			header.getBoundingClientRect().top <= sticky_top + 1 &&
			this.timeline_wrapper[0].getBoundingClientRect().top < sticky_top
		);
	},

	keep_scroll_position(update) {
		const header = this.timeline_wrapper.find(".activity-title")[0];
		const pinned = this.is_header_pinned();
		const anchors = this.get_scroll_anchors(header);

		const list = this.timeline_items_wrapper;
		list.css("min-height", list.outerHeight());
		update();
		list.css("min-height", "");

		for (const anchor of anchors) {
			const el = this.find_timeline_item(anchor.doctype, anchor.name);
			if (el) {
				const moved = el.getBoundingClientRect().top - anchor.top;
				if (moved) get_scroll_parent(el).scrollTop += moved;
				return;
			}
		}
		if (pinned) {
			this.timeline_wrapper[0].scrollIntoView({ block: "start" });
		}
	},

	get_scroll_anchors(header) {
		const visible_from = header ? header.getBoundingClientRect().bottom : 0;
		const anchors = this.timeline_items_wrapper
			.children(".timeline-item[data-name]:not(.timeline-item-filtered)")
			.toArray()
			.filter((el) => {
				const rect = el.getBoundingClientRect();
				return rect.bottom > visible_from && rect.top < window.innerHeight;
			})
			.map((el) => ({
				doctype: el.dataset.doctype,
				name: el.dataset.name,
				top: el.getBoundingClientRect().top,
			}));
		const highlight = this.get_pending_highlight();
		const edited = highlight && anchors.find((a) => a.name === highlight.name);
		return edited ? [edited, ...anchors] : anchors;
	},

	set_activity_filter(category) {
		const pinned = this.is_header_pinned();
		this.active_filter = category;
		if (category === "changes" && !this.all_changes_link) this.add_all_changes_link();
		this.apply_activity_filters();
		if (pinned) this.timeline_wrapper[0].scrollIntoView({ block: "start" });
	},

	show_filter_empty_state() {
		this.filter_empty_state?.remove();
		const visible = this.timeline_items_wrapper.children(
			".timeline-item:not(.timeline-item-filtered):not(.timeline-item-deleted)"
		).length;
		if (visible) return;
		const title = {
			changes: __("No changes yet", null, "Form timeline"),
			attachments: __("No attachments yet", null, "Form timeline"),
			comments: __("No comments yet", null, "Form timeline"),
			emails: __("No emails yet", null, "Form timeline"),
		}[this.active_filter];
		this.filter_empty_state = frappe.ui
			.empty_state({
				icon: "inbox",
				title,
				actions: [{ label: __("Show all"), onclick: () => this.clear_activity_filters() }],
				css_class: "timeline-empty-state",
			})
			.insertAfter(this.timeline_items_wrapper);
	},

	open_others_card(el, event_type) {
		if ($(el).data("es-hover-card")) return;
		frappe.ui.hover_card(el, {
			content: () => this.get_others_list(JSON.parse(el.dataset.others)),
			side: "bottom",
			align: "start",
			open_delay: 300,
			css_class: "timeline-others-card",
		});
		const card = $(el).data("es-hover-card");
		$(el).on("click", () => card.open());
		// the card's own listeners missed the event that got us here
		if (event_type === "click") card.open();
		else setTimeout(() => el.matches(":hover, :focus") && card.open(), 300);
	},

	get_others_list(entries) {
		const list = $(`<div class="timeline-others-list"></div>`);
		entries.forEach(({ user, meta }) => {
			const name = frappe.utils.is_current_user(user)
				? __("You")
				: frappe.user_info(user).fullname || user;
			list.append(`<div class="timeline-others-row">
				${frappe.avatar(user, "avatar-xs")}
				<span class="timeline-others-name">${frappe.utils.escape_html(name)}</span>
				${meta ? `<span class="timeline-others-meta">${frappe.utils.escape_html(meta)}</span>` : ""}
			</div>`);
		});
		return list[0];
	},

	toggle_field_changes(el) {
		const toggle = $(el);
		const expanded = toggle.attr("aria-expanded") !== "true";
		toggle.attr("aria-expanded", expanded);
		if (toggle.hasClass("timeline-changes-toggle")) {
			toggle.find(".es-button__label").text(expanded ? __("Hide") : __("Show"));
			toggle.siblings(".timeline-changes").prop("hidden", !expanded);
		} else {
			toggle
				.find(".es-button__label")
				.text(toggle.attr(expanded ? "data-hide-label" : "data-show-label"));
			toggle.closest(".timeline-changes").toggleClass("show-all", expanded);
		}
	},

	toggle_message_clamp(button, content) {
		const top = button[0].getBoundingClientRect().top;
		const clamped = content.classList.toggle("timeline-content-clamped");
		button.find(".es-button__label").text(clamped ? __("Show more") : __("Show less"));
		button.attr("aria-expanded", !clamped);
		if (clamped) {
			const moved = button[0].getBoundingClientRect().top - top;
			if (moved) get_scroll_parent(button[0]).scrollTop += moved;
		}
	},

	async get_more_communication_timeline_contents() {
		let more_items = [];
		let start =
			this.doc_info.communications.length + this.doc_info.automated_messages.length - 1;
		let response = await frappe.call({
			method: "frappe.desk.form.load.get_communications",
			args: {
				doctype: this.doc_info.doctype,
				name: this.doc_info.name,
				start: start,
				limit: 21,
			},
			type: "QUERY",
		});
		if (response.message) {
			let email_communications = [];
			let automated_messages = [];
			response.message.forEach((message) => {
				if (message.communication_type == "Automated Message") {
					automated_messages.push(message);
				} else {
					email_communications.push(message);
				}
			});
			more_items = this.get_communication_timeline_contents(
				email_communications,
				automated_messages
			);
		}
		return more_items;
	},

	add_all_changes_link() {
		this.all_changes_link?.remove();
		const versions = this.doc_info?.versions || [];
		if (versions.length < 10) return;
		this.all_changes_link = $(`<div class="timeline-all-changes"></div>`)
			.append(
				frappe.ui.button({
					label: __("View all changes", null, "Form timeline"),
					icon_right: "arrow-up-right",
					variant: "subtle",
					onclick: () =>
						frappe.set_route("List", "Version", {
							ref_doctype: this.frm.doctype,
							docname: this.frm.docname,
						}),
				})
			)
			.insertAfter(this.timeline_items_wrapper)
			.toggle(this.active_filter === "changes");
	},

	focus_comment_box() {
		const box = this.comment_box_wrapper[0].getBoundingClientRect();
		const header = this.timeline_wrapper.find(".activity-title")[0];
		const visible_from = header ? header.getBoundingClientRect().bottom : 0;
		if (box.top < visible_from || box.bottom > window.innerHeight) {
			this.comment_box_wrapper[0].scrollIntoView({ block: "center" });
		}
		this.frm.comment_box.quill?.focus({ preventScroll: true });
	},

	create_event() {
		return new frappe.views.InteractionComposer({
			doc: this.frm.doc,
			frm: this.frm,
			recipients: this.get_recipient(),
			txt: frappe.markdown(this.frm.comment_box.get_value()),
		});
	},

	toggle_file_list(button) {
		const list = $(button).closest(".timeline-file-list").toggleClass("expanded");
		button.setAttribute("aria-expanded", list.hasClass("expanded"));
		this.fit_file_lists();
	},

	find_timeline_item(doctype, name) {
		return this.timeline_items_wrapper
			.children(".timeline-item:not(.timeline-item-filtered)")
			.toArray()
			.find((el) => el.dataset.doctype === doctype && el.dataset.name === name);
	},

	highlight_timeline_item(doctype, name) {
		this.pending_highlight = { doctype, name, until: Date.now() + 5000 };
		this.flash_timeline_item(doctype, name);
	},

	get_pending_highlight() {
		const highlight = this.pending_highlight;
		return highlight && highlight.until > Date.now() ? highlight : null;
	},

	flash_timeline_item(doctype, name) {
		const el = this.find_timeline_item(doctype, name);
		if (!el) return;
		el.classList.remove("timeline-item-highlight");
		void el.offsetWidth; // restart the animation
		el.classList.add("timeline-item-highlight");
	},

	flash_pending_highlight() {
		const highlight = this.get_pending_highlight();
		highlight && this.flash_timeline_item(highlight.doctype, highlight.name);
	},

	open_comment_box(focus) {
		this.setup_comment_box_actions();
		// after the menu that opened it hands focus back to its trigger
		if (focus) setTimeout(() => this.focus_comment_box());
	},

	setup_comment_box_actions() {
		if (this.comment_box_actions_ready) return;
		this.comment_box_actions_ready = true;

		const send = frappe.ui.button({
			icon: "send",
			variant: "ghost",
			tooltip: __("Send"),
			css_class: "timeline-comment-send",
			disabled: !this.has_comment_draft(),
			onclick: () => this.frm.comment_box.submit(),
		});
		this.comment_box_wrapper.find(".comment-input-container .frappe-control").append(send);
		this.frm.comment_box.quill?.on("text-change", () =>
			send.prop("disabled", !this.has_comment_draft())
		);

		// wait for focus to settle, e.g. inside the mention list
		this.comment_box_wrapper.on("focusout", () =>
			setTimeout(() => {
				const has_focus = this.comment_box_wrapper[0].contains(document.activeElement);
				has_focus || this.has_comment_draft() || this.toggle_comment_box(false);
			}, 200)
		);
	},

	add_message_more_button(content) {
		const button = frappe.ui.button({
			label: __("Show more"),
			icon_right: "chevron-down",
			css_class: "timeline-message-more",
			onclick: () => this.toggle_message_clamp(button, content),
			attrs: { "aria-expanded": "false" },
		});
		$(content).after(button);
	},

	fit_file_list_chips(lists) {
		lists.each((i, list) => {
			const chips = [...list.querySelectorAll(":scope > .timeline-file")];
			const more = list.querySelector(":scope > .timeline-file-more");
			chips.forEach((chip) => (chip.style.display = ""));
			if (list.classList.contains("expanded")) {
				more.textContent = __("Show less");
				more.style.display = "";
				return;
			}
			more.style.display = "none";
			// not displayed: nothing to measure yet
			if (!list.offsetParent || list.scrollWidth <= list.clientWidth) return;

			more.style.display = "";
			let hidden = 0;
			for (let n = chips.length - 1; n > 0 && list.scrollWidth > list.clientWidth; n--) {
				chips[n].style.display = "none";
				hidden++;
				more.textContent = __("+{0} more", [hidden]);
			}
		});
	},
};
