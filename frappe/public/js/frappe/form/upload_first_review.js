import { safe_href } from "../ui/components/utils.js";
import { queued_file_name } from "../utils/queued_file.js";

frappe.provide("frappe.ui.form.upload_first_review");

const QUEUE_DOCTYPE = "Attachment Queue";

// The unsaved document each entry is being written into, by entry name. Picking an
// entry up again returns to that document instead of starting a new one, so a
// half-filled form is not thrown away. Unsaved documents live in `locals` for the
// session, the same as one started from "Add <DocType>".
const documents_in_progress = {};

/**
 * Write a new document of the entry's DocType beside the file it is written from:
 * the form on the left, the file on the right. Saving the document files the entry
 * against it.
 * @param {Object} entry an Attachment Queue row, with name, document_type and source_file
 */
frappe.ui.form.upload_first_review.start = function (entry) {
	// a one-shot hook that the next form to load picks up
	frappe.route_hooks.after_load = (frm) => frappe.ui.form.upload_first_review.open(frm, entry);

	frappe.model.with_doctype(entry.document_type, () => {
		// The document has to exist before the entry goes into route_options, since
		// creating it consumes them (see frappe.model.get_new_doc).
		const docname = document_for(entry);

		// The route carries the entry, so the file can be put back beside the form
		// from the URL alone — however the page got there, and whatever clears the
		// pane in between. Read back in Form.show_upload_first_review().
		frappe.route_options = { attachment_queue: entry.name };
		frappe.set_route("Form", entry.document_type, docname);
	});
};

/**
 * The document the entry is written into: the one already being filled in, or a new
 * one. Mandatory child rows are created the same way "Add <DocType>" creates them.
 */
function document_for(entry) {
	const started = documents_in_progress[entry.name];
	const doc = started && frappe.get_doc(entry.document_type, started);
	if (doc && doc.__islocal) return started;

	documents_in_progress[entry.name] = frappe.model.make_new_doc_and_get_name(
		entry.document_type,
		true
	);
	return documents_in_progress[entry.name];
}

/**
 * Open the file beside the form, which is the review: the attachment preview pane
 * narrows the form to make room and takes the sidebar's place.
 * @param {frappe.ui.form.Form} frm the form the document is written in
 * @param {Object} entry the Attachment Queue row being written from
 */
frappe.ui.form.upload_first_review.open = function (frm, entry) {
	// source_file is an Attach field, so it can hold any URL its uploader typed
	const file_url = safe_href(entry.source_file, "upload_first_review");
	if (!frm.attachments || !file_url) return;

	// a review already running for this document keeps the reader's own decisions,
	// such as having closed the file
	const running = frm.upload_first_review;
	if (!running || running.docname !== frm.docname || running.entry.name !== entry.name) {
		if (running) stop_waiting(running);
		frm.upload_first_review = { entry, file_url, docname: frm.docname, closed: false };
	}

	open_pane(frm);
	keep_open_across_refreshes(frm);
	fill_from_file(frm);
};

/**
 * Put the values Flow read out of the file into the form. Read back from the entry rather
 * than carried on it, since the reading may have finished after the queue was listed.
 */
function fill_from_file(frm) {
	const review = frm.upload_first_review;
	if (!review || review.filled) return;
	// the form as the review opened it, so an edit made while the file is read can be told apart
	review.opened_with ??= { ...frm.doc };

	frappe.db
		.get_value(QUEUE_DOCTYPE, review.entry.name, ["extracted_values", "extraction_error"])
		.then(({ message }) => {
			if (!message || !is_current(frm, review)) return;

			if (message.extracted_values) {
				stop_waiting(review);
				return apply_values(frm, frappe.utils.parse_json(message.extracted_values));
			}
			// the DocType does not ask for extraction, so the form is filled in by hand
			if (!frappe.get_meta(frm.doctype).enable_flow_extraction) return;

			// never read, or read and failed: either way, read it now
			if (!review.requested) return read_file(frm, message.extraction_error);
			if (message.extraction_error) {
				stop_waiting(review);
				report_failure(frm, message.extraction_error);
			}
		});
}

/**
 * Have Flow read the file, or say why it could not. Opening the review is the moment to
 * read a file that was never offered to Flow, and to try again after a failed read, whose
 * cause usually lies outside the file. Read once per review, so a file Flow cannot read
 * reports that instead of being sent again on every render.
 */
function read_file(frm, error) {
	const review = frm.upload_first_review;
	review.requested = true;

	frappe
		.xcall("frappe.core.doctype.attachment_queue.extraction.read_now", {
			entry: review.entry.name,
		})
		.then((status) => {
			if (!is_current(frm, review)) return;
			if (status === "Started") return wait_for_file(frm);
			if (status === "Completed") fill_from_file(frm);
		})
		.catch(() => is_current(frm, review) && error && report_failure(frm, error));
}

/**
 * Say that the file could not be read, and why. The form is filled in by hand from here,
 * so an empty form with no explanation reads as the review being broken.
 */
function report_failure(frm, error) {
	const review = frm.upload_first_review;
	// reported once per document, so a render does not put the message back
	if (review.reported) return;
	review.reported = true;

	frappe.msgprint({
		title: __("Could Not Read This File"),
		message: [
			frappe.utils.escape_html(error),
			__("Fill in {0} from the file yourself.", [__(frm.doctype)]),
		].join("<br><br>"),
		indicator: "orange",
	});
}

/**
 * Whether `review` is still the one open on this document. The form is shared by every
 * document of its DocType, so another document in it, or a closed review, is left alone.
 */
function is_current(frm, review) {
	return frm.upload_first_review === review && !review.closed && frm.docname === review.docname;
}

/**
 * The reading is still running, so wait for it instead of leaving the form empty. Every
 * change to the DocType's queue reads the entry back, until it is no longer being read.
 */
function wait_for_file(frm) {
	const review = frm.upload_first_review;
	if (review.waiting) return;

	const document_type = review.entry.document_type;
	review.waiting = (data) => {
		if (data?.document_type === document_type) fill_from_file(frm);
	};
	frappe.realtime.doctype_subscribe(document_type);
	frappe.realtime.on("attachment_queue_update", review.waiting);

	frappe.show_alert({
		message: __("Reading {0}. The form fills in once it is read.", [
			queued_file_name(review.entry.source_file),
		]),
		indicator: "blue",
	});
}

function stop_waiting(review) {
	if (!review.waiting) return;
	frappe.realtime.off("attachment_queue_update", review.waiting);
	frappe.realtime.doctype_unsubscribe(review.entry.document_type);
	review.waiting = null;
}

/**
 * Fill in the fields the file states, leaving alone any the reader has already answered.
 * A field still holding the value every new document starts with is not an answer.
 * Only an unsaved document is filled: once saved, its values are the reader's.
 */
function apply_values(frm, values) {
	if (!frm.doc.__islocal) return;

	const opened_with = frm.upload_first_review.opened_with || {};
	// cleared, unticked or set to zero by the reader is an answer too
	const emptied = (fieldname) => !frm.doc[fieldname] && !!opened_with[fieldname];

	const filled = {};
	for (const [fieldname, value] of Object.entries(values)) {
		const field = frm.get_field(fieldname);
		if (field && !answered(field.df, frm.doc) && !emptied(fieldname))
			filled[fieldname] = value;
	}

	const fieldnames = Object.keys(filled);
	if (!fieldnames.length) return;

	// filled once, so a later render cannot put a value back over an edit
	frm.upload_first_review.filled = true;

	set_values(frm, filled, !!values.doctype).then(() => {
		frappe.show_alert({
			message: __("{0} fields filled in from the file. Check them before saving.", [
				fieldnames.length,
			]),
			indicator: "blue",
		});
	});
}

/**
 * Put `values` into the form. A whole document built on the server goes in as it is: its fields
 * already agree with each other, and their change handlers would fetch some of them again.
 */
function set_values(frm, values, is_document) {
	if (!is_document) return frm.set_value(values);

	const tables = {};
	for (const [fieldname, value] of Object.entries(values)) {
		if (frappe.model.table_fields.includes(frm.get_field(fieldname).df.fieldtype)) {
			tables[fieldname] = value;
		} else {
			frm.doc[fieldname] = value;
		}
	}
	// set_value takes a table's rows as they are, without change handlers
	return frm.set_value(tables).then(() => {
		frm.refresh_fields();
		frm.dirty();
	});
}

/**
 * Whether the reader has answered `df` on `doc`. A value every new document starts with is not
 * an answer. A table is answered once any row holds an answer in a field the reader can edit,
 * since filling the table in replaces every row.
 */
function answered(df, doc) {
	const current = doc[df.fieldname];
	if (!frappe.model.table_fields.includes(df.fieldtype)) {
		return !!current && current != frappe.model.get_default_value(df, doc);
	}

	return (current || []).some((row) =>
		Object.keys(row).some((fieldname) => {
			const row_df = frappe.meta.get_docfield(df.options, fieldname, row.name);
			return row_df && !row_df.hidden && !row_df.read_only && answered(row_df, row);
		})
	);
}

function open_pane(frm) {
	const review = frm.upload_first_review;
	if (review.closed) return;

	// a no-op while the pane already holds this file, so the file is never reloaded
	frm.attachments.show_attachment_preview(
		{ file_name: queued_file_name(review.entry.source_file) },
		review.file_url
	);

	const $pane = frm.attachments.attachment_preview;
	$pane.addClass("upload-first-review");

	// The reader closing the file ends the review; anything else that drops the pane
	// (a form render, a route change clearing it) does not, so it is put back.
	$pane
		.find(".attachment-preview-close")
		.off("click.upload_first_review")
		.on("click.upload_first_review", () => end_review(frm));

	// the pane's own Escape handler closes it without going through that button
	$(document)
		.off("keydown.upload_first_review")
		.on("keydown.upload_first_review", (event) => {
			if (event.key === "Escape" && !$pane.hasClass("hidden")) end_review(frm);
		});
}

/**
 * The pane is dropped by anything that rebuilds the form's sidebar or clears the
 * preview (a failed save re-renders the form; a route change empties it), so take
 * the file back after every render until the review is over.
 */
function keep_open_across_refreshes(frm) {
	$(document)
		.off("form-refresh.upload_first_review")
		.on("form-refresh.upload_first_review", (event, refreshed) => {
			const review = frm.upload_first_review;
			if (refreshed !== frm || !review) return;

			// the review ends with the document it produced
			if (frm.doc.docstatus !== 0) return end_review(frm);

			// The form object is shared by every document of its DocType, so another
			// document in it is not the one being reviewed.
			if (frm.docname !== review.docname) return;

			open_pane(frm);
		});
}

/** Close the split screen and leave the form as it would be without a review. */
function end_review(frm) {
	const review = frm.upload_first_review;
	if (review) {
		review.closed = true;
		stop_waiting(review);
	}

	$(document).off("form-refresh.upload_first_review");
	$(document).off("keydown.upload_first_review");
	frm.attachments && frm.attachments.hide_attachment_preview();
	remove_entry_from_url();
}

/** Drop the entry from the route, so a reload does not open the file again. */
function remove_entry_from_url() {
	const url = new URL(window.location.href);
	url.searchParams.delete("attachment_queue");
	history.replaceState(history.state, "", url.toString());
}

/** Hand the saved document to the entry, which attaches the file to it. */
frappe.ui.form.upload_first_review.file = function (frm) {
	const review = frm.upload_first_review;
	if (review.entry.created_document) return;
	// the form is shared by every document of its DocType, so only the reviewed one files
	if (frm.docname !== (frappe.model.new_names[review.docname] || review.docname)) return;

	// The save renamed the document, and the file beside it has not changed. Whether
	// the render after the save ran before this hook or after it, the pane ends up
	// holding the file under the document's saved name.
	review.docname = frm.docname;
	if (frm.attachments) {
		frm.attachments.attachment_preview.attr("data-docname", frm.docname);
		open_pane(frm);
	}

	return frappe
		.xcall("run_doc_method", {
			dt: QUEUE_DOCTYPE,
			dn: review.entry.name,
			method: "link_to_document",
			args: { document_name: frm.docname },
		})
		.then(() => {
			// filed, so a later save does not claim it again
			review.entry.created_document = frm.docname;
			// the document is no longer one being filled in
			delete documents_in_progress[review.entry.name];
			// the server attached the file, so fetch the attachments again for the sidebar
			frm.sidebar?.reload_docinfo();
			frappe.show_alert({
				message: __("{0} linked to {1}", [
					queued_file_name(review.entry.source_file),
					frm.docname,
				]),
				indicator: "green",
			});
		});
};
