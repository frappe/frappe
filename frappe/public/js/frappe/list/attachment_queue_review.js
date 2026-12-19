import { safe_href } from "../ui/components/utils.js";
import { queued_file_name } from "../utils/queued_file.js";

frappe.provide("frappe.ui.attachment_queue");

const QUEUE_DOCTYPE = "Attachment Queue";
const PAGE_SIZE = 20;

/**
 * List the files queued for a DocType that no document has been written from yet,
 * newest first, and preview the selected one beside the list. Paged from the
 * server, so a long queue loads one page at a time.
 */
frappe.ui.attachment_queue.show_pending = function (document_type) {
	let selected = null;
	let list = null;

	const title = (count) =>
		__("{0} for Review", [count > 1 ? plural(__(document_type)) : __(document_type)]);

	const dialog = new frappe.ui.Dialog({
		title: title(1),
		size: "extra-large",
		fields: [{ fieldtype: "HTML", fieldname: "pending" }],
		primary_action_label: __("Create"),
		primary_action: () => frappe.ui.attachment_queue.start_review(selected, dialog),
	});
	// there is nothing to review until a file is picked
	dialog.disable_primary_action();
	dialog.show();

	const $panes = $(`
		<div class="attachment-queue-review flex gap-4 min-h-80">
			<div class="attachment-queue-review-list w-full max-w-xs shrink-0 overflow-y-auto"></div>
			<div class="flex-1 min-w-0 flex flex-col overflow-hidden rounded-md border border-outline-gray-1 bg-surface-base">
				<div class="attachment-queue-review-preview-header hidden shrink-0 flex items-center justify-between gap-2 border-b border-outline-gray-1 bg-surface-gray-2 ps-3 pe-1 py-1.5">
					<div class="truncate attachment-queue-review-preview-title"></div>
					<a class="es-button" data-variant="ghost" data-icon-button="true"
						target="_blank" rel="noopener noreferrer"
						title="${__("Open file in new tab")}"
						aria-label="${__("Open file in new tab")}"
					>${frappe.utils.icon("arrow-up-right", "sm", "", "", "", true)}</a>
				</div>
				<div class="attachment-queue-review-preview-body flex-1 min-h-0 flex items-center justify-center overflow-auto"></div>
			</div>
		</div>
	`).appendTo(dialog.fields_dict.pending.$wrapper);

	const $preview_header = $panes.find(".attachment-queue-review-preview-header");
	const $preview_body = $panes.find(".attachment-queue-review-preview-body");

	const show_empty_preview = () =>
		$preview_body.empty().append(
			frappe.ui.empty_state({
				icon: "file-text",
				title: __("Select a file to preview it"),
			})
		);
	show_empty_preview();

	const show_preview = (entry) => {
		const file_name = queued_file_name(entry.source_file);
		// source_file is an Attach field, so it can hold any URL its uploader typed
		const file_url = safe_href(entry.source_file, "attachment_queue");

		$preview_header
			.removeClass("hidden")
			.find(".attachment-queue-review-preview-title")
			.text(file_name)
			.attr("title", file_name);
		$preview_header.find("a").attr("href", file_url);

		if (!file_url) {
			$preview_body.empty().append(
				frappe.ui.empty_state({
					icon: "circle-x",
					title: __("This file cannot be previewed"),
				})
			);
			return;
		}

		// the queue only takes PDFs and images, so anything not an image is a PDF
		const $file = frappe.utils.is_image_file(file_url)
			? $("<img loading='lazy'>").attr({ src: file_url, alt: file_name })
			: $("<iframe>").attr({ src: `${file_url}#toolbar=0&navpanes=0`, title: file_name });
		$preview_body.empty().append($file);
	};

	// The selected row keeps its index while Load More appends to the page, so
	// marking it by index holds until the list is rendered from scratch.
	const mark_selected_row = () => {
		list.$result.find("tr[data-row-idx]").removeClass("selected");
		if (!selected) return;

		const index = list.data.findIndex((row) => row.name === selected.name);
		if (index >= 0) {
			list.$result.find(`tr[data-row-idx="${index}"]`).addClass("selected");
		}
	};

	const select = (entry) => {
		selected = entry;
		dialog.enable_primary_action();
		mark_selected_row();
		show_preview(entry);
	};

	const clear_selection = () => {
		selected = null;
		dialog.disable_primary_action();
		$preview_header.addClass("hidden");
		show_empty_preview();
	};

	const columns = [
		{
			label: __("File"),
			fieldname: "source_file",
			render: file_cell,
		},
	];

	if (frappe.model.can_delete(document_type)) {
		columns.push({
			type: "actions",
			actions: [
				{
					label: __("Delete"),
					danger: true,
					confirm: __("Delete this file?"),
					action: (row, refresh) =>
						frappe.db.delete_doc(QUEUE_DOCTYPE, row.name).then(() => {
							if (selected?.name === row.name) clear_selection();
							frappe.ui.toast({ message: __("Deleted"), type: "success" });
							refresh();
						}),
				},
			],
		});
	}

	frappe
		.require("embedded_list.bundle.js")
		.then(() => {
			list = new frappe.ui.EmbeddedList({
				wrapper: $panes.find(".attachment-queue-review-list"),
				show_search: false,
				page_size: PAGE_SIZE,
				empty_icon: "file-text",
				empty_message: __("No files are waiting for review."),
				get_page: ({ start, page_length }) =>
					frappe.db.get_list(QUEUE_DOCTYPE, {
						// document_type travels with the row: the review opens a new
						// document of it
						fields: ["name", "document_type", "source_file", "owner", "creation"],
						filters: { document_type, created_document: ["is", "not set"] },
						order_by: "creation desc",
						start,
						limit: page_length,
					}),
				columns,
				on_row_click: select,
				after_render: () => {
					dialog.set_title(title(list.data.length));
					mark_selected_row();
				},
			});
			list.refresh();
		})
		.catch((e) => {
			// a failed lazy load must not leave the dialog silently blank
			console.error("Attachment Queue: failed to load embedded_list.bundle.js", e);
			dialog.hide();
			frappe.ui.toast({
				message: __("Could not load this list. Please refresh the page."),
				type: "error",
			});
		});
};

/**
 * The English plural of a name: Invoice to Invoices, Address to Addresses, Entry to Entries.
 * A name in another language is left as it is, since English endings would not fit it.
 */
function plural(name) {
	if (!(frappe.boot.lang || "en").startsWith("en")) return name;
	if (/[^aeiou]y$/i.test(name)) return `${name.slice(0, -1)}ies`;
	if (/(s|x|z|ch|sh)$/i.test(name)) return `${name}es`;
	return `${name}s`;
}

/** The file's name, with who uploaded it and when beneath it. */
function file_cell(row) {
	const file_name = frappe.utils.escape_html(queued_file_name(row.source_file));
	const uploader = frappe.utils.escape_html(frappe.user.full_name(row.owner));
	return `<div class="min-w-0">
		<div class="text-ink-gray-8 text-base-medium truncate" title="${file_name}">${file_name}</div>
		<div class="text-ink-gray-5 text-xs truncate">${uploader} · ${comment_when(row.creation)}</div>
	</div>`;
}

/**
 * Open the picked entry for review, beside a new document of its DocType.
 * @param {Object} entry the selected Attachment Queue row
 * @param {frappe.ui.Dialog} dialog the dialog it was picked in
 */
frappe.ui.attachment_queue.start_review = function (entry, dialog) {
	dialog.hide();
	// The split screen ships as its own on-demand bundle (kept out of this one),
	// so load it before opening.
	frappe.require("upload_first_review.bundle.js", () => {
		frappe.ui.form.upload_first_review.start(entry);
	});
};
