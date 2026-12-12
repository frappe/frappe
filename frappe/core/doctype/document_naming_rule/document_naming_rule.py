# Copyright (c) 2020, Frappe Technologies and contributors
# License: MIT. See LICENSE

import frappe
from frappe import _
from frappe.model.document import Document
<<<<<<< HEAD
from frappe.model.naming import parse_naming_series
from frappe.utils.data import cint, evaluate_filters, get_link_to_form
=======
from frappe.model.naming import getseries, parse_naming_series
from frappe.utils.data import evaluate_filters
>>>>>>> 2008b97 (fix(naming): key naming rule counters per resolved prefix)


class DocumentNamingRule(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.core.doctype.document_naming_rule_condition.document_naming_rule_condition import (
			DocumentNamingRuleCondition,
		)
		from frappe.types import DF

		conditions: DF.Table[DocumentNamingRuleCondition]
		counter: DF.Int
		disabled: DF.Check
		document_type: DF.Link
		prefix: DF.Data
		prefix_digits: DF.Int
		priority: DF.Int
	# end: auto-generated types

	def validate(self):
		self.validate_fields_in_conditions()
		self.validate_duplicate()

	def clear_doctype_map(self):
		frappe.cache_manager.clear_doctype_map(self.doctype, self.document_type)

	def on_update(self):
		self.clear_doctype_map()

	def on_trash(self):
		self.clear_doctype_map()

	def validate_fields_in_conditions(self):
		if self.has_value_changed("document_type"):
			docfields = [x.fieldname for x in frappe.get_meta(self.document_type).fields]
			for condition in self.conditions:
				if condition.field not in docfields:
					frappe.throw(
						_("{0} is not a field of doctype {1}").format(
							frappe.bold(condition.field), frappe.bold(self.document_type)
						)
					)

	def validate_duplicate(self):
		if self.disabled or frappe.flags.in_fixtures:
			return

		candidates = frappe.get_all(
			self.doctype,
			filters={
				"document_type": self.document_type,
				"priority": cint(self.priority),
				"disabled": 0,
				"name": ("!=", self.name),
			},
			pluck="name",
		)
		if not candidates:
			return

		other_conditions = {name: set() for name in candidates}
		for d in frappe.get_all(
			"Document Naming Rule Condition",
			filters={"parent": ("in", candidates), "parenttype": self.doctype},
			fields=["parent", "field", "condition", "value"],
		):
			other_conditions[d.parent].add((d.field, d.condition, d.value))

		conditions = {(d.field, d.condition, d.value) for d in self.conditions}
		for name in candidates:
			if other_conditions[name] == conditions:
				frappe.throw(
					_("Document Naming Rule {0} already has the same priority and conditions").format(
						get_link_to_form(self.doctype, name)
					),
					title=_("Duplicate Naming Rule"),
				)

	def apply(self, doc):
		"""
		Apply naming rules for the given document. Will set `name` if the rule is matched.
		"""
		if self.conditions:
			if not evaluate_filters(
				doc, [(self.document_type, d.field, d.condition, d.value) for d in self.conditions]
			):
				return

		prefix = parse_naming_series(self.prefix, doc=doc)
		doc.name = prefix + getseries(prefix, self.prefix_digits)
