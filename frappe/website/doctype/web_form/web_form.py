# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import json
import os
import re
from html import unescape
from typing import TYPE_CHECKING

import frappe
from frappe import _, scrub
from frappe.core.api.file import get_max_file_size
from frappe.core.doctype.doctype.doctype import HiddenAndMandatoryWithoutDefaultError
from frappe.core.doctype.file.utils import remove_file_by_url
from frappe.desk.form.meta import get_code_files_via_hooks
from frappe.modules.utils import export_module_json, get_doc_module
from frappe.permissions import check_doctype_permission, get_allowed_docs_for_doctype, get_user_permissions
from frappe.rate_limiter import rate_limit
from frappe.utils import cint, cstr, dict_with_keys, now_datetime, strip_html
from frappe.utils.caching import redis_cache
from frappe.utils.data import escape_html
from frappe.website.doctype.web_form.created_doctype import LAYOUT_FIELDTYPES, CreatedDocTypeMixin
from frappe.website.doctype.web_form_request.web_form_request import (
	get_web_form_request,
	get_web_form_request_query,
)
from frappe.website.utils import (
	abs_url,
	get_boot_data,
	get_comment_list,
	get_sidebar_items,
	validate_breadcrumbs,
)
from frappe.website.website_generator import WebsiteGenerator

if TYPE_CHECKING:
	from frappe.model.document import Document
	from frappe.website.doctype.web_form_request.web_form_request import WebFormRequest


class WebForm(CreatedDocTypeMixin, WebsiteGenerator):
	_DOCTYPE_NAME = "Web Form"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF
		from frappe.website.doctype.web_form_field.web_form_field import WebFormField
		from frappe.website.doctype.web_form_list_column.web_form_list_column import WebFormListColumn

		allow_comments: DF.Check
		allow_delete: DF.Check
		allow_edit: DF.Check
		allow_incomplete: DF.Check
		allow_multiple: DF.Check
		allow_print: DF.Check
		allowed_embedding_domains: DF.SmallText | None
		anonymous: DF.Check
		apply_document_permissions: DF.Check
		banner_image: DF.AttachImage | None
		breadcrumbs: DF.Code | None
		button_label: DF.Data | None
		client_script: DF.Code | None
		condition_json: DF.JSON | None
		created_new_doctype: DF.Check
		custom_css: DF.Code | None
		doc_type: DF.Link | None
		dynamic_filters_json: DF.JSON | None
		hide_footer: DF.Check
		hide_navbar: DF.Check
		introduction_text: DF.TextEditor | None
		is_standard: DF.Check
		key_required: DF.Check
		list_columns: DF.Table[WebFormListColumn]
		list_title: DF.Data | None
		login_required: DF.Check
		max_attachment_size: DF.Int
		meta_description: DF.SmallText | None
		meta_image: DF.AttachImage | None
		meta_title: DF.Data | None
		module: DF.Link | None
		print_format: DF.Link | None
		published: DF.Check
		route: DF.Data | None
		show_attachments: DF.Check
		show_list: DF.Check
		show_sidebar: DF.Check
		success_message: DF.Text | None
		success_title: DF.Data | None
		success_url: DF.Data | None
		title: DF.Data | None
		web_form_fields: DF.Table[WebFormField]
		website_sidebar: DF.Link | None
	# end: auto-generated types

	website = frappe._dict(no_cache=1)

	def before_insert(self):
		# the name comes from the title, before validate runs
		self.validate_title()

	def validate(self):
		self.clear_empty_introduction_text()
		self.validate_title()

		if not self.doc_type and not frappe.has_permission("DocType", "create"):
			frappe.throw(
				_("Select an existing DocType, or ask a System Manager to create this Web Form."),
				frappe.PermissionError,
				title=_("Not Permitted to Create DocType"),
			)

		before = self.get_doc_before_save()
		self.created_new_doctype = self.get_saved_created_new_doctype()
		self.is_created_doctype_deleted(refresh=True)
		if self.created_new_doctype and before and self.has_value_changed("doc_type"):
			frappe.throw(
				_("This Web Form created DocType {0}, so its DocType cannot be changed.").format(
					frappe.bold(before.doc_type)
				),
				title=_("DocType Cannot Be Changed"),
			)

		if not self.doc_type and before and before.doc_type:
			frappe.throw(_("Select a DocType"), frappe.MandatoryError, title=_("DocType Required"))

		if not self.doc_type or self.created_new_doctype:
			self.set_fieldnames()
			self.validate_defaults()

		if self.published and not self.doc_type and not self.needs_new_doctype():
			frappe.throw(_("Add a field before you publish this Web Form."), title=_("No Fields"))

		super().validate()

		if self.is_standard:
			self.validate_standard_module()

		if not self.module:
			self.module = (
				frappe.db.get_value("DocType", self.doc_type, "module") if self.doc_type else "Custom"
			)

		in_user_env = not (
			frappe.flags.in_install or frappe.flags.in_patch or frappe.in_test or frappe.flags.in_fixtures
		)
		if in_user_env and self.is_standard and not frappe.conf.developer_mode:
			# only published can be changed for standard web forms
			if self.has_value_changed("published"):
				published_value = self.published
				self.reload()
				self.published = published_value
			else:
				frappe.throw(_("You need to be in developer mode to edit a Standard Web Form"))

		self.set_access_flags()

		if self.success_url:
			self.success_url = abs_url(self.success_url)

		if not frappe.flags.in_import:
			self.validate_fields()
			self.warn_about_empty_pages()
			validate_breadcrumbs(self.breadcrumbs)

		self.validate_hidden_and_mandatory()
		self.validate_guest_key_link_fields()

	def after_insert(self):
		# DocType DDL commits, so it waits until the Web Form itself is valid
		if self.needs_new_doctype():
			self.create_new_doctype()

	def onload(self):
		super().onload()
		self.set_onload("created_doctype_deleted", self.is_created_doctype_deleted(refresh=True))

	def get_invalid_links(self, is_submittable=False, link_value_cache=None):
		# links are checked before validate()
		self.created_new_doctype = self.get_saved_created_new_doctype()
		deleted_doctype = self.is_created_doctype_deleted(refresh=True) and self.doc_type
		invalid_links, cancelled_links = super().get_invalid_links(is_submittable, link_value_cache)
		if deleted_doctype:
			# doc_type is locked and Recreate needs it, so it must not block the other settings
			self.doc_type = deleted_doctype
			invalid_links = [link for link in invalid_links if link[0] != "doc_type"]
		return invalid_links, cancelled_links

	@frappe.whitelist(methods=["POST"])
	def recreate_doctype(self):
		"""Deleting a DocType keeps its table, so the old records come back."""
		# the client sends its unsaved copy, and the DocType is built from the saved form
		self.reload()
		self.check_permission("write")
		frappe.has_permission("DocType", "create", throw=True)
		if self.is_created_doctype_deleted(refresh=True):
			self.validate_recreated_columns()
			self.create_new_doctype(keep_web_form=True, doctype_name=self.doc_type)

	def validate_title(self):
		if not (self.title or "").strip():
			frappe.throw(_("Give the web form a title"), title=_("Missing Title"))

	def set_access_flags(self):
		if not (self.login_required or self.key_required):
			self.allow_multiple = self.allow_edit = self.allow_delete = self.show_list = 0
		if self.allow_multiple:
			self.show_list = 1
		else:
			self.allow_delete = 0

	def clear_empty_introduction_text(self):
		if is_empty_html(self.introduction_text):
			self.introduction_text = ""

	def validate_guest_key_link_fields(self):
		if not is_guest_key_web_form(self):
			return

		for field in self.web_form_fields:
			if field.fieldtype != "Link" or not field.options:
				continue

			if not frappe.has_permission(field.options, "read", user="Guest"):
				frappe.throw(
					_("{0}: Link field cannot reference DocType {1} without Guest read permission").format(
						field.label, field.options
					)
				)

	def validate_fields(self):
		if self.created_new_doctype:
			# a restored form has no saved fields to compare
			if self.get_doc_before_save() and not self.is_created_doctype_deleted():
				self.validate_fieldtype_changes()
			return

		# a new DocType is made from these fields after save
		if not self.doc_type:
			return

		self.validate_fields_on_doctype(frappe.get_meta(self.doc_type))

	def warn_about_empty_pages(self):
		"""The portal skips a page with no visible fields and shows the rest of the form.
		An empty page only surprises the author, so report it and do not block the save."""
		if empty_pages := self.get_empty_pages():
			frappe.msgprint(
				_("The web form skips these pages, because they have no visible fields: {0}").format(
					", ".join(frappe.bold(escape_html(label)) for label in empty_pages)
				)
				+ "<br>"
				# an orange dialog on save reads as a failure unless it says otherwise
				+ _("The rest of the form is saved."),
				title=_("Empty Page"),
				indicator="orange",
			)

	def get_empty_pages(self):
		"""Labels of the empty pages. The first page always shows, so it is not checked."""
		pages = []
		# row 1 is page 1's own Page Break or one of its fields
		for df in self.web_form_fields[1:]:
			if df.fieldtype == "Page Break":
				pages.append({"label": df.label, "has_fields": False})
			elif pages and not df.hidden and df.fieldtype not in ("Section Break", "Column Break"):
				pages[-1]["has_fields"] = True

		return [
			page["label"] or _("Page {0}").format(i + 2)
			for i, page in enumerate(pages)
			if not page["has_fields"]
		]

	def validate_hidden_and_mandatory(self):
		if self.allow_incomplete:
			return
		for d in self.web_form_fields:
			if (d.hidden and d.reqd) and not (d.default or frappe.flags.in_migrate):
				frappe.throw(
					_("{0}: Field {1} in row {2} cannot be hidden and mandatory without default").format(
						self.name, d.label, d.idx
					),
					HiddenAndMandatoryWithoutDefaultError,
				)

	def raise_if_unpublished(self, allow_editors: bool = False):
		"""Unpublishing takes a web form offline for direct API calls too.
		`allow_editors` keeps reads open to its editors, for the preview."""
		if self.published or (allow_editors and self.has_permission("write")):
			return
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	def reset_field_parent(self):
		"""Convert link fields to select with names as options."""
		for df in self.web_form_fields:
			df.parent = self.doc_type

	# export
	def on_update(self):
		"""In developer mode, export a standard Web Form's JSON and create its .js and .py stubs."""
		if not (frappe.flags.in_import or self.flags.in_insert):
			if self.needs_new_doctype():
				self.create_new_doctype(keep_web_form=True)
			else:
				self.make_created_doctype_standard()
				self.sync_fields_to_doctype()

		path = export_module_json(self, self.is_standard, self.module)

		if path:
			# js
			if not os.path.exists(path + ".js"):
				with open(path + ".js", "w") as f:
					f.write(
						"""frappe.ready(function () {
	// bind events here
});
"""
					)

			# py
			if not os.path.exists(path + ".py"):
				with open(path + ".py", "w") as f:
					f.write(
						"""import frappe


def get_context(context):
	# do your magic here
	pass
"""
					)

	def clear_cache(self):
		frappe.cache.delete_key("bootinfo")
		frappe.db.after_commit.add(lambda: frappe.cache.delete_key("bootinfo"))
		frappe.db.after_rollback.add(lambda: frappe.cache.delete_key("bootinfo"))
		return super().clear_cache()

	def get_context(self, context):
		"""Build context to render the `web_form.html` template"""
		context.is_new = False
		context.in_edit_mode = False
		context.in_view_mode = False

		if frappe.form_dict.is_list:
			context.template = "website/doctype/web_form/templates/web_list.html"
		else:
			context.template = "website/doctype/web_form/templates/web_form.html"

		# By default, assume no delete permissions
		context.has_delete_permission = False
		web_form_request = self.get_web_form_request(
			frappe.form_dict.web_form_request_key,
			docname=frappe.form_dict.name,
			allow_used=bool(frappe.form_dict.name)
			or bool(self.allow_multiple)
			or bool(frappe.form_dict.is_list),
			in_preview=self.in_preview(),
		)

		# check permissions
		if frappe.form_dict.name:
			assert isinstance(frappe.form_dict.name, str | int)

			if frappe.session.user == "Guest" and (not web_form_request or self.login_required):
				frappe.throw(
					_("You need to be logged in to access this {0}.").format(self.doc_type),
					frappe.PermissionError,
				)

			if not frappe.db.exists(self.doc_type, frappe.form_dict.name):
				check_doctype_permission(self.doc_type)
				raise frappe.PageDoesNotExistError()

			if not web_form_request and not self.has_web_form_permission(
				self.doc_type, frappe.form_dict.name
			):
				check_doctype_permission(self.doc_type)
				frappe.throw(
					_("You don't have the permissions to access this document"), frappe.PermissionError
				)

			context.has_delete_permission = self.allow_delete and (
				bool(web_form_request)
				or frappe.has_permission(self.doc_type, "delete", frappe.form_dict.name)
			)

		if frappe.local.path == self.route:
			path = f"/{self.route}/list" if self.show_list else f"/{self.route}/new"
			self.redirect_to(path)

		if frappe.form_dict.is_list and not self.show_list:
			self.redirect_to(f"/{self.route}/new")

		if frappe.form_dict.is_edit and not self.allow_edit:
			context.in_view_mode = True
			self.redirect_to(f"/{self.route}/{frappe.form_dict.name}")

		if frappe.form_dict.is_edit:
			context.in_edit_mode = True

		if frappe.form_dict.is_read:
			context.in_view_mode = True

		context.allows_public_access = not (self.login_required or self.key_required)

		if (
			not frappe.form_dict.is_edit
			and not frappe.form_dict.is_read
			and self.allow_edit
			and frappe.form_dict.name
		):
			context.in_edit_mode = True
			self.redirect_to(f"/{frappe.local.path}/edit")

		if (
			frappe.session.user != "Guest"
			and self.login_required
			and not self.allow_multiple
			and not frappe.form_dict.name
			and not frappe.form_dict.is_list
			and not self.key_required
		):
			if name := self.get_user_response():
				context.in_view_mode = True
				self.redirect_to(f"/{self.route}/{name}")

		# Show new form when
		# - User is Guest
		# - Login not required
		# Key holders with a valid web_form_request are allowed to view, edit,
		# or list their bound document(s); don't bounce them back to /new.
		route_to_new = frappe.session.user == "Guest" or not self.login_required
		if not frappe.form_dict.is_new and route_to_new and not web_form_request:
			self.redirect_to(f"/{self.route}/new")

		self.reset_field_parent()

		# add keys from form_dict to context
		context.update(dict_with_keys(frappe.form_dict, ["is_list", "is_new", "is_edit", "is_read"]))

		for df in self.web_form_fields:
			if df.fieldtype == "Column Break":
				context.has_column_break = True
				break

		# load web form doc
		context.web_form_doc = self.as_dict(no_nulls=True)
		context.web_form_doc.update(
			dict_with_keys(context, ["is_list", "is_new", "in_edit_mode", "in_view_mode"])
		)

		if web_form_request:
			context.is_web_form_request = True
			context.web_form_request_key = web_form_request.key
			context.web_form_doc.is_web_form_request = True
			context.web_form_doc.web_form_request_key = web_form_request.key

		context.web_form_doc.in_preview = self.in_preview()
		if context.web_form_doc.in_preview:
			context.has_delete_permission = False
			context.web_form_doc.allow_delete = 0
		context.request_query = context.web_form_doc.request_query = self.get_request_query(
			context.get("web_form_request_key")
		)

		if self.show_sidebar and self.website_sidebar:
			context.sidebar_items = get_sidebar_items(self.website_sidebar)

		if frappe.form_dict.is_list:
			self.load_list_data(context)
		else:
			self.load_form_data(context, web_form_request)

		self.add_custom_context_and_script(context)
		self.load_translations(context)
		self.add_metatags(context)

		context.boot = get_boot_data()
		context.boot["link_title_doctypes"] = frappe.boot.get_link_title_doctypes()

		context.webform_banner_image = context.get("banner_image") or self.banner_image
		context.pop("banner_image", None)

	def add_metatags(self, context):
		description = self.meta_description

		if not description and self.introduction_text:
			description = self.introduction_text[:140]

		context.metatags = {
			"title": self.meta_title or self.title,
			"description": description,
			"image": self.meta_image,
		}

	def load_translations(self, context):
		messages = [
			"{0} if you are not redirected within {1} seconds",
			"← Back to upload files",
			"Are you sure you want to delete this record?",
			"Are you sure you want to discard the changes?",
			"Attach a web link",
			"Attach",
			"Attachments",
			"Camera",
			"Cancel",
			"Capture",
			"Click here",
			"Comments",
			("Confirm", "Title of confirmation dialog"),
			"Couldn't save, please check the data you have entered",
			"Create a new {0}",
			("Delete", "Button in web form"),
			"Deleted!",
			("Discard", "Button in web form"),
			"Discard?",
			"Drag and drop files here or upload from",
			"Drop files here",
			("Edit your response", "Button in web form"),
			("Edit", "Button in web form"),
			("Error", "Title of error message in web form"),
			"Following fields have missing values:",
			("Invalid values for fields", "Error message in web form"),
			"Link",
			"Link",
			"Load More",
			"Message",
			"Missing Values Required",
			"My Device",
			"New",
			"Next",
			"No {0} found",
			"No comments yet.",
			"No Images",
			("No", "Dismiss confirmation dialog"),
			"Not Saved",
			"Optimize",
			"Page {0} of {1}",
			"Preview",
			"Previous",
			"Private",
			"Public",
			("See previous responses", "Button in web form"),
			"Set all private",
			"Set all public",
			"Sr",
			"Start a new discussion",
			("Submit another response", "Button in web form"),
			("Submit", "Button in web form"),
			"Submitted",
			"Take Photo",
			"Thank you for spending your valuable time to fill this form",
			"Total Images",
			"Updated",
			"Upload",
			"Validation Error",
			("View your response", "Button in web form"),
			("Yes", "Approve confirmation dialog"),
			"Your form has been successfully updated",
			self.title,
			self.introduction_text,
			self.success_title,
			self.success_message,
			self.list_title,
			self.button_label,
			self.meta_title,
			self.meta_description,
		]

		for field in self.web_form_fields:
			messages.extend([field.label, field.description])
			if field.fieldtype == "Select" and field.options:
				messages.extend(field.options.split("\n"))

		for field in context.web_form_doc.get("web_form_fields", []):
			messages.extend(df.get("label") for df in field.get("fields") or [])

		# When at least one field in self.web_form_fields has fieldtype "Table" then add "No data" to messages
		if any(field.fieldtype == "Table" for field in self.web_form_fields):
			messages.extend(
				(
					"Move",
					"Insert Above",
					"Insert Below",
					"Duplicate",
					"Shortcuts",
					"Ctrl + Up",
					"Ctrl + Down",
					"ESC",
					"Editing Row",
					"Add / Remove Columns",
					"Fieldname",
					"Column Width",
					"Configure Columns",
					"Select Fields",
					"Select All",
					"Update",
					"Reset to default",
					"No Data",
					"Delete",
					"Delete All",
					"Add row",
					"Add Multiple",
					"Download",
					"of",
					"Upload",
					"Last",
					"First",
					"No.",
				)
			)
		# Phone Picker
		if any(field.fieldtype == "Phone" for field in self.web_form_fields):
			messages.append("Search for countries...")

		# Dates
		if any(field.fieldtype == "Date" for field in self.web_form_fields):
			messages.extend(("Now", "Today", "Date {0} must be in format: {1}", "{0} to {1}"))
		# Time
		if any(field.fieldtype == "Time" for field in self.web_form_fields):
			messages.append("Now")

		messages.extend(col.get("label") if col else "" for col in self.list_columns)

		translation_dict = {}
		for key in messages:
			if not key:
				continue

			if isinstance(key, tuple):
				msg, ctx = key
				# Use the original tuple as the key for backward compatibility
				translation_dict[f"{msg}:{ctx}"] = _(msg, context=ctx)
			else:
				translation_dict[key] = _(key)

		context.translated_messages = frappe.as_json(translation_dict)

	def load_list_data(self, context):
		if not self.list_columns:
			self.list_columns = get_in_list_view_fields(
				self.doc_type,
				self.name,
				web_form_request_key=context.get("web_form_request_key"),
			)
			context.web_form_doc.list_columns = self.list_columns

	def redirect_to(self, path: str):
		frappe.redirect(path + self.get_request_query())

	def in_preview(self) -> bool:
		"""An editor testing the form from the desk. Their submissions are checked but not saved."""
		return bool(cint(frappe.form_dict.get("preview"))) and self.has_permission("write")

	def get_request_query(self, key: str | None = None) -> str:
		query = get_web_form_request_query(key)
		# without the flag, the router cannot find an unpublished form
		if self.in_preview():
			query += ("&" if query else "?") + "preview=1"
		return query

	def get_user_response(self) -> str | None:
		condition_json = json.loads(self.condition_json) if self.condition_json else []
		condition_json.append(["owner", "=", frappe.session.user])
		names = frappe.get_all(self.doc_type, filters=condition_json, pluck="name", limit=1)
		return names[0] if names else None

	def get_web_form_request(
		self,
		key: str | None,
		*,
		docname: str | int | None = None,
		for_update=False,
		allow_used=False,
		in_preview=False,
	) -> "WebFormRequest | None":
		"""`in_preview` lets an editor open a new response without a key."""
		if key and not getattr(self, "key_required", False):
			return None
		web_form_request = get_web_form_request(
			self.name,
			key,
			for_update=for_update,
			required=getattr(self, "key_required", False) and not (in_preview and not key and not docname),
			allow_used=allow_used,
		)
		if web_form_request and docname and not web_form_request.has_reference(docname):
			# Reject docname-based access for documents not bound to this request.
			# For single-response forms the binding is pre-seeded or set on first
			# submission; for multi-response forms a row is appended per submission.
			# Without this check, a key holder could read, edit, or delete arbitrary
			# documents of the Web Form's DocType by supplying any docname.
			frappe.throw(_("Invalid Web Form Request"), frappe.PermissionError)
		return web_form_request

	def load_form_data(self, context, web_form_request=None):
		"""Load document `doc` and `layout` properties for template"""
		context.parents = []
		if self.show_list:
			context.parents.append(
				{
					"label": _(self.title),
					"route": f"{self.route}/list{context.request_query}",
				}
			)

		context.parents = self.get_parents(context)

		if self.breadcrumbs:
			context.parents = frappe.safe_eval(self.breadcrumbs, {"_": _})

		if self.show_list and frappe.form_dict.is_new:
			context.title = _("New {0}").format(_(context.title))

		context.has_header = (frappe.form_dict.name or frappe.form_dict.is_new) and (
			frappe.session.user != "Guest" or not self.login_required or context.is_web_form_request
		)

		if context.success_message:
			context.success_message = escape_html(context.success_message).replace("\n", "<br>")

		if not context.max_attachment_size:
			context.max_attachment_size = get_max_file_size() / 1024 / 1024

		web_form_request_key = web_form_request.key if web_form_request else None
		docname = frappe.form_dict.name

		# For Table fields, server-side processing for meta
		for field in context.web_form_doc.web_form_fields:
			if field.fieldtype == "Table":
				field.fields = get_in_list_view_fields(
					field.options,
					self.name,
					web_form_request_key,
					docname,
					allow_read_on_all_link_options=field.allow_read_on_all_link_options,
					apply_user_permissions=field.apply_user_permissions,
				)

			if field.fieldtype == "Table MultiSelect":
				field.fields = get_table_multiselect_fields(
					field.options,
					self.name,
					web_form_request_key,
					docname,
					field.allow_read_on_all_link_options,
					apply_user_permissions=field.apply_user_permissions,
				)

			if field.fieldtype == "Link":
				process_link_field(
					field,
					self.name,
					web_form_request_key,
					docname,
					allow_read_on_all_link_options=field.allow_read_on_all_link_options,
					apply_user_permissions=field.apply_user_permissions,
				)

		context.reference_doc = {}
		if web_form_request and frappe.form_dict.is_new:
			context.reference_doc.update(web_form_request.get_web_form_values())

		# load reference doc
		if frappe.form_dict.name:
			context.doc_name = frappe.form_dict.name
			reference_doc = frappe.get_doc(self.doc_type, context.doc_name)
			context.web_form_title = context.title
			context.title = (
				strip_html(frappe.cstr(reference_doc.get(reference_doc.meta.get_title_field())))
				or context.doc_name
			)
			reference_doc.add_seen()
			context.reference_doctype = reference_doc.doctype
			context.reference_name = reference_doc.name

			if self.show_attachments:
				context.attachments = self.get_webform_attachments(context)

			if self.allow_comments:
				context.comment_list = get_comment_list(reference_doc.doctype, reference_doc.name)

			doc_dict = reference_doc.copy_with_fieldlevel_read_permissions().as_dict(no_nulls=True)
			# A request key authorises access to the bound document without any
			# document permission check, so its holder must only ever see the
			# fields the Web Form itself exposes.
			if frappe.session.user == "Guest" or web_form_request:
				allowed_fields = {"name", "doctype", *(field.fieldname for field in self.web_form_fields)}
				context.reference_doc = {
					fieldname: doc_dict[fieldname] for fieldname in allowed_fields if fieldname in doc_dict
				}
			else:
				context.reference_doc = doc_dict

	def add_custom_context_and_script(self, context):
		"""Update context from module if standard and append script"""
		if self.is_standard:
			web_form_module = get_web_form_module(self)
			new_context = web_form_module.get_context(context)

			if new_context:
				context.update(new_context)

			js_path = os.path.join(os.path.dirname(web_form_module.__file__), scrub(self.name) + ".js")
			if os.path.exists(js_path):
				script = frappe.render_template(open(js_path).read(), context)

				for path in get_code_files_via_hooks(
					"webform_include_js", context.doc_type
				) + get_code_files_via_hooks("webform_include_js", "*"):
					custom_js = frappe.render_template(open(path).read(), context)
					script = "\n\n".join([script, custom_js])

				context.script = script

			css_path = os.path.join(os.path.dirname(web_form_module.__file__), scrub(self.name) + ".css")
			if os.path.exists(css_path):
				style = open(css_path).read()

				for path in get_code_files_via_hooks("webform_include_css", context.doc_type):
					custom_css = open(path).read()
					style = "\n\n".join([style, custom_css])

				context.style = style

	def get_parents(self, context):
		parents = None

		if context.is_list and not context.parents:
			parents = [{"title": _("My Account"), "name": "me"}]
		elif context.parents:
			parents = context.parents

		return parents

	def validate_submission(self, doc, uploaded_fields=None):
		"""Check the submitted values against the rules set on the Web Form itself.

		`reqd` and Data `options` on a Web Form Field row belong to the Web Form, not
		to the target DocType, so `doc.insert()` never looks at them. Without this the
		browser is the only thing enforcing them, which anyone can walk past by posting
		straight to `accept` -- guests included, since the endpoint allows them.
		"""
		if self.created_new_doctype:
			self.validate_fields_on_doctype(doc.meta)

		if not self.allow_incomplete:
			self.validate_mandatory(doc, uploaded_fields)

		self.validate_data_field_options(doc)
		self.validate_user_permitted_links(doc)

	def validate_fields_on_doctype(self, meta):
		"""Runs on save and on submission: a field deleted from Desk comes back on the next save
		of a form that created its DocType, and until then its answers would be dropped."""
		from frappe.model import display_fieldtypes

		missing = [
			escape_html(d.fieldname)
			for d in self.web_form_fields
			if d.fieldname
			and d.fieldtype not in (*display_fieldtypes, *LAYOUT_FIELDTYPES)
			and not meta.has_field(d.fieldname)
		]
		if missing:
			frappe.throw(
				_("Following fields are missing: {0}").format("<br>" + "<br>".join(missing)),
				title=_("Missing Fields"),
			)

	def validate_user_permitted_links(self, doc):
		meta = frappe.get_meta(self.doc_type)

		for field in self.web_form_fields:
			if not field.apply_user_permissions:
				continue

			if field.fieldtype == "Link":
				df = meta.get_field(field.fieldname)
				self.check_permitted_link(
					field.options, field.fieldname, df and df.ignore_user_permissions, [doc]
				)

			elif field.fieldtype in ("Table", "Table MultiSelect"):
				rows = doc.get(field.fieldname) or []
				for df in frappe.get_meta(field.options).get_link_fields():
					self.check_permitted_link(df.options, df.fieldname, df.ignore_user_permissions, rows)

	def check_permitted_link(self, link_doctype, fieldname, ignore_user_permissions, rows):
		if ignore_user_permissions or not (allowed := set(get_permitted_link_values(self, link_doctype))):
			return

		for row in rows:
			value = row.get(fieldname)
			if value and value not in allowed:
				frappe.throw(
					_("You are not allowed to select {0} {1}").format(_(link_doctype), frappe.bold(value)),
					frappe.PermissionError,
					title=_("Not Permitted"),
				)

	def validate_mandatory(self, doc, uploaded_fields=None):
		"""Validate mandatory web form fields.

		`uploaded_fields` are attach fields whose file is still being written, so the
		document does not carry their value yet.
		"""
		uploaded_fields = uploaded_fields or set()
		missing = [
			f
			for f in self.web_form_fields
			if f.reqd and f.fieldname not in uploaded_fields and doc.get(f.fieldname) in (None, [], "")
		]
		if missing:
			frappe.throw(
				_("Mandatory Information missing:")
				+ "<br><br>"
				+ "<br>".join(f"{d.label} ({d.fieldtype})" for d in missing)
			)

	def validate_data_field_options(self, doc):
		"""Validate fields the Web Form types as a phone number, Email, Name or URL.

		A Web Form row can carry a type its DocType field does not: the `Phone`
		fieldtype, or `Data` with `options`. `Document._validate_data_fields` reads the
		DocType's own meta, so it never sees either, and nothing checks these values
		unless we do it here.

		Types the DocType field already carries are left alone, so the document reports
		them itself and the message stays the same. The two spellings of a phone number
		get the check their DocType counterpart would get, not one merged check.
		"""
		from frappe.utils import (
			has_unsafe_url_scheme,
			split_emails,
			validate_email_address,
			validate_name,
			validate_phone_number,
			validate_phone_number_with_country_code,
			validate_url,
		)

		meta = frappe.get_meta(self.doc_type)

		for field in self.web_form_fields:
			value = doc.get(field.fieldname)
			if not value:
				continue

			df = meta.get_field(field.fieldname)

			if field.fieldtype == "Phone":
				if not (df and df.fieldtype == "Phone"):
					validate_phone_number_with_country_code(value, field.fieldname, _(field.label))
				continue

			if field.fieldtype != "Data" or not field.options:
				continue

			if df and df.fieldtype == "Data" and df.options == field.options:
				continue

			if field.options == "Email":
				for email_address in split_emails(value):
					validate_email_address(email_address, throw=True)

			elif field.options == "Name":
				validate_name(value, throw=True)

			elif field.options == "Phone":
				validate_phone_number(value, throw=True)

			elif field.options == "URL":
				validate_url(value, throw=True)
				if has_unsafe_url_scheme(value):
					frappe.throw(
						_("'{0}' is not a valid URL").format(frappe.bold(value)), title=_("Invalid URL")
					)

	def has_web_form_permission(self, doctype, name, ptype="read"):
		if frappe.session.user == "Guest":
			return False

		if self.apply_document_permissions:
			return frappe.get_lazy_doc(doctype, name).has_permission(permtype=ptype)

		# owner matches
		elif frappe.db.get_value(doctype, name, "owner") == frappe.session.user:
			return True

		elif frappe.has_website_permission(name, ptype=ptype, doctype=doctype):
			return True

		elif check_webform_perm(doctype, name):
			return True

		else:
			return False

	def get_webform_attachments(self, context):
		"""
		Returns permitted attachments for the webform.
		NOTE: At this point, `self.login_required` is True.
		"""
		from frappe.core.doctype.file.file import has_permission as has_file_permission

		def _add_attachment(attachment):
			"""Add attachment to the list."""
			return {
				"file_name": attachment.file_name,
				"file_url": attachment.file_url,
				"file_size": attachment.file_size,
			}

		attachments = frappe.get_all(
			"File",
			filters={
				"attached_to_name": context.reference_name,
				"attached_to_doctype": context.reference_doctype,
			},
			fields=[
				"is_private",
				"file_name",
				"file_url",
				"file_size",
				"owner",
				"attached_to_doctype",
				"attached_to_name",
			],
		)

		permitted_attachments = []
		for attachment in attachments:
			if not attachment.is_private:
				# Public attachments are always permitted
				permitted_attachments.append(_add_attachment(attachment))
				continue

			# Attachment is private. Check for file permission
			if has_file_permission(attachment, "read"):
				permitted_attachments.append(_add_attachment(attachment))

		return permitted_attachments


def process_link_field(
	field,
	web_form_name,
	web_form_request_key=None,
	docname=None,
	allow_read_on_all_link_options=False,
	apply_user_permissions=False,
):
	link_filters = field.get("link_filters")
	ignore_user_permissions = field.get("ignore_user_permissions")
	if field.get("doctype") == "Web Form Field":
		web_form_doctype = frappe.get_cached_doc("Web Form", web_form_name).doc_type
		docfield = frappe.get_meta(web_form_doctype).get_field(field.fieldname)
		link_filters = docfield.link_filters if docfield else None
		ignore_user_permissions = docfield.ignore_user_permissions if docfield else None

	field.fieldtype = "Autocomplete"
	field.options = get_link_options(
		web_form_name,
		field.options,
		allow_read_on_all_link_options,
		web_form_request_key=web_form_request_key,
		docname=docname,
		link_filters=link_filters,
		apply_user_permissions=apply_user_permissions,
		ignore_user_permissions=ignore_user_permissions,
	)
	return field


@frappe.whitelist(methods=["POST"])
def check_preview(web_form: str, data: str | dict, web_form_request_key: str | None = None) -> dict:
	"""Check a submission from ?preview=1 like `accept` does, but save nothing."""
	data = frappe._dict(frappe.parse_json(data))
	web_form = frappe.get_doc("Web Form", web_form)
	web_form.check_permission("write")

	if data.name and not web_form.allow_edit:
		frappe.throw(_("You are not allowed to update this Web Form Document"))

	web_form_request = web_form.get_web_form_request(
		web_form_request_key,
		docname=data.name,
		allow_used=bool(data.name) or bool(web_form.allow_multiple),
		in_preview=True,
	)
	frappe.flags.in_web_form = True
	doctype = web_form.doc_type
	meta = frappe.get_meta(doctype)
	doc = frappe.get_doc(doctype, data.name) if data.name else frappe.new_doc(doctype)
	if (
		data.name
		and not web_form_request
		and not web_form.has_web_form_permission(doctype, doc.name, "write")
	):
		doc.check_permission("write")

	uploaded_fields = set()
	for field in web_form.web_form_fields:
		fieldname = field.fieldname
		df = meta.get_field(fieldname)
		value = data.get(fieldname, "")
		if (
			df
			and df.fieldtype in ("Attach", "Attach Image")
			and value
			and "data:" in value
			and "base64" in value
		):
			uploaded_fields.add(fieldname)
			if not doc.name:
				doc.set(fieldname, "")
			continue
		doc.set(fieldname, value)

	if web_form_request:
		for fieldname, value in web_form_request.get_doc_values().items():
			if meta.has_field(fieldname):
				doc.set(fieldname, value)

	web_form.validate_submission(doc, uploaded_fields=uploaded_fields)
	check_preview_submission(doc, ignore_mandatory=bool(uploaded_fields) or web_form.allow_incomplete)
	return {}


def check_preview_submission(doc: "Document", ignore_mandatory: bool) -> None:
	"""Run what insert() or save() runs before the write, then roll back.
	Passwords and text editor images are skipped, since they are stored outside the row."""
	doc.flags.ignore_permissions = True
	doc.flags.ignore_mandatory = ignore_mandatory
	for d in [doc, *doc.get_all_children()]:
		d.flags.ignore_save_passwords = True
		d._extract_images_from_text_editor = lambda: None
	is_new = doc.is_new()
	if is_new:
		doc.set("__islocal", True)

	currently_saving = list(frappe.flags.currently_saving)
	frappe.db.savepoint("web_form_preview")
	try:
		doc._set_defaults()
		doc._restore_masked_fields_from_db()
		doc.set_user_and_timestamp()
		doc.set_docstatus()
		doc.check_if_latest()
		if is_new:
			doc._validate_links()
			doc.run_method("before_insert")
			doc.set_new_name()
			doc.set_parent_in_children()
		else:
			doc.set_unknown_children_as_new()
			doc.set_parent_in_children()
			doc.set_name_in_children()
			doc._validate_links()
		doc.flags.in_insert = is_new
		doc.run_before_save_methods()
		doc._validate()
	finally:
		doc.flags.in_insert = False
		frappe.db.rollback(save_point="web_form_preview")
		frappe.flags.currently_saving = currently_saving
		# a savepoint rollback keeps commit callbacks, such as notifications from hooks
		frappe.db.before_commit.reset()
		frappe.db.after_commit.reset()


def get_web_form_module(doc):
	if doc.is_standard:
		return get_doc_module(doc.module, doc.doctype, doc.name)


@frappe.whitelist(methods=["POST", "PUT"], allow_guest=True)
@rate_limit(key="web_form", limit=10, seconds=60)
def accept(web_form: str, data: str | dict, web_form_request_key: str | None = None):
	"""Save the web form"""
	data = frappe._dict(frappe.parse_json(data))

	files = []
	files_to_delete = []

	web_form = frappe.get_lazy_doc("Web Form", web_form)
	web_form.raise_if_unpublished()
	doctype = web_form.doc_type
	user = frappe.session.user
	web_form_request = web_form.get_web_form_request(
		web_form_request_key,
		docname=data.name,
		for_update=True,
		allow_used=bool(data.name) or bool(web_form.allow_multiple),
	)

	if web_form.login_required and frappe.session.user == "Guest":
		frappe.throw(_("You must login to use this form"))

	if web_form.anonymous and frappe.session.user != "Guest":
		frappe.session.user = "Guest"

	if data.name and not web_form.allow_edit:
		frappe.throw(_("You are not allowed to update this Web Form Document"))

	frappe.flags.in_web_form = True
	meta = frappe.get_meta(doctype)

	if data.name:
		# update
		doc = frappe.get_doc(doctype, data.name)
	else:
		# insert
		if (
			web_form.login_required
			and not web_form.anonymous
			and not web_form.allow_multiple
			and not web_form_request
			and web_form.get_user_response()
		):
			frappe.throw(_("You have already submitted a response to this form"))
		doc = frappe.new_doc(doctype)

	doc.flags.uploaded_by = user

	# Set ignore_mandatory flag if allow_incomplete is enabled
	if web_form.allow_incomplete:
		doc.flags.ignore_mandatory = True

	# set values
	for field in web_form.web_form_fields:
		fieldname = field.fieldname
		df = meta.get_field(fieldname)
		value = data.get(fieldname, "")

		if df and df.fieldtype in ("Attach", "Attach Image"):
			if value and "data:" in value and "base64" in value:
				files.append((fieldname, value))
				if not doc.name:
					doc.set(fieldname, "")
				continue

			elif not value and doc.get(fieldname):
				files_to_delete.append(doc.get(fieldname))

		doc.set(fieldname, value)

	if web_form_request:
		for fieldname, value in web_form_request.get_doc_values().items():
			if meta.has_field(fieldname):
				doc.set(fieldname, value)

	web_form.validate_submission(doc, uploaded_fields={fieldname for fieldname, _ in files})

	if doc.name:
		if web_form_request:
			# Access was granted by the request key (often as Guest), not by
			# Role Permissions on the target DocType. allow_edit is enforced
			# above when data.name is set.
			doc.save(ignore_permissions=True)
			if not web_form_request.first_used_on:
				web_form_request.first_used_on = now_datetime()
				web_form_request.save(ignore_permissions=True)
		elif web_form.has_web_form_permission(doctype, doc.name, "write"):
			# has_web_form_permission uses web-form rules (owner, website
			# permission, hooks) that are separate from Role Permissions.
			doc.save(ignore_permissions=True)
		else:
			# Standard DocType write permission applies.
			doc.save()

	else:
		# insert
		ignore_mandatory = True if (files or web_form.allow_incomplete) else False

		# login_required, key_required + valid web_form_request (for_update),
		# and allow_edit (updates) are enforced above; open forms allow Guest create.
		doc.insert(ignore_permissions=True, ignore_mandatory=ignore_mandatory)
		if web_form_request:
			web_form_request.append("references", {"link_doctype": doctype, "link_name": doc.name})
			if not web_form_request.first_used_on:
				web_form_request.first_used_on = now_datetime()
			# Request key validated above; Guest holders cannot save Web Form Request otherwise.
			web_form_request.save(ignore_permissions=True)

	# add files
	if files:
		for f in files:
			fieldname, filedata = f

			# remove earlier attached file (if exists)
			if doc.get(fieldname):
				remove_file_by_url(doc.get(fieldname), doctype=doctype, name=doc.name)

			# save new file
			filename, dataurl = filedata.split(",", 1)
			_file = frappe.get_doc(
				{
					"doctype": "File",
					"file_name": filename,
					"attached_to_doctype": doctype,
					"attached_to_name": doc.name,
					"content": dataurl,
					"decode": True,
				}
			)
			_file.save()

			# update values
			doc.set(fieldname, _file.file_url)

		# Persist attachment field URLs on a document already authorized above.
		doc.save(ignore_permissions=True)

	if files_to_delete:
		for f in files_to_delete:
			if f:
				remove_file_by_url(f, doctype=doctype, name=doc.name)

	if web_form.anonymous and frappe.session.user == "Guest" and user:
		frappe.session.user = user

	frappe.flags.web_form_doc = doc
	return doc.copy_with_fieldlevel_read_permissions()


@frappe.whitelist(methods=["POST", "DELETE"], allow_guest=True)
@rate_limit(key="web_form_name", limit=999, seconds=60)
def delete(web_form_name: str, docname: str | int, web_form_request_key: str | None = None):
	web_form: WebForm = frappe.get_lazy_doc("Web Form", web_form_name)
	web_form.raise_if_unpublished()
	web_form_request: "WebFormRequest | None" = web_form.get_web_form_request(
		web_form_request_key,
		docname=docname,
		for_update=True,
		allow_used=True,
	)

	if (
		not web_form.allow_delete
		or (frappe.session.user == "Guest" and web_form.login_required)
		or (frappe.session.user == "Guest" and not web_form_request)
	):
		frappe.throw(_("Not Allowed"), frappe.PermissionError)

	owner = frappe.db.get_value(web_form.doc_type, docname, "owner")
	if web_form_request or frappe.session.user == owner:
		if web_form_request:
			# Drop the matching reference row before deleting the bound document
			# so Frappe's link-integrity check doesn't block the cascade. If
			# delete_doc fails, the framework rolls back the transaction.
			web_form_request.remove(web_form_request.find_reference(docname))
			if not web_form_request.first_used_on:
				web_form_request.first_used_on = now_datetime()
			# Key binding to docname verified above; update references before cascade delete.
			web_form_request.save(ignore_permissions=True)

		# allow_delete, guest/login/key gating, and owner or key binding checked above.
		frappe.delete_doc(web_form.doc_type, docname, ignore_permissions=True)
	else:
		frappe.throw(_("Not Allowed"), frappe.PermissionError)


@frappe.whitelist(methods=["POST", "DELETE"], allow_website_user=True)
@rate_limit(key="web_form_name", limit=999, seconds=60)
def delete_multiple(web_form_name: str, docnames: str | list):
	web_form = frappe.get_lazy_doc("Web Form", web_form_name)
	web_form.raise_if_unpublished()

	docnames = frappe.parse_json(docnames)

	allowed_docnames = []
	restricted_docnames = []

	for docname in docnames:
		assert isinstance(docname, str | int)

		owner = frappe.db.get_value(web_form.doc_type, docname, "owner")
		if frappe.session.user == owner and web_form.allow_delete:
			allowed_docnames.append(docname)
		else:
			restricted_docnames.append(docname)

	for docname in allowed_docnames:
		# Only owner-owned docnames with allow_delete enabled reach this loop.
		frappe.delete_doc(web_form.doc_type, docname, ignore_permissions=True)

	if restricted_docnames:
		raise frappe.PermissionError(
			"You do not have permisssion to delete " + ", ".join(restricted_docnames)
		)


def check_webform_perm(doctype, name):
	doc = frappe.get_lazy_doc(doctype, name)
	if hasattr(doc, "has_webform_permission"):
		if doc.has_webform_permission():
			return True


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"], rate_limit=None)  # nosemgrep: guest-whitelisted-method  # fmt: skip
@frappe.read_only()
def get_web_form_filters(web_form_name: str):
	web_form = frappe.get_doc("Web Form", web_form_name)
	web_form.raise_if_unpublished(allow_editors=True)
	return [field for field in web_form.web_form_fields if field.show_in_filter]


@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep: guest-whitelisted-method
@rate_limit(key="web_form", limit=10, seconds=60)
@frappe.read_only()
def get_web_form_list(
	web_form: str,
	web_form_request_key: str,
	limit_start: int = 0,
	limit: int = 20,
	**kwargs,
) -> list[dict]:
	"""Return documents bound to a Web Form Request key for the list view.

	The key authorises read access to exactly the documents recorded in its
	``references`` child table — no more, no less.
	"""
	web_form_doc: WebForm = frappe.get_lazy_doc("Web Form", web_form)
	web_form_doc.raise_if_unpublished(allow_editors=True)
	if web_form_doc.login_required and frappe.session.user == "Guest":
		frappe.throw(_("You must login to use this form"), frappe.PermissionError)

	if not web_form_doc.show_list:
		frappe.throw(_("Not permitted"), frappe.PermissionError)

	web_form_request: "WebFormRequest | None" = web_form_doc.get_web_form_request(
		web_form_request_key,
		allow_used=True,
	)
	if not web_form_request:
		frappe.throw(_("Invalid Web Form Request"), frappe.PermissionError)

	reference_names = [row.link_name for row in web_form_request.references]
	if not reference_names:
		return []

	meta = frappe.get_meta(web_form_doc.doc_type)
	filters = {}
	for fieldname, raw_value in kwargs.items():
		if not meta.has_field(fieldname):
			continue
		try:
			filters[fieldname] = json.loads(raw_value)
		except (TypeError, ValueError):
			filters[fieldname] = raw_value

	filters["name"] = ["in", reference_names]

	fields = get_web_form_list_fields(web_form_doc, web_form_request_key)

	return frappe.get_list(
		web_form_doc.doc_type,
		fields=fields,
		filters=filters,
		limit_start=cint(limit_start),
		limit_page_length=min(cint(limit), 100),
		# Valid key + show_list verified above; filters restrict to request references.
		ignore_permissions=True,
		order_by="creation desc",
		distinct=True,
	)


@frappe.whitelist(methods=["GET", "POST"], allow_website_user=True)
def get_list_data(
	doctype: str,
	txt: str | None = None,
	limit_start: int = 0,
	fields: list | None = None,
	cmd: str | None = None,
	limit: int = 20,
	web_form_name: str | None = None,
	**kwargs,
):
	"""Return the rows of a Web Form's list view."""
	from frappe.model.document import get_controller

	limit_start = cint(limit_start)

	if frappe.is_table(doctype):
		frappe.throw(_("Child DocTypes are not allowed"), title=_("Invalid DocType"))

	if not txt and frappe.form_dict.search:
		txt = frappe.form_dict.search
		del frappe.form_dict["search"]

	controller = get_controller(doctype)
	meta = frappe.get_meta(doctype)

	filters = prepare_filters(doctype, controller, kwargs)
	list_context = get_list_context(frappe._dict(), doctype, web_form_name)

	if list_context.filters:
		filters.update(list_context.filters)

	if web_form_name:
		dynamic_filters = get_dynamic_filters(web_form_name)
		if dynamic_filters:
			filters.update(dynamic_filters)

	_get_list = list_context.get_list or get_list

	kwargs = dict(
		doctype=doctype,
		txt=txt,
		filters=filters,
		limit_start=limit_start,
		limit_page_length=limit,
		order_by=list_context.order_by or "creation desc",
	)

	# allow guest if flag is set
	if not list_context.get_list and (list_context.allow_guest or meta.allow_guest_to_view):
		kwargs["ignore_permissions"] = True

	return _get_list(**kwargs)


def prepare_filters(doctype, controller, kwargs):
	for key in kwargs.keys():
		try:
			kwargs[key] = json.loads(kwargs[key])
		except ValueError:
			pass
	filters = frappe._dict(kwargs)
	meta = frappe.get_meta(doctype)

	if hasattr(controller, "website") and controller.website.get("condition_field"):
		filters[controller.website["condition_field"]] = 1
	elif meta.is_published_field:
		filters[meta.is_published_field] = 1

	# filter the filters to include valid fields only
	from frappe.model.meta import DEFAULT_FIELD_LABELS

	for fieldname in list(filters.keys()):
		# add a check for default fields, as they are not present in meta.fields
		if not meta.has_field(fieldname) and fieldname not in DEFAULT_FIELD_LABELS.keys():
			del filters[fieldname]

	return filters


def get_list_context(context, doctype, web_form_name=None):
	from frappe.modules import load_doctype_module

	list_context = context or frappe._dict()
	meta = frappe.get_meta(doctype)

	def update_context_from_module(module, list_context):
		# call the user defined method `get_list_context`
		# from the python module
		if hasattr(module, "get_list_context"):
			out = frappe._dict(module.get_list_context(list_context) or {})
			if out:
				list_context = out
		return list_context

	# get context from the doctype module
	if not meta.custom:
		# custom doctypes don't have modules
		module = load_doctype_module(doctype)
		list_context = update_context_from_module(module, list_context)

	# get context for custom webform
	if meta.custom and web_form_name:
		webform_list_contexts = frappe.get_hooks("webform_list_context")
		if webform_list_contexts and not frappe.get_doc("Module Def", meta.module).custom:
			out = frappe._dict(frappe.get_attr(webform_list_contexts[0])(meta.module) or {})
			if out:
				list_context = out

	# get context from web form module
	if web_form_name:
		web_form = frappe.get_lazy_doc("Web Form", web_form_name)
		list_context = update_context_from_module(get_web_form_module(web_form), list_context)

	return list_context


def get_list(
	doctype,
	txt,
	filters,
	limit_start,
	limit_page_length=20,
	ignore_permissions=False,
	fields=None,
	order_by=None,
	or_filters=None,
):
	meta = frappe.get_meta(doctype)
	if not filters:
		filters = []

	distinct = False
	if not fields:
		fields = "*"
		distinct = True

	if or_filters is None:
		or_filters = []

	if txt:
		if meta.search_fields:
			or_filters.extend(
				[doctype, f, "like", "%" + txt + "%"]
				for f in meta.get_search_fields()
				if f == "name"
				or meta.get_field(f).fieldtype
				in ("Autocomplete", "Data", "Text", "Small Text", "Text Editor")
			)
		else:
			if isinstance(filters, dict):
				filters["name"] = ("like", "%" + txt + "%")
			else:
				filters.append([doctype, "name", "like", "%" + txt + "%"])

	return frappe.get_list(
		doctype,
		fields=fields,
		filters=filters,
		or_filters=or_filters,
		limit_start=limit_start,
		limit_page_length=limit_page_length,
		ignore_permissions=ignore_permissions,
		order_by=order_by,
		distinct=distinct,
	)


def get_dynamic_filters(web_form_name):
	"""Evaluate dynamic filter expressions from Web Form.
	Uses same safe_eval + get_workflow_safe_globals pattern as Workflow."""
	from frappe.model.workflow import get_workflow_safe_globals

	web_form = frappe.get_cached_doc("Web Form", web_form_name)

	if not web_form.dynamic_filters_json:
		return None

	dynamic_filters = json.loads(web_form.dynamic_filters_json)
	if not dynamic_filters:
		return None

	safe_globals = get_workflow_safe_globals()
	safe_globals["frappe"]["defaults"] = frappe._dict(
		get_user_default=frappe.defaults.get_user_default,
		get_global_default=frappe.defaults.get_global_default,
	)

	evaluated = {}
	for f in dynamic_filters:
		try:
			value = frappe.safe_eval(f[3], safe_globals)
			evaluated[f[1]] = [f[2], value]
		except Exception as e:
			frappe.throw(
				_("Invalid expression in Web Form Dynamic Filter for {0}: {1}").format(f[1], str(e)),
				title=_("Dynamic Filter Error"),
			)

	return evaluated


@frappe.whitelist(allow_guest=True, methods=["GET", "POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(key="web_form_name", limit=30, seconds=60)
@frappe.read_only()
def get_form_data(
	doctype: str,
	docname: str | None = None,
	web_form_name: str | None = None,
	web_form_request_key: str | None = None,
):
	web_form = frappe.get_doc("Web Form", web_form_name)
	web_form.raise_if_unpublished(allow_editors=True)

	if doctype != web_form.doc_type:
		frappe.throw(_("Not Permitted"), frappe.PermissionError)

	if web_form.login_required and frappe.session.user == "Guest":
		frappe.throw(_("Not Permitted"), frappe.PermissionError)

	if getattr(web_form, "key_required", False):
		web_form.get_web_form_request(
			web_form_request_key,
			docname=docname,
			allow_used=True,
		)

	out = frappe._dict()
	out.web_form = web_form

	if frappe.session.user != "Guest" and not docname and not web_form.allow_multiple:
		docname = frappe.db.get_value(doctype, {"owner": frappe.session.user}, "name")

	if docname:
		if not frappe.db.exists(doctype, docname) or not web_form.has_web_form_permission(
			doctype, docname, ptype="read"
		):
			frappe.throw(_("Not permitted"), frappe.PermissionError)

		out.doc = frappe.get_doc(doctype, docname).copy_with_fieldlevel_read_permissions()

	# For Table fields, server-side processing for meta
	for field in out.web_form.web_form_fields:
		if field.fieldtype == "Table":
			field.fields = get_in_list_view_fields(
				field.options,
				web_form_name,
				web_form_request_key,
				docname,
				allow_read_on_all_link_options=field.allow_read_on_all_link_options,
				apply_user_permissions=field.apply_user_permissions,
			)
			out.update({field.fieldname: field.fields})

		if field.fieldtype == "Table MultiSelect":
			field.fields = get_table_multiselect_fields(
				field.options,
				web_form_name,
				web_form_request_key,
				docname,
				field.allow_read_on_all_link_options,
				apply_user_permissions=field.apply_user_permissions,
			)

		if field.fieldtype == "Link":
			process_link_field(
				field,
				web_form_name,
				web_form_request_key,
				docname,
				allow_read_on_all_link_options=field.allow_read_on_all_link_options,
				apply_user_permissions=field.apply_user_permissions,
			)

	return out


def get_web_form_list_fields(web_form_doc: "WebForm", web_form_request_key: str | None = None) -> list[str]:
	if web_form_doc.list_columns:
		fields = [col.fieldname for col in web_form_doc.list_columns]
	else:
		fields = [
			col["fieldname"]
			for col in get_in_list_view_fields(web_form_doc.doc_type, web_form_doc.name, web_form_request_key)
		]

	if "name" not in fields:
		fields.insert(0, "name")

	return fields


def get_in_list_view_fields(
	doctype,
	web_form_name=None,
	web_form_request_key=None,
	docname=None,
	allow_read_on_all_link_options=False,
	apply_user_permissions=False,
):
	meta = frappe.get_meta(doctype)
	fields = []

	if meta.title_field:
		fields.append(meta.title_field)
	else:
		fields.append("name")

	if meta.has_field("status"):
		fields.append("status")

	fields += [df.fieldname for df in meta.fields if df.in_list_view and df.fieldname not in fields]

	def get_field_df(fieldname):
		if fieldname == "name":
			# these dfs also back the editable Table child-row grids, where name is not user-settable
			return {"label": "Name", "fieldname": "name", "fieldtype": "Data", "hidden": 1}

		df = meta.get_field(fieldname).as_dict()
		if df.get("options") and df.get("fieldtype") == "Link":
			process_link_field(
				df,
				web_form_name,
				web_form_request_key,
				docname,
				allow_read_on_all_link_options=allow_read_on_all_link_options,
				apply_user_permissions=apply_user_permissions,
			)
		return df

	return [get_field_df(f) for f in fields]


def get_table_multiselect_fields(
	child_doctype,
	web_form_name=None,
	web_form_request_key=None,
	docname=None,
	allow_read_on_all=False,
	apply_user_permissions=False,
):
	"""Not get_in_list_view_fields(): it drops non-list-view fields and turns Link into
	Autocomplete, but the control needs the raw Link.
	"""
	try:
		meta = frappe.get_meta(child_doctype)
	except frappe.DoesNotExistError:
		# a stale field whose child table was deleted must not take the whole form down
		return []

	link_field = next((df for df in meta.fields if df.fieldtype == "Link"), None)
	if not link_field:
		return []

	df = link_field.as_dict()
	if web_form_name:
		df.link_options = get_link_options(
			web_form_name,
			df.options,
			allow_read_on_all,
			web_form_request_key,
			docname,
			apply_user_permissions=apply_user_permissions,
			ignore_user_permissions=df.ignore_user_permissions,
		)
	return [df]


def is_guest_key_web_form(web_form):
	return cint(web_form.key_required) and not cint(web_form.login_required)


def ensure_guest_key_link_doctype_allowed(web_form, link_doctype):
	if not is_guest_key_web_form(web_form):
		return

	if not frappe.has_permission(link_doctype, "read", user="Guest"):
		frappe.throw(
			_("You don't have permission to access the {0} DocType.").format(link_doctype),
			frappe.PermissionError,
		)


def has_link_option(fields, doctype):
	for f in fields:
		if f.options == doctype:
			return True
		if f.fieldtype in ("Table", "Table MultiSelect") and f.options:
			child_doctype = f.options
			if not isinstance(child_doctype, str) or not child_doctype.strip():
				continue
			try:
				child_table_fields = frappe.get_meta(child_doctype).fields
			except Exception:
				continue
			for child_field in child_table_fields:
				if getattr(child_field, "options", None) == doctype:
					return True
	return False


def get_link_options(
	web_form_name,
	doctype,
	allow_read_on_all_link_options=False,
	web_form_request_key=None,
	docname=None,
	link_filters=None,
	apply_user_permissions=False,
	ignore_user_permissions=False,
):
	web_form: WebForm = frappe.get_cached_doc("Web Form", web_form_name)

	if web_form.login_required and frappe.session.user == "Guest":
		frappe.throw(_("You must be logged in to use this form."), frappe.PermissionError)
	if getattr(web_form, "key_required", False):
		web_form.get_web_form_request(
			web_form_request_key,
			allow_used=True,
			in_preview=web_form.in_preview(),
		)

	ensure_guest_key_link_doctype_allowed(web_form, doctype)

	web_form.raise_if_unpublished(allow_editors=True)
	if not has_link_option(web_form.web_form_fields, doctype):
		frappe.throw(
			_("You don't have permission to access the {0} DocType.").format(doctype),
			frappe.PermissionError,
		)

	# a web form field can link a different doctype than the docfield whose filters it inherits
	filters = [
		link_filter
		for link_filter in json.loads(link_filters or "[]")
		if link_filter[0] == doctype and not frappe.cstr(link_filter[3]).startswith("eval:")
	]
	if web_form.login_required and not allow_read_on_all_link_options:
		filters.append(["owner", "=", frappe.session.user])
	if (
		apply_user_permissions
		and not ignore_user_permissions
		and (allowed_docs := get_permitted_link_values(web_form, doctype))
	):
		filters.append(["name", "in", allowed_docs])

	fields = ["name as value"]

	meta = frappe.get_meta(doctype)
	show_title_field = meta.title_field and meta.show_title_field_in_link

	if show_title_field:
		fields.append(f"{meta.title_field} as label")

	link_options = frappe.get_all(doctype, filters=filters, fields=fields)

	# the portal matches with `value.toLowerCase()`, which throws on an autoincrement name or
	# a numeric title field. cstr, not str, so a missing title stays ""
	for row in link_options:
		row.value = cstr(row.value)
		if show_title_field:
			row.label = cstr(row.label)

	if show_title_field:
		if meta.translated_doctype:
			# Translate the labels if "Translate Link Fields" is enabled
			link_options = [{"value": row.value, "label": _(row.label)} for row in link_options]

		return json.dumps(link_options, default=str)
	else:
		if meta.translated_doctype:
			# Add `label` as the translated name if "Translate Link Fields" is enabled
			return [{"value": row.value, "label": _(row.value)} for row in link_options]

		# Use the actual names as options without labels
		return "\n".join([doc.value for doc in link_options])


def get_permitted_link_values(web_form, link_doctype):
	"""Names of `link_doctype` the session user's User Permissions allow on this web form.

	Empty when none apply, which means no restriction."""
	return get_allowed_docs_for_doctype(
		get_user_permissions(frappe.session.user).get(link_doctype, []), web_form.doc_type
	)


BLANK_EDITOR_TAGS = set(
	"p br div span a blockquote pre code sub sup h1 h2 h3 h4 h5 h6 ul ol li strong b em i u s".split()
)


def is_empty_html(text: str | None) -> bool:
	"""True when the HTML has no text and only text-formatting tags."""
	text = text or ""
	tags = {tag.lower() for tag in re.findall(r"<\s*/?\s*([a-zA-Z][a-zA-Z0-9]*)", text)}
	return not unescape(strip_html(text)).strip() and tags <= BLANK_EDITOR_TAGS


WEB_FORM_ROUTE_FIELDS = [
	"name",
	"title",
	"route",
	"modified",
	"module",
	"doc_type",
	"key_required",
	"allow_edit",
]


@redis_cache(ttl=60 * 60)
def get_published_web_forms() -> list[dict]:
	return frappe.get_all("Web Form", WEB_FORM_ROUTE_FIELDS, {"published": 1})


def get_previewable_web_forms() -> list[dict]:
	"""Unpublished web forms the user can edit, served only to the desk preview.
	Not cached, since the result depends on the user."""
	if not cint(frappe.form_dict.get("preview")) or not frappe.has_permission("Web Form", "write"):
		return []

	return [
		d
		for d in frappe.get_all("Web Form", WEB_FORM_ROUTE_FIELDS, {"published": 0})
		if frappe.has_permission("Web Form", "write", d.name)
	]
