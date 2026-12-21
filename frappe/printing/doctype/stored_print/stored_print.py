# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

from collections.abc import Iterator
from contextlib import contextmanager
from functools import partial
from hashlib import sha256
from typing import TYPE_CHECKING

import frappe
from frappe import _
from frappe.cache_manager import get_doctype_map
from frappe.core.doctype.access_log.access_log import make_access_log
from frappe.core.doctype.file.utils import get_safe_file_name
from frappe.core.doctype.version.version import get_diff
from frappe.desk.doctype.notification_log.notification_log import enqueue_create_notification
from frappe.model.document import Document
from frappe.printing.doctype.print_format.classic_converter import uses_beta_renderer
from frappe.translate import get_user_lang, print_language
from frappe.utils import cint, cstr
from frappe.utils.pdf import encrypt_pdf
from frappe.utils.print_format import get_document_print_language
from frappe.utils.print_format_generator import _format_page_settings
from frappe.utils.print_utils import (
	_print_format_doc_or_none,
	_run_print_pdf_hooks,
	resolve_pdf_generator,
)
from frappe.www.printview import run_before_print, validate_print_permission

if TYPE_CHECKING:
	from frappe.printing.doctype.print_format.print_format import PrintFormat


class StoredPrint(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		content_hash: DF.Data
		file: DF.Link
		language: DF.Link | None
		letter_head: DF.Link | None
		print_format: DF.Link
		reference_doctype: DF.Link
		reference_name: DF.Data
	# end: auto-generated types

	_DOCTYPE_NAME = "Stored Print"

	def on_trash(self):
		# without the newest row, the PDF from before the last change would print again
		frappe.throw(
			_("A stored print belongs to its document. Delete the PDF attached there to get a fresh one."),
			title=_("Cannot Delete"),
		)


def store_on_submit(doc: Document, method: str | None = None) -> None:
	if not is_bulk_load():
		insert_stored_prints(doc.doctype, doc.name)


def store_on_update_after_submit(doc: Document, method: str | None = None) -> None:
	# a row saved on its own changes its document
	doctype, name = (doc.parenttype, doc.parent) if doc.meta.istable else (doc.doctype, doc.name)
	# what a print hook saves is not a new version to store
	if (doctype, cstr(name)) in (frappe.flags.printed_documents or ()):
		return
	if get_formats_to_store(doctype) and has_changed(doc):
		insert_stored_prints(doctype, name)


def end_on_rename(doc: Document, method: str, old: str, new: str, merge: bool = False) -> None:
	# a PDF with the old name stays attached, so its row stays too
	for stored_print in get_stored_prints(doc.doctype, old):
		frappe.db.set_value(
			"Stored Print", stored_print.name, {"reference_name": cstr(new), "print_format": ""}
		)


def delete_on_trash(doc: Document, method: str | None = None) -> None:
	for stored_print in get_stored_prints(doc.doctype, doc.name):
		frappe.db.delete("Stored Print", {"name": stored_print.name})


@contextmanager
def printing_document(doctype: str, name: str | int) -> Iterator[None]:
	"""Print hooks load the document themselves, so this can't be one of its flags."""
	outer = frappe.flags.printed_documents or ()
	frappe.flags.printed_documents = (*outer, (doctype, cstr(name)))
	try:
		yield
	finally:
		frappe.flags.printed_documents = outer


def get_reference(doctype: str, name: str | int) -> dict:
	return {"reference_doctype": doctype, "reference_name": cstr(name)}


def has_changed(doc: Document) -> bool:
	before = doc.get_doc_before_save()
	if not before or get_diff(before, doc):
		return True
	# get_diff does not see rows that only changed places
	if doc.meta.istable:
		return before.idx != doc.idx
	return [(row.name, row.idx) for row in before.get_all_children()] != [
		(row.name, row.idx) for row in doc.get_all_children()
	]


def is_bulk_load() -> bool:
	flags = frappe.local.flags
	return bool(flags.in_import or flags.in_patch or flags.in_install or flags.in_migrate)


def get_formats_to_store(doctype: str) -> list[str]:
	"""Formats that store their PDF, disabled ones too: their stored PDFs still go stale."""
	# the column is missing between a deploy and its migrate
	if not frappe.get_meta("Print Format").has_field("save_pdf_on_submit"):
		return []
	formats = get_doctype_map("Print Format", doctype, filters={"doc_type": doctype, "save_pdf_on_submit": 1})
	return [row.name for row in formats]


def insert_stored_prints(doctype: str, name: str | int) -> None:
	"""A row per format, without a file until its job has printed. Only the newest row of a
	document and format counts, so this also ends the PDF stored before."""
	for print_format in get_formats_to_store(doctype):
		previous = get_stored_print(doctype, name, print_format)
		stored_print = frappe.get_doc(
			{
				"doctype": "Stored Print",
				**get_reference(doctype, name),
				"print_format": print_format,
				"idx": previous.idx + 1 if previous else 1,
				# None would become the user's default on insert
				"letter_head": "",
				"language": "",
				"file": "",
			}
		).insert(ignore_permissions=True, ignore_links=True, ignore_mandatory=True)
		if is_bulk_load() or frappe.get_cached_value("Print Format", print_format, "disabled"):
			continue
		frappe.db.after_commit.add(
			partial(enqueue_store, stored_print.name, doctype, name, print_format, frappe.session.user)
		)


def get_stored_print(
	doctype: str, name: str | int, print_format: str, for_update: bool = False
) -> "frappe._dict | None":
	# sorted here, so that a locking read does not scan the rows of other documents
	stored_prints = frappe.db.get_values(
		"Stored Print",
		{**get_reference(doctype, name), "print_format": print_format},
		["name", "idx", "creation", "letter_head", "language", "file", "content_hash"],
		order_by=None,
		as_dict=True,
		for_update=for_update,
	)
	return max(stored_prints, key=lambda row: (row.idx, row.creation), default=None)


def get_stored_prints(doctype: str, name: str | int) -> list["frappe._dict"]:
	"""All rows of a document, those without a format too: their PDFs don't print any more."""
	# a site that is not migrated yet has no table
	if not frappe.get_meta(doctype).is_submittable or not frappe.db.table_exists("Stored Print"):
		return []
	return frappe.get_all("Stored Print", get_reference(doctype, name), ["name", "file"])


def get_stored_files(doctype: str, name: str | int) -> list[str]:
	"""The system adds these, so they take no attachment slot and an amendment doesn't copy them."""
	return [stored_print.file for stored_print in get_stored_prints(doctype, name) if stored_print.file]


def enqueue_store(
	stored_print: str, doctype: str, name: str | int, print_format: str, submitted_by: str
) -> None:
	newest = get_stored_print(doctype, name, print_format)
	if not newest or newest.name != stored_print:
		return
	messages = len(frappe.local.message_log)
	try:
		frappe.enqueue(
			store,
			queue="long",
			stored_print=stored_print,
			doctype=doctype,
			name=name,
			submitted_by=submitted_by,
		)
	except frappe.QueueOverloaded:
		report_failure(doctype, name, print_format, submitted_by, defer_insert=True)
	finally:
		# the document is already submitted, so the queue's error must not reach the user
		del frappe.local.message_log[messages:]


def store(stored_print: str, doctype: str, name: str | int, submitted_by: str) -> None:
	print_format = frappe.db.get_value("Stored Print", stored_print, "print_format")
	newest = print_format and get_stored_print(doctype, name, print_format)
	if not newest or newest.name != stored_print or newest.file:
		return
	try:
		doc = frappe.get_doc(doctype, name)
	except frappe.DoesNotExistError:
		frappe.log_error(
			title="PDF not stored on submit",
			message=f"{doctype} {name} was deleted before its PDF was stored.",
		)
		return
	if not doc.docstatus.is_submitted() or newest.creation < doc.creation:
		return

	session_user = frappe.session.user
	frappe.set_user(submitted_by)  # nosemgrep: frappe-setuser
	try:
		with printing_document(doctype, name):
			render_and_store(stored_print, doc, frappe.get_cached_doc("Print Format", print_format))
	except (frappe.QueryDeadlockError, frappe.QueryTimeoutError, frappe.RetryBackgroundJobError):
		raise
	except Exception:
		frappe.db.rollback()
		report_failure(doctype, name, print_format, submitted_by)
	finally:
		frappe.set_user(session_user)  # nosemgrep: frappe-setuser


def render_and_store(stored_print: str, doc: Document, print_format: "PrintFormat") -> None:
	if print_format.disabled:
		frappe.throw(_("Print Format {0} is disabled").format(print_format.name))

	letter_head = get_letter_head(doc, print_format)
	language = get_document_print_language(doc.doctype, doc.name, print_format.name) or get_user_lang()
	frappe.local.flags.ignore_print_permissions = True
	try:
		with print_language(language):
			content = frappe.get_print(doc.doctype, doc.name, print_format.name, doc=doc, as_pdf=True)
	finally:
		frappe.local.flags.ignore_print_permissions = False

	# locking reads: the document may have changed while it was printed
	if frappe.db.get_value(doc.doctype, doc.name, "docstatus", for_update=True) != 1:
		return
	newest = get_stored_print(doc.doctype, doc.name, print_format.name, for_update=True)
	if not newest or newest.name != stored_print or newest.file:
		return

	file_name = f"{doc.name} - {print_format.name} - {newest.creation:%Y-%m-%d %H-%M-%S}.pdf"
	# in bytes, a name on disk has at most 255 of them
	file_name = file_name.encode()[-frappe.db.VARCHAR_LEN :].decode(errors="ignore")
	file = frappe.get_doc(
		{
			"doctype": "File",
			"file_name": get_safe_file_name(file_name),
			"content": content,
			"attached_to_doctype": doc.doctype,
			"attached_to_name": doc.name,
			"is_private": 1,
		}
	)
	file.flags.skip_attachment_limit = True
	file.flags.skip_file_size_check = True
	file.insert(ignore_permissions=True)
	frappe.db.set_value(
		"Stored Print",
		stored_print,
		{
			"letter_head": letter_head,
			"language": language,
			"file": file.name,
			"content_hash": sha256(content).hexdigest(),
		},
	)


def report_failure(
	doctype: str,
	name: str | int,
	print_format: str,
	submitted_by: str,
	defer_insert: bool = False,
) -> None:
	frappe.log_error(
		title="PDF not stored on submit",
		reference_doctype=doctype,
		reference_name=name,
		defer_insert=defer_insert,
	)
	enqueue_create_notification(
		[submitted_by],
		{
			"type": "Alert",
			"document_type": doctype,
			"document_name": name,
			"subject": _("The PDF of {0} {1} could not be stored with {2}").format(
				_(doctype), frappe.bold(str(name)), frappe.bold(print_format)
			),
		},
	)


def prints_from_store(doc: Document, print_format: "PrintFormat") -> bool:
	"""Whether the document's PDF comes from the store when the print options match."""
	return bool(
		doc.docstatus == 1
		and print_format.get("save_pdf_on_submit")
		and not print_format.get("disabled")
		and print_format.doc_type == doc.doctype
	)


def print_stored_pdf(
	doctype: str,
	name: str | int,
	print_format: str | None = None,
	no_letterhead: bool | int | None = None,
	letterhead: str | None = None,
	pdf_generator: str | None = None,
	style: str | None = None,
	settings: str | dict | None = None,
	page_settings: dict | None = None,
	password: str | None = None,
) -> bytes | None:
	"""The document's stored PDF, or None when this print has to be rendered."""
	print_format_doc = _print_format_doc_or_none(print_format, doctype)
	if not print_format_doc or not print_format_doc.get("save_pdf_on_submit"):
		return None
	if style or (settings and frappe.parse_json(settings)) or (password and print_format_doc.pdf_standard):
		return None
	if pdf_generator and resolve_pdf_generator(print_format_doc, pdf_generator) != resolve_pdf_generator(
		print_format_doc
	):
		return None

	doc = frappe.get_doc(doctype, name)
	validate_print_permission(doc)
	if not prints_from_store(doc, print_format_doc):
		return None
	if page_settings and not is_default_page(print_format_doc, page_settings):
		return None
	content = get_stored_pdf(doc, print_format_doc, no_letterhead, letterhead)
	if content is None:
		return None

	run_before_print(doc, frappe.get_cached_doc("Print Settings").as_dict())
	_run_print_pdf_hooks(doc.doctype, doc.name, print_format)
	make_access_log(
		doctype=doc.doctype,
		document=doc.name,
		file_type="PDF",
		method="Print",
		page=f"Print Format: {print_format_doc.name}",
	)
	return encrypt_pdf(content, password) if password else content


def get_stored_pdf(
	doc: Document, print_format: "PrintFormat", no_letterhead: bool | int | None, letterhead: str | None
) -> bytes | None:
	stored = get_stored_print(doc.doctype, doc.name, print_format.name)
	if not stored or stored.creation < doc.creation or stored.language != frappe.local.lang:
		return None
	if not prints_letter_head(doc, print_format, stored.letter_head, no_letterhead, letterhead):
		return None
	if not frappe.db.exists("File", stored.file):
		return None

	file = frappe.get_doc("File", stored.file)
	if (file.attached_to_doctype, file.attached_to_name) != (doc.doctype, cstr(doc.name)):
		return None
	# a private file is never open to guests
	if frappe.session.user == "Guest" or not file.is_downloadable():
		return None
	try:
		content = file.get_content(encodings=[])
	except (OSError, frappe.DoesNotExistError):
		return None
	return content if sha256(content).hexdigest() == stored.content_hash else None


def prints_letter_head(
	doc: Document,
	print_format: "PrintFormat",
	stored_letter_head: str | None,
	no_letterhead: bool | int | None,
	letterhead: str | None,
) -> bool:
	"""Whether the requested letter head is the stored one. Print pages send today's default even
	when nobody picked one, so asking for that counts as asking for none in particular."""
	if no_letterhead is None:
		no_letterhead = not cint(frappe.db.get_single_value("Print Settings", "with_letterhead"))
	if cint(no_letterhead) or letterhead == _("No Letterhead"):
		return not stored_letter_head
	if not letterhead or letterhead == stored_letter_head:
		return True
	default = get_letter_head(doc, print_format)
	if default and default == doc.get("letter_head") and is_disabled_letter_head(default):
		default = get_default_letter_head()
	return letterhead == default


def get_letter_head(doc: Document, print_format: "PrintFormat") -> str | None:
	"""The letter head that prints when none is asked for, as the renderers pick it."""
	layout = frappe.parse_json(print_format.format_data) if uses_beta_renderer(print_format) else None
	if isinstance(layout, dict) and "letter_head" in layout:
		return layout["letter_head"] or None
	return doc.get("letter_head") or get_default_letter_head()


def get_default_letter_head() -> str | None:
	return frappe.db.get_value("Letter Head", {"is_default": 1, "letter_head_for": "DocType"})


def is_disabled_letter_head(letter_head: str) -> bool:
	return bool(frappe.db.get_value("Letter Head", letter_head, "disabled"))


def is_default_page(print_format: "PrintFormat", page_settings: dict) -> bool:
	"""The bulk print dialog always sends a page, the default one included."""
	if uses_beta_renderer(print_format):
		default = _format_page_settings(print_format)
	elif print_format.paper_size:
		return False
	else:
		default = {}
	print_settings = {**frappe.get_cached_doc("Print Settings").as_dict(), **default}
	return all(print_settings.get(key) == value for key, value in page_settings.items())


def on_doctype_update():
	# the locking read of one format must not touch the rows of another
	frappe.db.add_index("Stored Print", ["print_format", "reference_name"])
