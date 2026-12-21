# Copyright (c) 2021, Frappe Technologies and contributors
# License: MIT. See LICENSE

import json

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.modules.export_file import export_to_files


class FormTour(Document):
	_DOCTYPE_NAME = "Form Tour"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.desk.doctype.form_tour_step.form_tour_step import FormTourStep
		from frappe.types import DF

		dashboard_name: DF.Link | None
		first_document: DF.Check
		include_name_field: DF.Check
		is_standard: DF.Check
		list_name: DF.Literal[
			"List", "Report", "Dashboard", "Kanban", "Gantt", "Calendar", "File", "Image", "Inbox", "Map"
		]
		module: DF.Link | None
		new_document_form: DF.Check
		page_name: DF.Link | None
		page_route: DF.SmallText | None
		reference_doctype: DF.Link | None
		report_name: DF.Link | None
		save_on_complete: DF.Check
		steps: DF.Table[FormTourStep]
		title: DF.Data
		track_steps: DF.Check
		ui_tour: DF.Check
		view_name: DF.Literal["Workspaces", "List", "Form", "Tree", "Page"]
		workspace_name: DF.Link | None
	# end: auto-generated types

	def validate(self):
		if not self.ui_tour:
			return

		for step in self.steps:
			if step.ui_tour and not step.element_selector:
				frappe.throw(
					_("Row #{0}: {1} is required").format(
						step.idx, frappe.bold(_(step.meta.get_label("element_selector")))
					),
					frappe.MandatoryError,
				)

	def before_save(self):
		if self.ui_tour:
			self.page_route = json.dumps(self.get_page_route())
		if self.is_standard and not self.module:
			if self.workspace_name:
				self.module = frappe.db.get_value("Workspace", self.workspace_name, "module")
			elif self.dashboard_name:
				dashboard_doctype = frappe.db.get_value("Dashboard", self.dashboard_name, "module")
				self.module = frappe.db.get_value("DocType", dashboard_doctype, "module")
			else:
				self.module = "Desk"
		if not self.ui_tour:
			meta = frappe.get_meta(self.reference_doctype)
			for step in self.steps:
				if step.is_table_field and step.parent_fieldname:
					parent_field_df = meta.get_field(step.parent_fieldname)
					step.child_doctype = parent_field_df.options
					field_df = frappe.get_meta(step.child_doctype).get_field(step.fieldname)
					step.label = field_df.label
					step.fieldtype = field_df.fieldtype
				else:
					field_df = meta.get_field(step.fieldname)
					step.label = field_df.label
					step.fieldtype = field_df.fieldtype

	def get_page_route(self):
		view = self.view_name
		if view != "Form":
			self.new_document_form = 0
		if view != "Workspaces":
			self.workspace_name = ""
		if view != "List":
			self.list_name = ""
		if view != "Page":
			self.page_name = ""
		if view != "List" or self.list_name != "Report":
			self.report_name = ""
		if view != "List" or self.list_name != "Dashboard":
			self.dashboard_name = ""
		if view in ("Workspaces", "Page"):
			self.reference_doctype = ""

		if view == "Workspaces":
			if not self.workspace_name:
				return [view, "*"]
			if not frappe.db.get_value("Workspace", self.workspace_name, "public"):
				return [view, "private", self.workspace_name]
			return [view, self.workspace_name]

		if view == "List":
			if self.list_name == "File":
				return ["List", "File"]
			if self.reference_doctype:
				return [view, self.reference_doctype, self.list_name]
			if self.list_name == "Dashboard":
				return ["dashboard-view", self.dashboard_name or "*"]
			return [view, "*", self.list_name]

		if view == "Form":
			if not self.reference_doctype:
				return [view, "*", "new-*"] if self.new_document_form else [view, "*"]
			if frappe.get_meta(self.reference_doctype).issingle:
				return [view, self.reference_doctype, self.reference_doctype]
			if self.new_document_form:
				return [
					view,
					self.reference_doctype,
					"new-" + self.reference_doctype.lower().replace(" ", "-"),
				]
			return [view, self.reference_doctype]

		if view == "Page":
			return [self.page_name]

		return [view]

	def on_update(self):
		frappe.cache.delete_key("bootinfo")

		if frappe.conf.developer_mode and self.is_standard:
			export_to_files([["Form Tour", self.name]], self.module)

	def on_trash(self):
		frappe.cache.delete_key("bootinfo")


@frappe.whitelist(methods=["POST"])
def reset_tour(tour_name: str):
	frappe.only_for("System Manager")
	for user in frappe.get_all("User", pluck="name"):
		onboarding_status = frappe.parse_json(frappe.db.get_value("User", user, "onboarding_status"))
		onboarding_status.pop(tour_name, None)
		frappe.db.set_value(
			"User", user, "onboarding_status", frappe.as_json(onboarding_status), update_modified=False
		)
		frappe.cache.hdel("bootinfo", user)

	frappe.msgprint(_("Successfully reset onboarding status for all users."), alert=True)


@frappe.whitelist(methods=["POST"])
def update_user_status(value: str, step: str):
	from frappe.utils.telemetry import capture
	from frappe.utils.telemetry.pulse.names import CUSTOM, public_name

	step = frappe.parse_json(step)
	tour = frappe.parse_json(value)

	# a tour made on the site is named by its users, and so is a step's title: the event is named
	# for the tour and the step's place in it, which the site's database says, not the request
	if public_name("form_tours", step.parent) != CUSTOM:
		position = frappe.db.get_value("Form Tour Step", {"parent": step.parent, "title": step.title}, "idx")
		capture(
			"form_tour_step",
			app="frappe_ui_tours",
			properties={"tour": step.parent, "step": position, "is_completed": tour.is_completed},
		)
	frappe.db.set_value("User", frappe.session.user, "onboarding_status", value, update_modified=False)

	frappe.cache.hdel("bootinfo", frappe.session.user)


def get_onboarding_ui_tours():
	if not frappe.get_system_settings("enable_onboarding"):
		return []

	ui_tours = frappe.get_all("Form Tour", filters={"ui_tour": 1}, fields=["page_route", "name"])

	return [[tour.name, json.loads(tour.page_route)] for tour in ui_tours]
