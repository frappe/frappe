from unittest.mock import patch

import frappe
from frappe.core.doctype.user.test_user import test_user
from frappe.desk.doctype.tag.tag import (
	DocTags,
	add_tag,
	check_user_tags,
	desk_tag_color,
	get_tag_colors,
	get_tags_for_app,
	update_document_tags,
)
from frappe.desk.form.load import get_docinfo
from frappe.desk.reportview import get_stats
from frappe.tests import IntegrationTestCase
from frappe.tests.test_model_utils import set_user


class TestTag(IntegrationTestCase):
	def setUp(self) -> None:
		frappe.db.delete("Tag")
		frappe.db.delete("Tag App")
		frappe.db.sql("UPDATE `tabDocType` set _user_tags=''")

	def test_tag_count_query(self):
		self.assertDictEqual(
			get_stats('["_user_tags"]', "DocType"),
			{"_user_tags": [["No Tags", frappe.db.count("DocType")]]},
		)
		add_tag("Standard", "DocType", "User")
		add_tag("Standard", "DocType", "ToDo")

		# count with no filter
		self.assertDictEqual(
			get_stats('["_user_tags"]', "DocType"),
			{"_user_tags": [["Standard", 2], ["No Tags", frappe.db.count("DocType") - 2]]},
		)

		# count with child table field filter
		self.assertDictEqual(
			get_stats(
				'["_user_tags"]',
				"DocType",
				filters='[["DocField", "fieldname", "like", "%last_name%"], ["DocType", "name", "like", "%use%"]]',
			),
			{"_user_tags": [["Standard", 1], ["No Tags", 0]]},
		)

	def test_get_tags(self):
		doc = frappe.get_doc({"doctype": "ToDo", "description": "tag test"}).insert()
		doctags = DocTags(doc.doctype)

		self.assertEqual(doc.get_tags(), [])

		doctags.add(doc.name, "tag1")
		doc.reload()
		self.assertEqual(doc.get_tags(), ["tag1"])

		doctags.add(doc.name, "tag2")
		doctags.add(doc.name, "tag3")
		doc.reload()
		self.assertEqual(doc.get_tags(), ["tag1", "tag2", "tag3"])

	def test_get_tags_legacy_leading_comma_format(self):
		"""Pre-v16 sites stored _user_tags with a leading comma
		(',tag1,tag2'). Untouched old documents can still carry that
		format after upgrading -- get_tags() must handle both without
		a data patch."""
		doc = frappe.get_doc({"doctype": "ToDo", "description": "legacy tag test"}).insert()
		frappe.db.set_value(doc.doctype, doc.name, "_user_tags", ",tag1,tag2,tag3", update_modified=False)
		doc.reload()
		self.assertEqual(doc.get_tags(), ["tag1", "tag2", "tag3"])

	def test_tag_filter_matches_exact_tag(self):
		check_user_tags("ToDo")
		tags_by_todo = {}
		for tags in (
			"Ward",
			"Ward,Urgent",
			",Urgent,Ward",
			"Ward 10",
			"Toward",
			"W_rd",
			"50% off",
			"500 off",
			None,
		):
			todo = frappe.get_doc({"doctype": "ToDo", "description": "exact tag filter test"}).insert()
			frappe.db.set_value("ToDo", todo.name, "_user_tags", tags, update_modified=False)
			tags_by_todo[todo.name] = tags

		def matched(operator, value):
			names = frappe.get_all(
				"ToDo",
				filters=[["_user_tags", operator, value], ["name", "in", list(tags_by_todo)]],
				pluck="name",
			)
			return {tags_by_todo[name] for name in names}

		everyone = set(tags_by_todo.values())
		with_ward = {"Ward", "Ward,Urgent", ",Urgent,Ward"}
		self.assertEqual(matched("=", "Ward"), with_ward)
		self.assertEqual(matched("!=", "Ward"), everyone - with_ward)
		self.assertEqual(matched("=", "W_rd"), {"W_rd"})
		self.assertEqual(matched("=", "50% off"), {"50% off"})


# CI sites may only have frappe installed; the second app only has to pass the installed check.
@patch("frappe.desk.doctype.tag.tag.get_installed_apps", return_value=["frappe", "app_b"])
class TestAppTags(IntegrationTestCase):
	def setUp(self) -> None:
		frappe.db.delete("Tag")
		frappe.db.delete("Tag App")
		self.user = self.enterContext(test_user(roles=[]))
		self.stranger = self.enterContext(test_user(roles=[]))
		self.enterContext(set_user(self.user.name))
		self.todo = frappe.get_doc({"doctype": "ToDo", "description": "app tags"}).insert()

	def tag(self, name):
		tag = frappe.get_doc("Tag", name)
		return tag.color, [row.app_name for row in tag.apps]

	def test_tag_keeps_first_colour_and_gains_apps(self, _):
		update_document_tags("ToDo", self.todo.name, "frappe", added=[{"name": " Urgent ", "color": "Red"}])
		other = frappe.get_doc({"doctype": "ToDo", "description": "other"}).insert()
		update_document_tags("ToDo", other.name, "app_b", added=[{"name": "Urgent", "color": "Blue"}])

		self.assertEqual(self.tag("Urgent"), ("Red", ["frappe", "app_b"]))
		other.reload()
		self.assertEqual(other.get_tags(), ["Urgent"])

	def test_tag_with_stale_app_row_gains_app(self, _):
		update_document_tags("ToDo", self.todo.name, "frappe", added=[{"name": "Stale"}])
		row = frappe.db.get_value("Tag App", {"parent": "Stale"})
		frappe.db.set_value("Tag App", row, "app_name", "uninstalled_app")

		other = frappe.get_doc({"doctype": "ToDo", "description": "other"}).insert()
		update_document_tags("ToDo", other.name, "app_b", added=[{"name": "Stale"}])
		self.assertEqual(self.tag("Stale"), ("Gray", ["uninstalled_app", "app_b"]))

	def test_app_row_added_without_tag_save(self, _):
		frappe.get_doc({"doctype": "Tag", "name": "Shared", "color": "Red"}).insert()
		modified = frappe.db.get_value("Tag", "Shared", "modified")
		DocTags("ToDo").ensure_tag("Shared", app="app_b")
		# No Tag save, so parallel requests that add apps do not conflict on the Tag row.
		self.assertEqual(frappe.db.get_value("Tag", "Shared", "modified"), modified)

		row = {"doctype": "Tag App", "parenttype": "Tag", "parentfield": "apps", "parent": "Shared"}
		frappe.get_doc({**row, "app_name": "app_b"}).db_insert(ignore_if_duplicate=True)
		self.assertEqual(self.tag("Shared"), ("Red", ["app_b"]))

	def test_tag_save_keeps_app_rows_added_after_load(self, _):
		frappe.get_doc({"doctype": "Tag", "name": "Shared", "color": "Red"}).insert()
		form = frappe.get_doc("Tag", "Shared")
		DocTags("ToDo").ensure_tag("Shared", app="app_b")
		form.color = "Blue"
		form.save()
		self.assertEqual(self.tag("Shared"), ("Blue", ["app_b"]))

	def test_desk_add_tag_has_no_app(self, _):
		add_tag("Desk Only", "ToDo", self.todo.name)
		# Desk stores the colour it already drew the tag in
		self.assertEqual(self.tag("Desk Only"), ("Green", []))

	def test_document_add_tag_uses_its_doctype_app(self, _):
		self.todo.add_tag("Code Tag")
		self.assertEqual(self.tag("Code Tag"), (desk_tag_color("Code Tag"), ["frappe"]))
		self.todo.add_tag("Red Code Tag", color="Red")
		self.assertEqual(self.tag("Red Code Tag"), ("Red", ["frappe"]))
		self.todo.add_tag("Other App Tag", app="app_b")
		self.assertEqual(self.tag("Other App Tag")[1], ["app_b"])

	def test_desk_add_tag_returns_stored_spelling(self, _):
		frappe.get_doc({"doctype": "Tag", "name": "Case Red", "color": "Red"}).insert()
		self.assertEqual(add_tag("case red", "ToDo", self.todo.name), "Case Red")
		self.assertEqual(self.todo.get_tags(), ["Case Red"])

	def test_desk_add_tag_keeps_a_tag_held_in_another_case(self, _):
		frappe.get_doc({"doctype": "Tag", "name": "Urgent", "color": "Red"}).insert()
		frappe.db.set_value("ToDo", self.todo.name, "_user_tags", "urgent", update_modified=False)
		add_tag("urgent", "ToDo", self.todo.name)
		self.assertEqual(self.todo.get_tags(), ["urgent"])
		self.assertFalse(
			frappe.db.exists("Comment", {"reference_name": self.todo.name, "comment_type": "Tag"})
		)

	def test_get_tags_for_app(self, _):
		update_document_tags(
			"ToDo",
			self.todo.name,
			"app_b",
			added=[{"name": "VIP", "color": "Amber"}, {"name": "Billing", "color": "Teal"}],
		)
		update_document_tags("ToDo", self.todo.name, "frappe", added=[{"name": "Internal"}])

		self.assertEqual(
			get_tags_for_app("app_b"),
			[{"name": "Billing", "color": "Teal"}, {"name": "VIP", "color": "Amber"}],
		)
		self.assertEqual(get_tags_for_app("app_b", "vi"), [{"name": "VIP", "color": "Amber"}])
		self.assertEqual(get_tags_for_app("app_b", limit=1), [{"name": "Billing", "color": "Teal"}])
		self.assertRaises(frappe.ValidationError, get_tags_for_app, "not_installed")

	def test_get_tag_colors(self, _):
		update_document_tags("ToDo", self.todo.name, "app_b", added=[{"name": "VIP", "color": "Red"}])
		add_tag("Desk Only", "ToDo", self.todo.name)
		frappe.get_doc({"doctype": "Tag", "name": "No Colour"}).insert()

		# Desk lists every tag, whatever its apps; a tag without colour is left out.
		self.assertEqual(get_tag_colors(), {"VIP": "Red", "Desk Only": "Green"})

	def test_update_document_tags_needs_write_permission(self, _):
		with set_user(self.stranger.name):
			self.assertRaises(
				frappe.PermissionError,
				update_document_tags,
				"ToDo",
				self.todo.name,
				"frappe",
				added=[{"name": "Urgent"}],
			)
		self.assertFalse(frappe.db.exists("Tag", "Urgent"))

	def test_invalid_tag_names(self, _):
		for name in ("", "  ", "a,b"):
			self.assertRaises(
				frappe.ValidationError,
				update_document_tags,
				"ToDo",
				self.todo.name,
				"frappe",
				added=[{"name": name}],
			)

	def test_tag_comments_in_docinfo(self, _):
		update_document_tags("ToDo", self.todo.name, "frappe", added=[{"name": "Urgent"}, {"name": "VIP"}])
		update_document_tags("ToDo", self.todo.name, "frappe", added=[{"name": "Urgent"}])
		result = update_document_tags("ToDo", self.todo.name, "frappe", removed=["vip"])
		self.assertEqual(result, "Urgent")

		get_docinfo(self.todo)
		logs = [(c.comment_type, c.content) for c in frappe.response["docinfo"].tag_logs]
		self.assertCountEqual(logs, [("Tag", "Urgent"), ("Tag", "VIP"), ("Tag Removed", "VIP")])
		self.assertEqual(frappe.response["docinfo"].tag_colors, {"Urgent": "Gray"})

	def test_tag_change_sends_doc_update(self, _):
		def doc_updates(**changes):
			with patch("frappe.publish_realtime") as publish:
				update_document_tags("ToDo", self.todo.name, "frappe", **changes)
			return [
				c
				for c in publish.call_args_list
				if c.args[0] == "doc_update" and c.kwargs.get("doctype") == "ToDo"
			]

		[sent] = doc_updates(added=[{"name": "Live"}])
		self.assertEqual(sent.kwargs["docname"], self.todo.name)
		# an unchanged tag list sends nothing, so open pickers do not reload for no reason
		self.assertEqual(doc_updates(added=[{"name": "live"}]), [])
		self.assertEqual(len(doc_updates(removed=["Live"])), 1)

	def test_tag_validation(self, _):
		tag = frappe.get_doc({"doctype": "Tag", "name": "Checked", "color": "Magenta"})
		self.assertRaises(frappe.ValidationError, tag.insert)

		tag = frappe.get_doc({"doctype": "Tag", "name": "Checked", "apps": [{"app_name": "not_installed"}]})
		self.assertRaises(frappe.ValidationError, tag.insert)

		tag = frappe.get_doc(
			{"doctype": "Tag", "name": "Checked", "apps": [{"app_name": "frappe"}, {"app_name": "frappe"}]}
		)
		self.assertRaises(frappe.ValidationError, tag.insert)
