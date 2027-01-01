// Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
// MIT License. See license.txt
import { has_chrome_pdf_viewer, paint_pdf_backdrop, watch_chrome_pdf } from "./chrome_pdf_viewer";
import ImageZoom, { ghost_button } from "./image_zoom";

const Attachments = frappe.ui.form.Attachments;
const { TABLE_PREVIEW_TYPES } = Attachments;
const TEXT_PREVIEW_TYPES = ["markdown", "text", "code"];
// percent of the form's width; the form keeps at least 40%
const PREVIEW_WIDTH = { default: 40, min: 25, max: 60 };

// iOS draws a PDF in an iframe as one picture of page 1, and prints only that page
const has_ios_pdf_viewer = () =>
	!has_chrome_pdf_viewer() &&
	navigator.maxTouchPoints > 1 &&
	/iPhone|iPad|Macintosh/.test(navigator.userAgent);

const is_on_screen = (element) => {
	const rect = element.getBoundingClientRect();
	return rect.width > 0 && rect.right > 0 && rect.left < window.innerWidth;
};

// keeps the spaces inside strings
const strip_json_spaces = (json) => json.replace(/("(?:[^"\\]|\\.)*")|\s+/g, "$1");
// a longer code file makes every change of the pane's width slow
const MAX_CODE_LINES = 5000;
const PREVIEW_KEYS = ["Escape", "ArrowLeft", "ArrowRight", "+", "=", "-", "0"];
const DOCUMENT_CLASS = "attachment-preview-document flex flex-col w-full m-0 bg-surface-base";
const TOOLBAR_CLASS = "attachment-preview-toolbar flex items-center justify-end gap-2 py-1.5 px-3";

/** The file preview beside the form; the form's Attachments gets these methods on first use. */
class AttachmentPreview {
	render_preview_actions(attachment, file_url, preview_type) {
		const $actions = this.attachment_preview.find(".attachment-preview-actions");
		const { files, index } = this.get_preview_position(file_url);
		const o = this.get_file_options(attachment, file_url);

		// buttons that come and go sit before the pager, so the pager never moves
		if (preview_type === "pdf" && !has_ios_pdf_viewer()) {
			$actions.append(
				ghost_button(
					"printer",
					__("Print"),
					"attachment-preview-print attachment-preview-print-pending",
					() => this.print_preview()
				)
			);
		}

		if (o.open.condition()) {
			$actions.append(
				ghost_button(o.open.icon, o.open.label, "attachment-preview-open", null, {
					href: o.open.href,
					attrs: { target: "_blank", rel: "noopener noreferrer" },
				})
			);
		}

		if (index !== -1) {
			$(`<span class="attachment-preview-pager flex items-center"></span>`)
				.append(
					ghost_button(
						"chevron-left",
						__("Previous file"),
						"attachment-preview-prev",
						() => this.move_preview(-1)
					),
					`<span class="attachment-preview-count px-1.5 text-center text-ink-gray-6">${__(
						"{0}/{1}",
						[index + 1, files.length]
					)}</span>`,
					ghost_button("chevron-right", __("Next file"), "attachment-preview-next", () =>
						this.move_preview(1)
					)
				)
				.appendTo($actions);
		}
		const position = index !== -1 ? __("{0} of {1}", [index + 1, files.length]) : "";
		this.attachment_preview.find(".attachment-preview-position").text(position);

		$actions.append(
			ghost_button(
				o.download.icon,
				o.download.label,
				"attachment-preview-download",
				o.download.onclick
			),
			this.make_more_menu(
				() => this.get_file_menu(attachment, file_url, true),
				attachment.file_name || file_url
			).addClass("attachment-preview-more")
		);
	}

	/** The open file's place among the others; index is -1 when there is no other. */
	get_preview_position(file_url) {
		const files = this.get_attachments()
			.uniqBy((attachment) => attachment.file_name)
			.filter((attachment) => this.is_local_file(this.get_file_url(attachment)))
			.reverse();
		const index = files.findIndex((file) => this.get_file_url(file) === file_url);
		return { files, index: files.length > 1 ? index : -1 };
	}

	move_preview(step) {
		const { files, index } = this.get_preview_position(this.open_file_url());
		if (index === -1) return;
		const next = files[(index + step + files.length) % files.length];
		this.show_attachment_preview(next, this.get_file_url(next));
	}

	/** In the capture phase, so a dialog, menu or grid row is still open when Escape is read. */
	bind_preview_keys() {
		Attachments.unbind_preview_keys();
		Attachments.on_preview_key = (event) => {
			if (!document.body.contains(this.attachment_preview[0])) {
				return Attachments.unbind_preview_keys();
			}
			if (!PREVIEW_KEYS.includes(event.key)) return;
			if (!this.frm.page.wrapper.is(":visible") || this.is_busy_elsewhere(event)) return;
			const viewer = this.attachment_preview.data("viewer");
			if (this.preview_body().data("image_zoom")?.on_key(event)) {
				event.preventDefault();
			} else if (event.key === "Escape") {
				if (viewer?.on_escape?.()) return;
				this.close_preview();
			} else if (
				["ArrowLeft", "ArrowRight"].includes(event.key) &&
				!this.attachment_preview.find(".attachment-preview-header").hasClass("hidden") &&
				!this.uses_arrows(event.target)
			) {
				event.preventDefault();
				if (event.repeat) return;
				this.move_preview(frappe.utils.is_rtl() === (event.key === "ArrowLeft") ? 1 : -1);
			}
		};
		document.addEventListener("keydown", Attachments.on_preview_key, true);
	}

	is_busy_elsewhere(event) {
		return Boolean(
			event.defaultPrevented ||
				event.altKey ||
				event.metaKey ||
				event.ctrlKey ||
				// "+" needs Shift on most keyboards
				(event.shiftKey && event.key !== "+") ||
				event.target.closest?.("input, textarea, select, [contenteditable]") ||
				frappe.ui.open_dialogs.length ||
				document.querySelector("[role='menu'], [aria-modal='true'], .grid-row-open")
		);
	}

	/** Players, tab bars, radio groups and wide tables or code use ←/→ themselves. */
	uses_arrows(element) {
		if (element.closest?.("video, audio, [role='radiogroup'], [role='tablist']")) return true;
		const scroller = element.closest?.(".attachment-preview-body [tabindex='0']");
		return Boolean(scroller && scroller.scrollWidth > scroller.clientWidth);
	}

	/**
	 * Closed by the user: focus goes back to the file's row, to what opened the preview, or
	 * to the form's menu when both are off screen (a sidebar that slides in).
	 */
	close_preview() {
		const row = this.get_rows().filter(".active").find(".attachment-file-label")[0];
		const opener = this.attachment_preview.data("opener");
		const menu = this.frm.page.wrapper.find(".menu-more-button")[0];
		this.hide_attachment_preview();
		[row, opener, menu].find((el) => el?.isConnected && is_on_screen(el))?.focus();
	}

	/** Print waits for the PDF to load; until then it keeps its place in the phone's bar. */
	set_printable(printable) {
		this.attachment_preview
			.find(".attachment-preview-print")
			.toggleClass("attachment-preview-print-pending", !printable);
	}

	print_preview() {
		const embed = this.preview_body().find("embed").get(0);
		if (embed) return embed.postMessage({ type: "print" });
		this.attachment_preview.find("iframe").get(0)?.contentWindow?.print();
	}

	get_attachment_meta({ owner, creation }) {
		const by = owner && frappe.utils.escape_html(frappe.user.full_name(owner));
		const when = creation && frappe.datetime.comment_when(creation);
		return [by, when].filter(Boolean).join(" · ");
	}

	take_over_preview() {
		const file_url = this.open_file_url();
		const type = this.attachment_preview.attr("data-preview-type");
		const attachment = this.find_attachment_by_url(file_url);
		const $actions = this.attachment_preview.find(".attachment-preview-actions");
		this.current_attachment_preview_type = type;
		this.bind_preview_keys();
		if (type === "pdf") this.watch_pdf_width();
		if (!attachment || !$actions.children().length) return;

		const printable = $actions.find(
			".attachment-preview-print:not(.attachment-preview-print-pending)"
		).length;
		$actions.empty();
		this.render_preview_actions(attachment, file_url, type);
		if (printable) this.set_printable(true);
	}

	show_attachment_preview(attachment, file_url, force = false) {
		// callers like the Attach field pass a bare url; use the listed file when there is one
		const listed = this.find_attachment_by_url(file_url);
		if (listed) {
			attachment = listed;
			file_url = this.get_file_url(listed);
		}

		// a rebuild loads the file again and, for a PDF, drops the page the reader was on
		if (!force && this.is_previewing(file_url)) {
			return;
		}

		if (!this.is_preview_open()) {
			this.attachment_preview.data("opener", document.activeElement);
		}
		let file_name = attachment.file_name || file_url;
		const kind = this.get_file_kind(attachment, file_url);
		const file = { attachment, file_url, kind, frm: this.frm };
		const viewer = Object.values(frappe.ui.form.attachment_viewers).find((viewer) =>
			viewer.can_view(file)
		);
		let preview_type = viewer ? "viewer" : this.get_preview_type(attachment, file_url);
		let escaped_file_name = frappe.utils.escape_html(file_name);
		let escaped_file_url = frappe.utils.escape_html(file_url);
		let preview_html = "";
		const pdf_blocked = preview_type === "pdf" && navigator.pdfViewerEnabled === false;
		if (pdf_blocked) preview_type = "unsupported";

		if (preview_type === "pdf") {
			preview_html = this.get_pdf_html(file_url, file_name);
		} else if ([...TABLE_PREVIEW_TYPES, ...TEXT_PREVIEW_TYPES].includes(preview_type)) {
			preview_html = `<div class="text-muted attachment-preview-loading">${__(
				"Loading preview..."
			)}</div>`;
		} else if (["video", "audio"].includes(preview_type)) {
			preview_html = `<${preview_type} src="${escaped_file_url}" controls preload="metadata"></${preview_type}>`;
		}

		this.current_attachment_preview_type = preview_type;
		const preview_request_id = this.next_preview_request();
		// a resize lasts while the preview stays open
		if (!this.frm.page.wrapper.hasClass("attachment-preview-open")) {
			this.set_preview_width(PREVIEW_WIDTH.default);
		}
		this.frm.page.wrapper.addClass("attachment-preview-open");
		this.destroy_preview_viewer();

		this.attachment_preview
			.removeClass("hidden")
			.data("attachment", attachment)
			.attr({
				"data-docname": this.frm.docname,
				"data-file-url": file_url,
				"data-preview-type": preview_type,
			})
			.html(
				`<div class="attachment-preview-resize-handle absolute"
					title="${__("Drag to resize. Double-click to reset.")}"></div>
				<div class="attachment-preview-header shrink-0 flex items-center justify-between gap-2">
					${this.get_file_icon_html(attachment, file_url)}
					<div class="attachment-preview-title flex-1 min-w-0">
						<div class="ellipsis attachment-preview-name text-ink-gray-8" title="${escaped_file_name}">
							${escaped_file_name}
						</div>
						<div class="ellipsis attachment-preview-meta text-ink-gray-6">
							${this.get_attachment_meta(attachment)}<span
								class="attachment-preview-position"></span>
						</div>
					</div>
					<div class="attachment-preview-actions flex items-center gap-0.5 shrink-0"></div>
					<div class="attachment-preview-end flex items-center gap-0.5 shrink-0"></div>
				</div>
				<div class="attachment-preview-body relative flex flex-1 items-center justify-center min-h-0 bg-surface-gray-2">
					${preview_html}
				</div>`
			);

		if (viewer && !viewer.keep_header) {
			this.attachment_preview.find(".attachment-preview-header").addClass("hidden");
		} else {
			this.render_preview_actions(attachment, file_url, preview_type);
			this.attachment_preview.find(".attachment-preview-end").append(
				frappe.ui.divider.html({ orientation: "vertical" }),
				ghost_button("x", __("Close"), "attachment-preview-close", () =>
					this.close_preview()
				)
			);
		}
		this.mark_active_row();
		this.bind_preview_keys();

		this.attachment_preview
			.find(".attachment-preview-resize-handle")
			.on("mousedown", (event) => this.start_preview_resize(event))
			.on("dblclick", () => this.resize_preview_to(PREVIEW_WIDTH.default));

		if (viewer) {
			this.attachment_preview.data(
				"viewer",
				viewer.mount(this.preview_body().get(0), file) || {}
			);
		} else if (preview_type === "pdf") {
			this.watch_pdf_load(attachment, file_url);
		} else if (TABLE_PREVIEW_TYPES.includes(preview_type)) {
			this.render_table_preview(attachment, file_url);
		} else if (TEXT_PREVIEW_TYPES.includes(preview_type)) {
			this.render_loaded_preview(
				this.fetch_preview_text(attachment, file_url, this.max_text_preview_size),
				(text) => this.get_text_preview(text, preview_type)
			);
		} else if (["video", "audio"].includes(preview_type)) {
			// the browser can't play every codec, e.g. some .mov files
			const message =
				preview_type === "video"
					? __("This video can't be played here.")
					: __("This audio can't be played here.");
			this.attachment_preview
				.find(preview_type)
				.on("error", () => this.show_unavailable(attachment, file_url, { message }));
		} else if (preview_type === "unsupported") {
			const message = pdf_blocked ? __("This browser can't show PDFs here.") : undefined;
			this.show_unavailable(attachment, file_url, { message });
		}
	}

	show_unavailable(
		attachment,
		file_url,
		{ message = __("Preview not available for this file type."), description } = {}
	) {
		const { open, download } = this.get_file_options(attachment, file_url);
		const can_open = open.condition();
		this.preview_body().html(
			frappe.ui.empty_state({
				icon: "file",
				title: message,
				description:
					description ??
					(can_open
						? __("Open it in a new tab or download it.")
						: __("Download it to open it in another app.")),
				actions: [
					...this.get_type_actions(attachment),
					...(can_open ? [open] : []),
					download,
				],
				css_class: "attachment-preview-unavailable flex-1 bg-surface-base",
			})
		);
	}

	show_preview_error(attachment, file_url, error) {
		if (error?.empty) {
			return this.show_unavailable(attachment, file_url, {
				message: __("This file is empty."),
				description: "",
			});
		}
		const message = error?.max_size
			? __("Only files up to {0} MB are supported for preview.", [
					error.max_size / (1024 * 1024),
			  ])
			: __("This file could not be shown.");
		this.show_unavailable(attachment, file_url, { message });
	}

	get_pdf_html(file_url, file_name) {
		// the browser's own PDF toolbar repeats the header's actions
		const src = `${frappe.utils.escape_html(file_url)}#toolbar=0&navpanes=0`;
		const title = frappe.utils.escape_html(file_name);
		const frame =
			has_chrome_pdf_viewer() || has_ios_pdf_viewer()
				? `<embed type="application/pdf" src="${src}" title="${title}">`
				: `<iframe src="${src}" title="${title}"></iframe>`;
		return `<div class="attachment-preview-pdf-loading absolute inset-0 p-3 bg-surface-gray-2" aria-hidden="true">
			<div class="attachment-preview-pdf-page flex flex-col gap-2 rounded-sm">
				${frappe.ui.skeleton.html().repeat(7)}
			</div>
		</div>${frame}`;
	}

	watch_pdf_load(attachment, file_url) {
		this.watch_pdf_width();
		const $body = this.preview_body();
		const show_failed = (message = __("This PDF could not be shown.")) =>
			this.show_unavailable(attachment, file_url, { message });
		const show_pdf = () => {
			$body.find(".attachment-preview-pdf-loading").remove();
			this.set_printable(true);
		};

		if (has_ios_pdf_viewer()) {
			// the embed fires neither load nor error
			fetch(file_url, {
				method: "HEAD",
				signal: this.attachment_preview.data("preview_abort")?.signal,
			})
				.then((response) => (response.ok ? show_pdf() : show_failed()))
				.catch((error) => error.name !== "AbortError" && show_pdf());
			return;
		}

		const embed = $body.find("embed").get(0);
		if (embed) {
			paint_pdf_backdrop($body.get(0));
			watch_chrome_pdf(embed, attachment.file_size, (state) => {
				if (state === "failed") show_failed();
				// Chrome's password box doesn't fit a narrow pane; its own tab asks properly
				else if (state === "password") show_failed(__("This PDF has a password."));
				else show_pdf();
			});
			return;
		}

		// same-origin, so a failed load shows as an HTML error page inside the frame
		$body.find("iframe").on("load", (event) => {
			const doc = event.currentTarget.contentDocument;
			if (doc?.contentType === "text/html") return show_failed();
			$body.find(".attachment-preview-pdf-loading").remove();
			// null when storage redirected the file to another site, which can't be printed from here
			if (doc) this.set_printable(true);
		});
	}

	/** Shows `render(data)` once `loading` gives the data, unless another file opened since. */
	async render_loaded_preview(loading, render) {
		const $pane = this.attachment_preview;
		const request_id = $pane.data("request_id");
		const is_stale = () => request_id !== $pane.data("request_id");
		try {
			const data = await loading;
			if (is_stale()) return;
			this.preview_body().empty().append(render(data));
		} catch (error) {
			if (is_stale()) return;
			this.show_preview_error($pane.data("attachment"), this.open_file_url(), error);
		}
	}

	async fetch_preview_text(attachment, file_url, max_size) {
		const too_large = (size) => Number(size) > max_size;
		if (too_large(attachment.file_size)) throw this.get_preview_size_error(max_size);

		const response = await fetch(file_url, {
			signal: this.attachment_preview.data("preview_abort")?.signal,
		});
		if (!response.ok) throw new Error("Unable to fetch file");
		if (too_large(response.headers.get("Content-Length"))) {
			response.body?.cancel();
			throw this.get_preview_size_error(max_size);
		}
		const text = await response.text();
		if (too_large(text.length)) throw this.get_preview_size_error(max_size);
		return text;
	}

	get_text_preview(text, preview_type) {
		if (preview_type === "code") {
			return this.get_code_preview(text);
		}
		const $source = $(
			`<pre class="attachment-preview-text w-full m-0 overflow-auto bg-surface-base text-ink-gray-8" dir="ltr" tabindex="0"></pre>`
		).text(text);
		if (preview_type !== "markdown") {
			return $source;
		}

		const { $page, load_images } = this.get_markdown_page(text);
		const $view = $(
			`<div class="attachment-preview-scroll flex-1 min-h-0 overflow-auto" tabindex="0"></div>`
		).append($page);
		let $notice;
		const toggle = new frappe.ui.TabButtons({
			label: __("View"),
			options: [
				{ label: __("Page"), value: "page" },
				{ label: __("Source"), value: "source" },
			],
			on_change: (value) => {
				$view.empty().append(value === "page" ? $page : $source);
				$notice?.toggleClass("hidden", value !== "page");
			},
		});
		const $toolbar = $(`<div class="${TOOLBAR_CLASS}"></div>`).append(toggle.$el);
		if (load_images) {
			$notice = this.get_notice(__("Some images are hidden.")).prependTo($toolbar);
			frappe.ui
				.button({
					label: __("Load images"),
					onclick: () => {
						load_images();
						$notice.remove();
						$view[0].focus({ preventScroll: true });
					},
				})
				.appendTo($notice);
		}
		return $(`<div class="${DOCUMENT_CLASS}"></div>`).append($toolbar, $view);
	}

	/**
	 * Images from other sites wait for the reader, so opening a file does not tell those sites
	 * who opened it. load_images is null when there are none.
	 */
	get_markdown_page(text) {
		// an inert document, so no image starts loading before its src is taken away
		const doc = new DOMParser().parseFromString(frappe.markdown(text), "text/html");
		const outside = [...doc.images].filter((img) => {
			const src = img.getAttribute("src");
			// frappe.markdown drops a src it does not trust, such as a relative path
			return src && !src.startsWith("data:") && !this.is_local_file(src);
		});
		for (const img of outside) {
			img.dataset.src = img.getAttribute("src");
			img.removeAttribute("src");
		}
		// frappe.markdown drops heading ids, and the desk router would take the link
		for (const link of doc.querySelectorAll('a[href^="#"]')) link.removeAttribute("href");
		const $page = $(`<div class="attachment-preview-markdown text-ink-gray-8"></div>`).append(
			...doc.body.childNodes
		);
		const load_images = () => {
			for (const img of outside) img.src = img.dataset.src;
		};
		return { $page, load_images: outside.length ? load_images : null };
	}

	get_code_preview(text) {
		try {
			// only one-line JSON, and only when parsing loses nothing (big numbers and 1.50 can)
			const data = JSON.parse(text);
			if (!text.trim().includes("\n") && JSON.stringify(data) === strip_json_spaces(text)) {
				text = JSON.stringify(data, null, 2);
			}
		} catch {
			// plain text that looks like JSON is shown as it is
		}
		const lines = frappe.utils.escape_html(text.replace(/\n$/, "")).split("\n");
		const shown = lines
			.slice(0, MAX_CODE_LINES)
			.map((line) => `<span class="attachment-preview-line">${line}</span>`);
		const $code = $(
			`<pre class="attachment-preview-code w-full m-0 overflow-auto bg-surface-gray-2 text-ink-gray-8" dir="ltr" tabindex="0"><code>${shown.join(
				""
			)}</code></pre>`
		);
		if (lines.length <= MAX_CODE_LINES) return $code;

		const note = __("Showing the first {0} of {1} lines.", [
			format_number(MAX_CODE_LINES, null, 0),
			format_number(lines.length, null, 0),
		]);
		return $(`<div class="${DOCUMENT_CLASS}"></div>`).append(
			$(`<div class="${TOOLBAR_CLASS}"></div>`).append(this.get_notice(note)),
			$code
		);
	}

	get_notice(text) {
		return $(
			`<div class="attachment-preview-notice flex items-center gap-2 min-w-0 me-auto text-ink-gray-6"></div>`
		).append($("<span></span>").text(text));
	}

	render_table_preview(attachment, file_url) {
		const xlsx = this.current_attachment_preview_type === "xlsx";
		if (xlsx && !attachment.name) return this.show_unavailable(attachment, file_url);
		this.render_loaded_preview(
			xlsx
				? this.get_xlsx_preview_rows(attachment)
				: this.get_csv_preview_rows(file_url, attachment),
			({ rows, total_rows, total_columns }) => {
				if (!rows.length) throw Object.assign(new Error("Empty file"), { empty: true });
				return this.get_table_preview_html(rows, total_rows, total_columns);
			}
		);
	}

	async get_csv_preview_rows(file_url, attachment = {}) {
		const csv_text = await this.fetch_preview_text(
			attachment,
			file_url,
			this.max_table_preview_size
		);
		let rows = frappe.utils.csv_to_array(csv_text);
		// a file that ends with a line break gives an empty last row
		while (rows.length && rows[rows.length - 1].every((cell) => cell === "")) {
			rows.pop();
		}
		return {
			rows,
			total_rows: Math.max(rows.length - 1, 0),
			total_columns: rows.reduce((max, row) => Math.max(max, row.length), 0),
		};
	}

	async get_xlsx_preview_rows(attachment) {
		if (Number(attachment.file_size) > this.max_table_preview_size) {
			throw this.get_preview_size_error(this.max_table_preview_size);
		}
		return frappe.xcall(
			"frappe.core.api.file.get_spreadsheet_preview",
			{ name: attachment.name },
			"GET",
			{ silent: true }
		);
	}

	get_preview_size_error(max_size) {
		return Object.assign(new Error("File exceeds preview size limit"), { max_size });
	}

	get_table_preview_html(rows, total_rows, total_columns) {
		const max_rows = 100;
		const max_columns = 20;
		const visible_rows = rows.slice(1, max_rows + 1);
		const column_count = Math.min(total_columns, max_columns);
		const count = (n) => format_number(n, null, 0);
		const cell = (value = "", tag = "td") => {
			value = String(value);
			const shown = value.length > 200 ? value.slice(0, 200) + "…" : value;
			const title =
				value.length && value.length <= 1000
					? ` title="${frappe.utils.escape_html(value)}"`
					: "";
			return `<${tag}${title}>${frappe.utils.escape_html(shown)}</${tag}>`;
		};
		const cells = (row, tag) =>
			Array.from({ length: column_count }, (_, i) => cell(row[i] || "", tag)).join("");
		const table_headers = `<th></th>${cells(rows[0], "th")}`;
		const table_rows = visible_rows
			.map((row, index) => `<tr><td>${index + 1}</td>${cells(row)}</tr>`)
			.join("");

		const rows_cut = total_rows == null || total_rows > max_rows;
		const columns_cut = total_columns > max_columns;
		const shown_rows = count(visible_rows.length);
		const row_total = total_rows == null ? __("{0}+", [count(max_rows)]) : count(total_rows);
		let note = "";
		if (rows_cut && columns_cut) {
			note = __("Showing {0} of {1} rows and {2} of {3} columns.", [
				shown_rows,
				row_total,
				count(column_count),
				count(total_columns),
			]);
		} else if (rows_cut) {
			note = __("Showing {0} of {1} rows.", [shown_rows, row_total]);
		} else if (columns_cut) {
			note = __("Showing {0} of {1} columns.", [count(column_count), count(total_columns)]);
		}

		return `<div class="attachment-preview-csv w-full flex flex-col bg-surface-base">
			<div class="attachment-preview-csv-table flex-1 overflow-auto" tabindex="0">
				<table>
					<thead><tr>${table_headers}</tr></thead>
					<tbody>${table_rows}</tbody>
				</table>
			</div>
			${note ? `<div class="text-muted attachment-preview-note">${note}</div>` : ""}
		</div>`;
	}

	start_preview_resize(event) {
		event.preventDefault();

		this.is_resizing_attachment_preview = true;
		this.frm.page.wrapper.addClass("attachment-preview-resizing");

		if (this.current_attachment_preview_type === "pdf") {
			this.attachment_preview.addClass("attachment-preview-resizing-pdf");
			this.preview_body().append(
				`<div class="attachment-preview-resize-overlay absolute whitespace-nowrap rounded pointer-events-none text-ink-gray-6 bg-surface-base">${__(
					"Resizing preview..."
				)}</div>`
			);
		}

		$(document)
			.on("mousemove.attachment_preview_resize", (e) => this.resize_preview(e))
			.on("mouseup.attachment_preview_resize", () => this.stop_preview_resize());
	}

	resize_preview(event) {
		const rect = this.frm.page.wrapper.find(".layout-main")[0].getBoundingClientRect();
		this.set_preview_width(((rect.right - event.clientX) / rect.width) * 100);
	}

	stop_preview_resize() {
		this.is_resizing_attachment_preview = false;
		this.frm.page.wrapper.removeClass("attachment-preview-resizing");
		this.attachment_preview
			?.removeClass("attachment-preview-resizing-pdf")
			.find(".attachment-preview-resize-overlay")
			.remove();
		$(document).off(".attachment_preview_resize");
		this.reload_pdf_if_resized();
	}

	resize_preview_to(width) {
		this.set_preview_width(width);
		this.reload_pdf_if_resized();
	}

	// a window resize or a phone turning changes the width too
	/** Kept on the pane, so a new Attachments after a form refresh replaces the old observer. */
	watch_pdf_width() {
		const $pane = this.attachment_preview;
		$pane.data("pdf_width_observer")?.disconnect();
		this.pdf_loaded_width = $pane[0].clientWidth;
		const observer = new ResizeObserver(
			frappe.utils.debounce(() => {
				if (!this.is_resizing_attachment_preview) this.reload_pdf_if_resized();
			}, 250)
		);
		observer.observe($pane[0]);
		$pane.data("pdf_width_observer", observer);
	}

	/** Safari's and Chrome's PDF viewers keep the width they were loaded at. */
	reload_pdf_if_resized() {
		const width = this.attachment_preview?.[0]?.clientWidth;
		if (
			this.current_attachment_preview_type === "pdf" &&
			width &&
			width !== this.pdf_loaded_width &&
			this.preview_body().find("embed, iframe").length &&
			(has_chrome_pdf_viewer() ||
				has_ios_pdf_viewer() ||
				frappe.utils.get_browser().name === "Safari")
		) {
			const file_url = this.open_file_url();
			const attachment = this.attachment_preview.data("attachment");
			this.preview_body().html(
				this.get_pdf_html(file_url, attachment.file_name || file_url)
			);
			this.set_printable(false);
			this.watch_pdf_load(attachment, file_url);
		}
	}

	set_preview_width(width) {
		const { min, max } = PREVIEW_WIDTH;
		const value = `${Math.min(Math.max(width, min), max)}%`;
		this.frm.page.wrapper[0]?.style.setProperty("--attachment-preview-width", value);
	}
}

frappe.ui.form.attachment_viewers.image = {
	keep_header: true,
	can_view: (file) => file.kind === "image",
	mount(el, { attachment, file_url, frm }) {
		const img = Object.assign(document.createElement("img"), {
			src: file_url,
			alt: attachment.file_name || file_url,
			loading: "lazy",
		});
		img.addEventListener("error", () =>
			frm.attachments.show_unavailable(attachment, file_url, {
				message: __("This image can't be shown here."),
			})
		);
		new ImageZoom(el, img);
	},
};

const { constructor, ...methods } = Object.getOwnPropertyDescriptors(AttachmentPreview.prototype);
Object.defineProperties(Attachments.prototype, methods);
