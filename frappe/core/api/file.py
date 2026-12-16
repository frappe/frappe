import frappe
from frappe import _
from frappe.core.doctype.file.file import File
from frappe.core.doctype.file.utils import setup_folder_path
from frappe.utils import cint, cstr

MAX_SPREADSHEET_PREVIEW_SIZE = 5 * 1024 * 1024
MAX_SPREADSHEET_UNCOMPRESSED_SIZE = 100 * 1024 * 1024
SPREADSHEET_PREVIEW_ROWS = 100
SPREADSHEET_PREVIEW_COLUMNS = 20


@frappe.whitelist(methods=["POST"])
def unzip_file(name: str):
	"""Unzip the given file and make file records for each of the extracted files"""
	file: File = frappe.get_doc("File", name)
	return file.unzip()


@frappe.whitelist(methods=["GET", "POST"])
def get_attached_images(doctype: str, names: list[str] | str) -> frappe._dict:
	"""Return list of image urls attached in form `{name: ['image.jpg', 'image.png']}`."""

	names = frappe.parse_json(names)

	img_urls = frappe.db.get_list(
		"File",
		filters={
			"attached_to_doctype": doctype,
			"attached_to_name": ("in", names),
			"is_folder": 0,
		},
		fields=["file_url", "attached_to_name as docname"],
	)

	out = frappe._dict()
	for i in img_urls:
		out[i.docname] = out.get(i.docname, [])
		out[i.docname].append(i.file_url)

	return out


@frappe.whitelist(methods=["GET", "POST"])
def get_files_in_folder(folder: str, start: int = 0, page_length: int = 20) -> dict:
	attachment_folder = frappe.db.get_value(
		"File",
		"Home/Attachments",
		["name", "file_name", "file_url", "is_folder", "modified"],
		as_dict=1,
	)

	files = frappe.get_list(
		"File",
		{"folder": folder},
		["name", "file_name", "file_url", "is_folder", "modified"],
		start=start,
		page_length=page_length + 1,
	)

	if folder == "Home" and attachment_folder not in files:
		files.insert(0, attachment_folder)

	return {"files": files[:page_length], "has_more": len(files) > page_length}


@frappe.whitelist(methods=["GET", "POST"])
def get_files_by_search_text(text: str) -> list[dict]:
	if not text:
		return []

	text = "%" + cstr(text).lower() + "%"
	return frappe.get_list(
		"File",
		fields=["name", "file_name", "file_url", "is_folder", "modified"],
		filters={"is_folder": False},
		or_filters={
			"file_name": ("like", text),
			"file_url": text,
			"name": ("like", text),
		},
		order_by="creation desc",
		limit=20,
	)


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"], rate_limit=None)  # nosemgrep: guest-whitelisted-method  # fmt: skip
def get_max_file_size() -> int:
	return (
		cint(frappe.get_system_settings("max_file_size")) * 1024 * 1024
		or cint(frappe.conf.get("max_file_size"))
		or 25 * 1024 * 1024
	)


def get_max_extract_size() -> int:
	return (
		cint(frappe.get_system_settings("max_zip_extract_size")) * 1024 * 1024
		or cint(frappe.conf.get("max_zip_extract_size"))
		or 25 * 1024 * 1024
	)


def get_max_extract_members() -> int:
	return cint(frappe.conf.get("max_zip_extract_members")) or 1000


def get_file_chunk_size() -> int:
	return cint(frappe.conf.get("file_chunk_size")) or 25 * 1024 * 1024


@frappe.whitelist(methods=["POST"])
def create_new_folder(file_name: str, folder: str) -> File:
	"""create new folder under current parent folder"""
	file = frappe.new_doc("File")
	file.file_name = file_name
	file.is_folder = 1
	file.folder = folder
	file.insert(ignore_if_duplicate=True)
	return file


@frappe.whitelist(methods=["POST"])
def move_file(file_list: list[File | dict] | str, new_parent: str, old_parent: str) -> None:
	file_list = frappe.parse_json(file_list)

	# will check for permission on each file & update parent
	for file_obj in file_list:
		setup_folder_path(file_obj.get("name"), new_parent)

	# recalculate sizes
	frappe.get_doc("File", old_parent).save()
	frappe.get_doc("File", new_parent).save()


@frappe.whitelist(methods=["GET", "POST"])
def zip_files(files: str):
	files = frappe.parse_json(files)
	frappe.response["filename"] = "files.zip"
	frappe.response["filecontent"] = File.zip_files(files)
	frappe.response["type"] = "download"


@frappe.whitelist(methods=["GET"])
def get_spreadsheet_preview(name: str) -> dict:
	"""Return the first rows and columns of an .xlsx File's active sheet, and its total data rows and columns.

	`total_rows` is None when the sheet has more rows than shown but no stored size."""
	file = frappe.get_doc("File", name)
	file.check_permission("read")
	if file.get_extension()[1].lower() != ".xlsx":
		frappe.throw(_("Preview is only available for .xlsx files."))

	from xml.etree.ElementTree import ParseError
	from zipfile import BadZipFile

	try:
		return read_spreadsheet_preview(frappe.safe_encode(file.get_content()))
	except (BadZipFile, KeyError, OSError, ParseError):
		frappe.throw(_("This file can't be previewed."))


def read_spreadsheet_preview(content: bytes) -> dict:
	from io import BytesIO
	from zipfile import ZipFile

	from openpyxl import load_workbook

	uncompressed_size = sum(info.file_size for info in ZipFile(BytesIO(content)).infolist())
	if len(content) > MAX_SPREADSHEET_PREVIEW_SIZE or uncompressed_size > MAX_SPREADSHEET_UNCOMPRESSED_SIZE:
		frappe.throw(_("This file is too large to preview."))

	workbook = load_workbook(BytesIO(content), read_only=True, data_only=True)
	sheet = workbook.active
	rows = list(sheet.iter_rows(max_row=SPREADSHEET_PREVIEW_ROWS + 2, values_only=True))
	has_unknown_total = not sheet.max_row and len(rows) > SPREADSHEET_PREVIEW_ROWS + 1
	total_rows = None if has_unknown_total else max((sheet.max_row or len(rows)) - 1, 0)
	total_columns = sheet.max_column or max((len(row) for row in rows), default=0)
	workbook.close()
	return {
		"rows": [
			[get_preview_cell_text(value) for value in row[:SPREADSHEET_PREVIEW_COLUMNS]]
			for row in rows[: SPREADSHEET_PREVIEW_ROWS + 1]
		],
		"total_rows": total_rows,
		"total_columns": total_columns,
	}


def get_preview_cell_text(value) -> str:
	"""Show a date stored as midnight without its time."""
	from datetime import datetime, time

	if isinstance(value, datetime) and value.time() == time.min:
		return cstr(value.date())
	return cstr(value)
