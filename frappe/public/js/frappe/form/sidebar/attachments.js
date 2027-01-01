// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt
const PREVIEW_EXTENSIONS = {
	markdown: ["md", "markdown"],
	text: ["txt", "log"],
	code: ["json", "js", "py", "html", "xml", "css", "yaml", "yml", "sql"],
	video: ["mp4", "webm", "mov", "m4v", "ogv"],
	audio: ["mp3", "m4a", "wav", "ogg", "aac", "flac"],
};
const TEXT_PREVIEW_TYPES = ["markdown", "text", "code"];
const TABLE_PREVIEW_TYPES = ["csv", "xlsx"];
// the rest download from a tab: nginx sends .md, .log and .py as octet-stream, and
// Chrome has no player for .mov or .flac
const TAB_EXTENSIONS = ["txt", "json", "js", "css", "mp4", "webm", "ogv", "mp3", "wav", "ogg"];

/**
 * How apps extend attachments. Every hook gets the same `file`:
 * `{ attachment, file_url, kind, frm }`, where kind is pdf, image, sheet, text, code,
 * video, audio, archive or other.
 *
 * Viewers draw the preview, by name: `can_view(file)` picks the files, and `mount(el, file)`
 * draws the file and its own header in `el`, which is removed when the preview closes. With
 * `keep_header: true` the preview keeps its own header (pager, Download, ⋯, close) and `el`
 * is only the area under it.
 * `mount` can return `{ on_escape, destroy }`: when `on_escape` returns true the preview stays
 * open, and `destroy` runs before the preview closes or shows another file.
 *
 * Actions add items to a file's menus: `{ label, icon, group, doctypes, condition(file),
 * action(file) }`. `doctypes` limits them to some DocTypes. A form script adds items for its
 * DocType with the `attachment_actions(frm, file)` event, which returns a list of the same.
 */
frappe.provide("frappe.ui.form.attachment_viewers");
frappe.ui.form.attachment_actions = frappe.ui.form.attachment_actions || [];

frappe.ui.form.Attachments = class Attachments {
	constructor(opts) {
		$.extend(this, opts);

		this.attachments_page_length = 10; // show n attachments initially
		this.show_all_attachments = false;
		this.max_table_preview_size = 5 * 1024 * 1024;
		this.max_text_preview_size = 1024 * 1024;

		this.make();
	}
	make() {
		var me = this;
		this.parent.find(".add-attachment-btn").click(function () {
			me.new_attachment();
		});

		this.parent.find(".explore-link").click(() => {
			if (!this.frm.attachments.get_attachments()?.length) return;
			frappe.open_in_new_tab = true;
			frappe.set_route("List", "File", {
				attached_to_doctype: this.frm.doctype,
				attached_to_name: this.frm.docname,
			});
		});

		this.add_attachment_wrapper = this.parent.find(".attachments-actions");
		this.attachments_label = this.parent.find(".explore-link");
		this.parent.one("pointerenter focusin", () => Attachments.prefetch_preview());
		this.setup_preview_area();
	}

	/** Fetched into the cache before the first click, so opening a file does not wait. */
	static prefetch_preview() {
		if (Attachments.preview_prefetched) return;
		Attachments.preview_prefetched = true;
		$("<link>", {
			rel: "prefetch",
			as: "script",
			href: frappe.assets.bundled_asset("attachment_preview.bundle.js"),
		}).appendTo("head");
	}
	max_reached(raise_exception = false) {
		const attachment_count = this.get_attachment_count();
		const attachment_limit = this.frm.meta.max_attachments;
		if (attachment_limit && attachment_count >= attachment_limit) {
			if (raise_exception) {
				frappe.throw({
					title: __("Attachment Limit Reached"),
					message: __("Maximum attachment limit of {0} has been reached.", [
						cstr(attachment_limit).bold(),
					]),
				});
			}
			return true;
		}
		return false;
	}
	refresh() {
		if (this.frm.doc.__islocal) {
			this.parent.toggle(false);
			this.notify_change();
			return;
		}
		this.parent.toggle(true);
		this.parent.find(".attachment-row").remove();

		var max_reached = this.max_reached();
		this.add_attachment_wrapper
			.find(".add-attachment-btn")
			.toggle(!max_reached && this.frm.has_perm("write"));

		// add attachment objects
		var attachments = this.get_attachments();
		this.render_attachments(attachments);
		this.mark_active_row();
		this.setup_show_all_button(attachments);
		this.notify_change();
	}

	notify_change() {
		$(this.frm.wrapper).trigger("attachments_change");
	}

	setup_show_all_button(attachments) {
		// show button if there is more to show and user has not clicked on "Show All"
		let is_slicable = attachments.length > this.attachments_page_length;
		let show = !this.show_all_attachments && is_slicable;

		let show_all_btn = this.parent.find(".show-all-btn");
		if (!show) {
			show_all_btn.addClass("hidden");
			return;
		}

		show_all_btn.removeClass("hidden");
		show_all_btn.click(() => {
			show_all_btn.addClass("hidden");
			this.show_all_attachments = true;
			this.refresh();
		});
	}

	get_attachments() {
		return this.frm.get_docinfo()?.attachments || [];
	}

	get_attachment_count() {
		return this.get_attachments().filter((attachment) => !attachment.is_stored_print).length;
	}

	render_attachments(attachments) {
		let attachments_to_render = attachments;

		let is_slicable = attachments.length > this.attachments_page_length;
		if (!this.show_all_attachments && is_slicable) {
			// render last n attachments as they are at the top
			let start = attachments.length - this.attachments_page_length;
			attachments_to_render = attachments.slice(start, attachments.length);
		}

		attachments_to_render
			.uniqBy((attachment) => attachment.file_name)
			.forEach((attachment) => this.add_attachment(attachment));

		this.attachments_label.toggleClass("has-attachments", attachments.length > 0);
	}

	add_attachment(attachment) {
		const file_url = this.get_file_url(attachment);
		const file_name = attachment.file_name || file_url;
		const escaped_name = frappe.utils.escape_html(file_name);

		const $attachment_row = $(`<div class="attachment-row"
			data-file-url="${frappe.utils.escape_html(file_url)}"
		>
			<a href="${frappe.utils.escape_html(file_url)}" target="_blank" title="${escaped_name}"
				class="attachment-file-label flex-1 min-w-0 focus-outline-default"
			>
				${this.get_file_icon_html(attachment, file_url)}
				<span class="ellipsis">${escaped_name}</span>
				${attachment.is_private ? this.get_lock_icon_html() : ""}
			</a>
			<span class="attachment-row-actions"></span>
		</div>`).insertAfter(this.add_attachment_wrapper);

		const $actions = $attachment_row.find(".attachment-row-actions");
		this.make_more_menu(() => this.get_attachment_menu(attachment), file_name, "xs").appendTo(
			$actions
		);

		if (this.can_delete_attachment()) {
			frappe.ui
				.button({
					icon: "x",
					variant: "ghost",
					size: "xs",
					title: __("Remove {0}", [file_name]),
					onclick: () => this.confirm_remove_attachment(attachment),
				})
				.appendTo($actions);
		}

		$attachment_row.find(".attachment-file-label").on("click", (event) => {
			if (!this.opens_in_preview(event, file_url)) return;
			event.preventDefault();
			this.show_attachment_preview(attachment, file_url);
		});
	}

	mark_active_row() {
		const open_url = this.is_preview_open() && this.open_file_url();
		this.get_rows().each((i, row) => {
			row.classList.toggle("active", Boolean(open_url) && row.dataset.fileUrl === open_url);
		});
	}

	static unbind_preview_keys() {
		document.removeEventListener("keydown", Attachments.on_preview_key, true);
	}

	setup_preview_area() {
		if (this.attachment_preview) {
			return;
		}

		// The pane sits beside the form, outside the sidebar, because render_form()
		// builds the sidebar again on every refresh — and moving an iframe in the DOM
		// makes it reload the file it is showing. So the pane outlives the sidebar,
		// and each new Attachments takes over the one already there.
		const layout = this.frm.page.wrapper.find(".layout-main").first();
		this.attachment_preview = layout.children(".attachment-preview");
		// stops audio, video and app viewers when the user leaves the form
		this.frm.page.wrapper
			.off("hide.attachment_preview")
			.on("hide.attachment_preview", () => this.hide_attachment_preview());

		if (!this.attachment_preview.length) {
			this.attachment_preview = $(`<div class="attachment-preview hidden"></div>`).appendTo(
				layout
			);
		} else if (this.attachment_preview.attr("data-docname") !== this.frm.docname) {
			// left open on the document that was in this form before this one
			this.hide_attachment_preview();
		} else if (this.is_preview_open()) {
			this.take_over_preview();
		}
	}

	get_preview_type(attachment, file_url) {
		if (!this.is_local_file(file_url)) {
			return "unsupported";
		}

		let file_type = (attachment.file_type || "").toLowerCase();
		let image_extensions = ["jpg", "jpeg", "png", "gif", "webp", "svg", "avif", "bmp", "ico"];
		let extension = this.get_extension(attachment, file_url);

		if (file_type.includes("pdf") || extension === "pdf") {
			return "pdf";
		}

		if (TABLE_PREVIEW_TYPES.includes(extension)) {
			return extension;
		}

		if (
			file_type.includes("image") ||
			image_extensions.includes(file_type) ||
			image_extensions.includes(extension)
		) {
			return "image";
		}

		return (
			Object.keys(PREVIEW_EXTENSIONS).find((type) =>
				PREVIEW_EXTENSIONS[type].includes(extension)
			) || "unsupported"
		);
	}

	/** Kept on the pane, which a new Attachments takes over after each form refresh. */
	next_preview_request() {
		this.attachment_preview.data("preview_abort")?.abort();
		this.attachment_preview.data("preview_abort", new AbortController());
		const id = (this.attachment_preview.data("request_id") || 0) + 1;
		this.attachment_preview.data("request_id", id);
		return id;
	}

	hide_attachment_preview() {
		this.destroy_preview_viewer();
		this.attachment_preview?.data("pdf_width_observer")?.disconnect();
		this.attachment_preview?.removeData("pdf_width_observer");
		this.attachment_preview?.addClass("hidden").empty();
		this.frm.page.wrapper.removeClass("attachment-preview-open");
		this.mark_active_row();
		this.next_preview_request();
		Attachments.unbind_preview_keys();
		if (this.is_resizing_attachment_preview) {
			this.is_resizing_attachment_preview = false;
			this.frm.page.wrapper.removeClass("attachment-preview-resizing");
			$(document).off(".attachment_preview_resize");
		}
	}

	destroy_preview_viewer() {
		this.attachment_preview?.data("viewer")?.destroy?.();
		this.attachment_preview?.removeData("viewer");
	}

	can_delete_attachment() {
		if (this.frm.meta.protect_attached_files) {
			switch (this.frm.doc.docstatus) {
				case 0:
					return this.frm.has_perm("write");
				case 2:
					return this.frm.has_perm("write") && this.frm.has_perm("delete");
				default:
					return false;
			}
		}

		return this.frm.has_perm("write");
	}

	get_file_url(attachment) {
		var file_url = attachment.file_url;
		if (!file_url) {
			if (attachment.file_name.indexOf("files/") === 0) {
				file_url = "/" + attachment.file_name;
			} else {
				file_url = "/files/" + attachment.file_name;
			}
		}

		const is_web_url = /^(https?:)?\/\//i.test(file_url);

		file_url = encodeURI(file_url);

		// hash is not escaped, https://developer.mozilla.org/en-US/docs/Web/JavaScript/Reference/Global_Objects/encodeURI
		// only encode hash if it's a local file path, not a web URL
		if (!is_web_url) {
			file_url = file_url.replace(/#/g, "%23");
		}

		return file_url;
	}

	get_rows() {
		return (this.frm.attachments || this).parent.find(".attachment-row");
	}

	preview_body() {
		return this.attachment_preview.find(".attachment-preview-body");
	}

	open_file_url() {
		return this.attachment_preview.attr("data-file-url");
	}

	get_lock_icon_html() {
		const lock = $(frappe.utils.icon("lock", "xs", "", "", "attachment-lock"))[0];
		lock.setAttribute("role", "img");
		lock.setAttribute("aria-label", __("Private"));
		return lock.outerHTML;
	}

	/** A plain click on this site's file; other clicks keep the link's own behaviour. */
	opens_in_preview(event, file_url) {
		const plain =
			!event.metaKey &&
			!event.ctrlKey &&
			!event.shiftKey &&
			!event.altKey &&
			event.button === 0;
		return plain && this.is_local_file(file_url);
	}

	is_local_file(file_url) {
		try {
			return new URL(file_url, window.location.origin).origin === window.location.origin;
		} catch {
			return false;
		}
	}

	find_attachment_by_url(file_url) {
		const decode = (url) => {
			try {
				return decodeURI(url).replace(/%23/g, "#");
			} catch {
				return url;
			}
		};
		const key = decode(file_url);
		return this.get_attachments().find((a) => decode(this.get_file_url(a)) === key);
	}

	get_file_id_from_file_url(file_url) {
		var fid;
		$.each(this.get_attachments(), function (i, attachment) {
			if (attachment.file_url === file_url) {
				fid = attachment.name;
				return false;
			}
		});
		return fid;
	}
	get_extension(attachment, file_url) {
		const name = (attachment.file_name || file_url || "").split("?")[0].toLowerCase();
		return name.includes(".") ? name.split(".").pop() : "";
	}

	get_file_kind(attachment, file_url = this.get_file_url(attachment)) {
		const preview_type = this.get_preview_type(attachment, file_url);
		if (TABLE_PREVIEW_TYPES.includes(preview_type)) return "sheet";
		if (preview_type === "markdown") return "text";
		if (preview_type !== "unsupported") return preview_type;

		const extension = this.get_extension(attachment, file_url);
		if (["xls", "ods"].includes(extension)) return "sheet";
		if (extension === "zip") return "archive";
		return "other";
	}

	get_file_icon(attachment, file_url) {
		return (
			{
				pdf: "file-text",
				image: "image",
				sheet: "sheet",
				text: "file-type",
				code: "file-code",
				video: "film",
				audio: "audio-lines",
				archive: "file-archive",
			}[this.get_file_kind(attachment, file_url)] || "file"
		);
	}

	get_file_icon_html(attachment, file_url) {
		return frappe.utils.icon(
			this.get_file_icon(attachment, file_url),
			"sm",
			"",
			"",
			"attachment-file-icon"
		);
	}

	get_attachment_menu(attachment) {
		const o = this.get_file_options(attachment);
		return this.get_menu(attachment, o, [o.open, o.download, o.copy]);
	}

	/** The preview's ⋯ menu: what its header doesn't already show. */
	get_preview_menu(attachment, file_url) {
		const o = this.get_file_options(attachment, file_url);
		// a file the Attach field links to need not be in the list, so it has no File name
		if (!attachment.name) {
			return [{ group: __("File"), hide_label: true, options: [o.copy] }];
		}
		return [
			...this.get_menu(attachment, o, [o.copy]),
			{ group: __("Delete"), hide_label: true, options: [o.delete] },
		];
	}

	get_menu(attachment, o, first) {
		return [
			{
				group: __("File"),
				hide_label: true,
				options: [
					...first,
					...this.get_type_actions(attachment),
					o.attach,
					o.rename,
					o.privacy,
					o.record,
				],
			},
			...this.get_app_action_groups(attachment),
		];
	}

	make_more_menu(options, title, size) {
		return new frappe.ui.Dropdown({
			button: { icon: "ellipsis", variant: "ghost", size, title: __("More") },
			options,
			align: "end",
			sheet_on_mobile: true,
			sheet_title: () => title,
		}).$trigger;
	}

	get_hook_file(attachment, file_url = this.get_file_url(attachment)) {
		return {
			attachment,
			file_url,
			kind: this.get_file_kind(attachment, file_url),
			frm: this.frm,
		};
	}

	get_app_action_groups(attachment) {
		const file = this.get_hook_file(attachment);
		const from_apps = frappe.ui.form.attachment_actions.filter(
			(item) => !item.doctypes || item.doctypes.includes(this.frm.doctype)
		);
		const from_form = this.frm.script_manager
			.get_handlers("attachment_actions", this.frm.doctype)
			.new_style.flatMap((handler) => handler(this.frm, file) || []);

		const groups = [];
		for (const item of [...from_apps, ...from_form]) {
			if (item.condition && !item.condition(file)) continue;
			const label = item.group || "";
			let group = groups.find((g) => g.group === label);
			if (!group) {
				group = { group: label, hide_label: !label, options: [] };
				groups.push(group);
			}
			group.options.push({
				label: item.label,
				icon: item.icon,
				onclick: () => item.action(file),
			});
		}
		return groups;
	}

	/** One action per file type, where it is a real job. PDF Print is a header button. */
	get_type_actions(attachment) {
		if (!attachment.name) return [];
		const kind = this.get_file_kind(attachment);
		const image_field = this.frm.fields_dict[this.frm.meta.image_field];
		const { docstatus } = this.frm.doc;
		if (
			kind === "image" &&
			image_field &&
			!image_field.df.read_only &&
			(docstatus === 0 || (docstatus === 1 && image_field.df.allow_on_submit)) &&
			this.frm.get_perm(0, "write")
		) {
			return [
				{
					label: __("Set as {0} image", [__(this.frm.doctype)]),
					icon: "image-up",
					onclick: () => this.set_as_record_image(attachment),
				},
			];
		}
		if (kind === "archive" && this.can_delete_attachment()) {
			return [
				{
					label: __("Unzip here"),
					icon: "folder-open",
					onclick: () => this.unzip_attachment(attachment),
				},
			];
		}
		return [];
	}

	async set_as_record_image(attachment) {
		// other unsaved edits are left for the user to save
		const had_edits = this.frm.is_dirty();
		await this.frm.set_value(this.frm.meta.image_field, attachment.file_url);
		if (!had_edits && !this.frm.is_new() && this.frm.is_dirty()) {
			this.frm.save(this.frm.doc.docstatus == 1 ? "Update" : "Save");
		}
	}

	unzip_attachment(attachment) {
		frappe.dom.freeze(
			__("Unzipping {0}...", [frappe.utils.escape_html(attachment.file_name)])
		);
		return frappe
			.xcall("frappe.core.api.file.unzip_file", { name: attachment.name })
			.then((files) => {
				frappe.show_alert({
					message: __("Added {0} files from {1}", [
						files.length,
						frappe.utils.escape_html(attachment.file_name),
					]),
					indicator: "green",
				});
				if (this.is_previewing(this.get_file_url(attachment))) {
					this.hide_attachment_preview();
				}
				this.frm.sidebar.reload_docinfo();
			})
			.finally(() => frappe.dom.unfreeze());
	}

	is_preview_open() {
		return (
			!this.attachment_preview?.hasClass("hidden") &&
			this.attachment_preview?.attr("data-docname") === this.frm.docname
		);
	}

	is_previewing(file_url) {
		return this.is_preview_open() && this.open_file_url() === file_url;
	}

	/** Whether the file opens in a tab; Open on a CSV or a Word file only downloads it. */
	opens_in_tab(attachment, file_url) {
		if (!this.is_local_file(file_url)) return true;
		const type = this.get_preview_type(attachment, file_url);
		if (type === "pdf") return navigator.pdfViewerEnabled !== false;
		const extension = this.get_extension(attachment, file_url);
		// FORCE_DOWNLOAD_EXTENSIONS in frappe/utils/response.py
		if (type === "image") return extension !== "svg";
		return TAB_EXTENSIONS.includes(extension);
	}

	get_file_options(attachment, file_url = this.get_file_url(attachment)) {
		const can_write = this.frm.has_perm("write");
		return {
			open: {
				label: __("Open in new tab"),
				icon: "arrow-up-right",
				href: file_url,
				target: "_blank",
				condition: () => this.opens_in_tab(attachment, file_url),
			},
			download: {
				label: __("Download"),
				icon: "download",
				onclick: () => this.download_attachment(attachment, file_url),
			},
			copy: {
				label: __("Copy link"),
				icon: "link",
				onclick: () =>
					frappe.utils.copy_to_clipboard(frappe.urllib.get_full_url(file_url)),
			},
			attach: {
				label: __("Attach to another record..."),
				icon: "paperclip",
				condition: () => !this.frm.is_new(),
				onclick: () => this.attach_to_another_record(attachment),
			},
			rename: {
				label: __("Rename..."),
				icon: "pencil",
				condition: () => can_write,
				onclick: () => this.rename_attachment(attachment),
			},
			privacy: {
				label: attachment.is_private ? __("Make public") : __("Make private"),
				icon: attachment.is_private ? "lock-open" : "lock",
				condition: () => can_write && (!attachment.is_private || this.can_make_public()),
				onclick: () => this.set_attachment_private(attachment, !attachment.is_private),
			},
			record: {
				label: __("Open file record"),
				icon: "info",
				href: attachment.name && frappe.utils.get_form_link("File", attachment.name),
				condition: () => Boolean(attachment.name) && frappe.model.can_read("File"),
			},
			delete: {
				label: __("Delete"),
				icon: "trash-2",
				theme: "red",
				condition: () => this.can_delete_attachment(),
				onclick: () => this.confirm_remove_attachment(attachment),
			},
		};
	}

	attach_to_another_record(attachment) {
		const doctype = __(this.frm.doctype);
		const linked = this.get_linked_records();
		const can_move = this.can_delete_attachment();
		const submit = (values) => this.copy_attachment_to(attachment, values, dialog);

		const dialog = new frappe.ui.Dialog({
			title: __("Attach to another record"),
			fields: [
				{
					fieldname: "file",
					fieldtype: "HTML",
					options: `<div class="attachment-row attachment-dialog-file">
						${this.get_file_icon_html(attachment)}
						<span class="ellipsis">${frappe.utils.escape_html(attachment.file_name)}</span>
					</div>`,
				},
				{
					fieldname: "linked",
					fieldtype: "Select",
					label: __("Linked to this {0}", [doctype]),
					hidden: !linked.length,
					options: [
						{ label: "", value: "" },
						...linked.map((record, i) => ({
							label: frappe.utils.escape_html(
								`${__(record.doctype)}: ${this.get_record_title(record)}`
							),
							value: String(i),
						})),
					],
					onchange: () => {
						const record = linked[dialog.get_value("linked")];
						if (!record) return;
						dialog.set_value("reference_doctype", record.doctype);
						dialog.set_value("reference_name", record.name);
					},
				},
				{
					fieldname: "reference_doctype",
					fieldtype: "Link",
					options: "DocType",
					label: __("Document Type"),
					reqd: 1,
					get_query: () => ({ filters: { istable: 0, issingle: 0 } }),
				},
				{
					fieldname: "reference_name",
					fieldtype: "Dynamic Link",
					options: "reference_doctype",
					label: __("Document"),
					reqd: 1,
				},
				{
					fieldname: "keep",
					fieldtype: "Check",
					label: __("Keep it on this {0} too", [doctype]),
					default: 1,
					hidden: !can_move,
					onchange: () =>
						dialog.set_primary_action(
							dialog.get_value("keep") ? __("Attach") : __("Move"),
							submit
						),
				},
			],
			primary_action_label: __("Attach"),
			primary_action: submit,
			sheet_on_mobile: true,
		});
		dialog.show();
	}

	get_linked_records() {
		const { internal_links = {}, internal_and_external_links = {} } =
			this.frm.meta.__dashboard || {};
		const records = [];
		const add = (doctype, name) => {
			if (!doctype || !name || !frappe.model.can_write(doctype)) return;
			if (doctype === this.frm.doctype && name === this.frm.docname) return;
			if (records.some((r) => r.doctype === doctype && r.name === name)) return;
			records.push({ doctype, name });
		};

		for (const [doctype, link] of Object.entries({
			...internal_links,
			...internal_and_external_links,
		})) {
			if (Array.isArray(link)) {
				const [table, fieldname] = link;
				(this.frm.doc[table] || []).forEach((row) => add(doctype, row[fieldname]));
			} else {
				add(doctype, this.frm.doc[link]);
			}
		}
		for (const df of this.frm.meta.fields) {
			if (df.fieldtype === "Dynamic Link") {
				add(this.frm.doc[df.options], this.frm.doc[df.fieldname]);
			}
		}
		return records.slice(0, 10);
	}

	get_record_title({ doctype, name }) {
		return frappe.utils.get_link_title(doctype, name) || name;
	}

	async copy_attachment_to(attachment, values, dialog) {
		const { reference_doctype: doctype, reference_name: docname, keep } = values;
		if (doctype === this.frm.doctype && docname === this.frm.docname) {
			frappe.msgprint(__("This file is already attached here."));
			return;
		}

		await frappe.xcall("frappe.handler.upload_file", {
			library_file_name: attachment.name,
			doctype,
			docname,
		});
		dialog.hide();

		const link = frappe.utils.get_form_link(
			doctype,
			docname,
			true,
			frappe.utils.escape_html(this.get_record_title({ doctype, name: docname }))
		);
		if (keep) {
			frappe.show_alert({ message: __("Also attached to {0}", [link]), indicator: "green" });
			return;
		}
		this.remove_attachment(attachment.name, () =>
			frappe.show_alert({ message: __("Moved to {0}", [link]), indicator: "green" })
		);
	}

	can_make_public() {
		return !this.frm.meta.force_private_attachments && frappe.utils.can_upload_public_files();
	}

	download_attachment(attachment, file_url = this.get_file_url(attachment)) {
		const link = document.createElement("a");
		link.href = file_url;
		link.download = attachment.file_name || "";
		// browsers ignore `download` for another site's file and open it instead
		link.target = "_blank";
		link.rel = "noopener noreferrer";
		link.click();
	}

	rename_attachment(attachment) {
		const dialog = new frappe.ui.Dialog({
			title: __("Rename File"),
			fields: [
				{
					fieldname: "file_name",
					fieldtype: "Data",
					label: __("File Name"),
					default: attachment.file_name,
					reqd: 1,
				},
			],
			primary_action_label: __("Rename"),
			// on an error the server's message shows and the typed name stays
			primary_action: ({ file_name }) =>
				this.update_file(attachment, {
					file_name: this.keep_extension(file_name.trim(), attachment.file_name),
				}).then(
					() => dialog.hide(),
					() => {}
				),
			sheet_on_mobile: true,
		});
		dialog.show();
	}

	/** The name field stops at 140 characters, which can cut a long name's extension. */
	keep_extension(file_name, old_name) {
		const extension = old_name.includes(".") ? "." + old_name.split(".").pop() : "";
		const cut = file_name.length >= 140;
		if (!extension || (file_name.includes(".") && !cut)) return file_name;
		if (file_name.toLowerCase().endsWith(extension.toLowerCase())) return file_name;
		return file_name.slice(0, 140 - extension.length) + extension;
	}

	set_attachment_private(attachment, is_private) {
		return this.update_file(attachment, { is_private: is_private ? 1 : 0 });
	}

	update_file(attachment, values) {
		return frappe.db.set_value("File", attachment.name, values).then(() => {
			const was_open = this.is_previewing(this.get_file_url(attachment));
			this.frm.sidebar.reload_docinfo(() => {
				const updated = this.get_attachments().find((a) => a.name === attachment.name);
				if (was_open && updated && this.is_preview_open()) {
					this.show_attachment_preview(updated, this.get_file_url(updated), true);
				}
			});
		});
	}

	confirm_remove_attachment(attachment) {
		const same_name = this.get_attachments().filter(
			(a) => a.file_name === attachment.file_name
		);
		this.confirm_remove(same_name.map((a) => a.name));
	}

	confirm_remove(fileids) {
		frappe.confirm(__("Are you sure you want to delete the attachment?"), () =>
			fileids.forEach((fileid) => this.remove_attachment(fileid))
		);
	}
	remove_attachment_by_filename(filename, callback) {
		this.remove_attachment(this.get_file_id_from_file_url(filename), callback);
	}
	remove_attachment(fileid, callback) {
		if (!fileid) {
			if (callback) callback();
			return;
		}

		var me = this;
		const removed = this.get_attachments().find((attachment) => attachment.name === fileid);
		return frappe.call({
			method: "frappe.desk.form.utils.remove_attach",
			type: "DELETE",
			args: {
				fid: fileid,
				dt: me.frm.doctype,
				dn: me.frm.docname,
			},
			callback: function (r, rt) {
				if (r.exc) {
					if (!r._server_messages) frappe.msgprint(__("There were errors"));
					return;
				}
				if (removed && me.is_previewing(me.get_file_url(removed))) {
					me.hide_attachment_preview();
				}
				me.remove_fileid(fileid);
				me.frm.sidebar.reload_docinfo();
				if (callback) callback();
			},
		});
	}
	/** `options` go to the FileUploader: a `wrapper` shows it there instead of in a dialog. */
	new_attachment(fieldname, options = {}) {
		if (this.dialog) {
			// remove upload dialog
			this.dialog.$wrapper.remove();
		}

		const restrictions = {};
		if (this.frm.meta.max_attachments) {
			restrictions.max_number_of_files =
				this.frm.meta.max_attachments - this.get_attachment_count();
		}

		return new frappe.ui.FileUploader({
			doctype: this.frm.doctype,
			docname: this.frm.docname,
			fieldname,
			frm: this.frm,
			folder: "Home/Attachments",
			make_attachments_public:
				fieldname && this.frm.get_docfield(fieldname)?.make_attachment_public
					? 1
					: this.frm.meta.make_attachments_public,
			on_success: (file_doc) => {
				this.attachment_uploaded(file_doc);
			},
			restrictions,
			...options,
		});
	}
	get_args() {
		return {
			from_form: 1,
			doctype: this.frm.doctype,
			docname: this.frm.docname,
		};
	}
	attachment_uploaded(attachment) {
		this.dialog && this.dialog.hide();
		this.update_attachment(attachment);
		this.frm.sidebar.reload_docinfo();

		if (this.fieldname) {
			this.frm.set_value(this.fieldname, attachment.file_url);
		}
	}
	update_attachment(attachment) {
		if (attachment.name) {
			this.add_to_attachments(attachment);
			this.refresh();
		}
	}
	add_to_attachments(attachment) {
		var form_attachments = this.get_attachments();
		for (var i in form_attachments) {
			// prevent duplicate
			if (form_attachments[i]["name"] === attachment.name) return;
		}
		form_attachments.push(attachment);
	}
	remove_fileid(fileid) {
		var attachments = this.get_attachments();
		var new_attachments = [];
		$.each(attachments, function (i, attachment) {
			if (attachment.name != fileid) {
				new_attachments.push(attachment);
			}
		});
		this.frm.get_docinfo().attachments = new_attachments;
		this.refresh();
	}
};

Object.assign(frappe.ui.form.Attachments, { TEXT_PREVIEW_TYPES, TABLE_PREVIEW_TYPES });

// The preview loads on first use; attachment_preview.bundle.js replaces these with the real ones.
for (const name of ["show_attachment_preview", "get_csv_preview_rows", "get_xlsx_preview_rows"]) {
	const load = async function (...args) {
		const docname = this.frm.docname;
		await frappe.require("attachment_preview.bundle.js");
		if (this[name] === load) {
			// a deploy since the page loaded removes the bundle it knows
			frappe.show_alert({
				message: __("The preview could not load. Reload the page and try again."),
				indicator: "red",
			});
			throw new Error(`attachment preview did not load ${name}`);
		}
		// the form can show another document by the time the bundle arrives
		if (name === "show_attachment_preview" && this.frm.docname !== docname) return;
		return this[name](...args);
	};
	frappe.ui.form.Attachments.prototype[name] = load;
}
