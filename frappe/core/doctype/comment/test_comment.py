# Copyright (c) 2019, Frappe Technologies and Contributors
# License: MIT. See LICENSE
import json

import frappe
from frappe.core.doctype.comment.comment import (
	MAX_COMMENT_CHAIN_DEPTH,
	get_document_comments,
	get_permission_query_conditions,
)
from frappe.desk.form.activity import get_activity_timeline
from frappe.desk.form.load import add_comments, get_comments
from frappe.permissions import add_permission, reset_perms
from frappe.templates.includes.comments.comments import add_comment
from frappe.tests import IntegrationTestCase
from frappe.tests.test_helpers import setup_for_tests
from frappe.tests.test_model_utils import set_user
from frappe.utils import get_user_by_email

EXTRA_TEST_RECORD_DEPENDENCIES = ["Web Page"]


class TestComment(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_for_tests()

	def test_comment_creation(self):
		test_doc = frappe.get_doc(doctype="ToDo", description="test")
		test_doc.insert()
		comment = test_doc.add_comment("Comment", "test comment")

		test_doc.reload()

		# check if updated in _comments cache
		self.assertEqual(json.loads(test_doc.get("_comments")), [{"name": comment.name}])

		# Check comment count
		counts = frappe.get_all("ToDo", {"name": test_doc.name}, ["*"], with_comment_count=True)
		self.assertEqual(counts[0]._comment_count, 1)

		# an entry cached with the full preview is cut to its name on the next write
		frappe.db.set_value(
			"ToDo",
			test_doc.name,
			"_comments",
			json.dumps([{"comment": "an old full length preview", "by": "a@example.com", "name": "old"}]),
			update_modified=False,
		)
		comment = test_doc.add_comment("Comment", "test comment")

		comments = json.loads(frappe.db.get_value("ToDo", test_doc.name, "_comments"))
		self.assertEqual(comments, [{"name": "old"}, {"name": comment.name}])

		counts = frappe.get_all("ToDo", {"name": test_doc.name}, ["*"], with_comment_count=True)
		self.assertEqual(counts[0]._comment_count, 2)

		# check document creation
		comment_1 = frappe.get_all(
			"Comment",
			fields=["*"],
			filters=dict(reference_doctype=test_doc.doctype, reference_name=test_doc.name),
		)[0]

		self.assertEqual(comment_1.content, "test comment")

	# test via blog
	def test_public_comment(self):
		test_blog = frappe.get_doc("Test Blog Post", "_Test Blog Post 1")

		frappe.db.delete("Comment", {"reference_doctype": "Test Blog Post"})
		add_comment_args = {
			"comment": "Good comment with 10 chars",
			"comment_email": "test@test.com",
			"comment_by": "Good Tester",
			"reference_doctype": test_blog.doctype,
			"reference_name": test_blog.name,
			"route": f"blog/{test_blog.doctype}/{test_blog.name}",
		}
		add_comment(**add_comment_args)

		self.assertEqual(
			frappe.get_all(
				"Comment",
				fields=["*"],
				filters=dict(reference_doctype=test_blog.doctype, reference_name=test_blog.name),
			)[0].published,
			1,
		)

		frappe.db.delete("Comment", {"reference_doctype": "Test Blog Post"})

		add_comment_args.update(comment="pleez vizits my site http://mysite.com", comment_by="bad commentor")
		add_comment(**add_comment_args)

		self.assertEqual(
			len(
				frappe.get_all(
					"Comment",
					fields=["*"],
					filters=dict(reference_doctype=test_blog.doctype, reference_name=test_blog.name),
				)
			),
			0,
		)

		# test for filtering html and css injection elements
		frappe.db.delete("Comment", {"reference_doctype": "Test Blog Post"})

		add_comment_args.update(comment="<script>alert(1)</script>Comment", comment_by="hacker")
		add_comment(**add_comment_args)
		self.assertEqual(
			frappe.get_all(
				"Comment",
				fields=["content"],
				filters=dict(reference_doctype=test_blog.doctype, reference_name=test_blog.name),
			)[0]["content"],
			"Comment",
		)

		test_blog.delete()

	def test_guest_sees_published_website_comments(self):
		"""Visibility here is the `published` flag, not desk read on the page."""
		from frappe.website.utils import get_comment_list

		web_page = frappe.get_doc("Web Page", "test-web-page-1")
		comment = frappe.get_doc(
			doctype="Comment",
			comment_type="Comment",
			content="public comment",
			comment_email="test@test.com",
			comment_by="Good Tester",
			published=1,
			reference_doctype="Web Page",
			reference_name=web_page.name,
		).insert(ignore_permissions=True)

		with set_user("Guest"):
			visible = [c["name"] for c in get_comment_list("Web Page", web_page.name)]

		self.assertIn(comment.name, visible)

	def test_portal_mails_match_the_whole_address(self):
		from frappe.core.doctype.user.test_user import test_user
		from frappe.website.utils import get_comment_list

		web_page = frappe.get_doc("Web Page", "test-web-page-1")

		def make_mail(recipients):
			return frappe.get_doc(
				doctype="Communication",
				communication_type="Communication",
				content=f"mail to {recipients}",
				recipients=recipients,
				reference_doctype="Web Page",
				reference_name=web_page.name,
			).insert(ignore_permissions=True)

		with test_user(email="ann_portal@example.com", roles=[], generated_id=True) as user:
			to_user = make_mail("Ann <ann_portal@example.com>")
			to_other = make_mail("joann_portal@example.com")

			with set_user(user.name):
				visible = [c["name"] for c in get_comment_list("Web Page", web_page.name)]

		self.assertIn(to_user.name, visible)
		self.assertNotIn(to_other.name, visible)

		to_guest = make_mail(frappe.db.get_value("User", "Guest", "email") or "guest@example.com")
		with set_user("Guest"):
			visible = [c["name"] for c in get_comment_list("Web Page", web_page.name)]
		self.assertNotIn(to_guest.name, visible)

	def test_standard_users_comment_as_their_id(self):
		test_doc = frappe.get_doc(doctype="ToDo", description="test").insert()
		for user in ("Guest", "Administrator"):
			with set_user(user):
				comment = test_doc.add_comment("Info", f"by {user}")
			self.assertEqual(comment.comment_email, user)
			self.assertEqual(comment.comment_by, frappe.utils.get_fullname(user))

	def test_user_not_logged_in(self):
		some_system_user = frappe.db.get_value("User", {"name": ("not in", frappe.STANDARD_USERS)})

		test_blog = frappe.get_doc("Web Page", "test-web-page-1")
		with set_user("Guest"):
			self.assertRaises(
				frappe.AuthenticationError,
				add_comment,
				comment="Good comment with 10 chars",
				comment_email=some_system_user,
				comment_by="Good Tester",
				reference_doctype="Web Page",
				reference_name=test_blog.name,
				route=test_blog.route,
			)


class TestCommentPermissions(IntegrationTestCase):
	"""Read on the Comment doctype must not be read on every comment in the site."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		setup_for_tests()

	def setUp(self):
		self.todo = frappe.get_doc(doctype="ToDo", description="comment permission test").insert()
		self.comment = self.todo.add_comment("Comment", "internal discussion").name

		email = "comment-perm@example.com"
		if not (user := get_user_by_email(email)):
			user = (
				frappe.get_doc(
					doctype="User",
					email=email,
					first_name="Comment Perm",
					send_welcome_email=0,
					roles=[{"role": "Blogger"}],
				)
				.insert(ignore_permissions=True)
				.name
			)
		self.user = user

		# needed to get past the doctype gate
		add_permission("Comment", "Blogger", 0)
		frappe.clear_cache(doctype="Comment")

	def tearDown(self):
		reset_perms("Comment")
		frappe.clear_cache(doctype="Comment")

	def visible_comments(self):
		"""Assert outside `set_user`: a failure inside leaks the user into the next setUp."""
		with set_user(self.user):
			return frappe.get_list(
				"Comment",
				filters={
					"reference_doctype": "ToDo",
					"reference_name": self.todo.name,
					"comment_type": "Comment",
				},
				pluck="name",
			)

	def can_read_comment(self):
		with set_user(self.user):
			return frappe.has_permission("Comment", "read", doc=self.comment)

	def test_comments_on_an_unreadable_doctype_are_dropped_from_lists(self):
		on_a_role = frappe.get_doc(
			doctype="Comment",
			comment_type="Comment",
			content="on a role",
			reference_doctype="Role",
			reference_name="Blogger",
		).insert(ignore_permissions=True)

		with set_user(self.user):
			visible = frappe.get_list("Comment", filters={"name": on_a_role.name}, pluck="name")

		self.assertEqual(visible, [])

	def test_comments_on_a_readable_doctype_stay_in_lists(self):
		frappe.share.add("ToDo", self.todo.name, self.user, read=1)
		self.assertEqual(self.visible_comments(), [self.comment])

	def test_direct_read_follows_the_document(self):
		self.assertFalse(self.can_read_comment())

		frappe.share.add("ToDo", self.todo.name, self.user, read=1)
		self.assertTrue(self.can_read_comment())

	def test_query_conditions_drop_doctypes_the_user_cannot_read(self):
		with set_user(self.user):
			conditions = get_permission_query_conditions()

		self.assertIn("'ToDo'", conditions)
		self.assertNotIn("'Role'", conditions)

	def test_administrator_is_not_filtered(self):
		self.assertEqual(get_permission_query_conditions("Administrator"), "")

	def test_a_nested_comment_follows_the_root_document(self):
		"""A comment written on a comment inherits the document the thread ends on."""
		reply = frappe.get_doc(
			doctype="Comment",
			comment_type="Comment",
			content="reply",
			reference_doctype="Comment",
			reference_name=self.comment,
		).insert(ignore_permissions=True)

		with set_user(self.user):
			before = frappe.has_permission("Comment", "read", doc=reply.name)

		frappe.share.add("ToDo", self.todo.name, self.user, read=1)

		with set_user(self.user):
			after = frappe.has_permission("Comment", "read", doc=reply.name)

		self.assertFalse(before)
		self.assertTrue(after)

	def test_a_chain_deeper_than_the_limit_is_refused(self):
		"""The walk is bounded, so a longer chain cannot be verified."""
		tip = self.todo.add_comment("Comment", "root")
		for _ in range(MAX_COMMENT_CHAIN_DEPTH + 1):
			tip = frappe.get_doc(
				doctype="Comment",
				comment_type="Comment",
				content="reply",
				reference_doctype="Comment",
				reference_name=tip.name,
			).insert(ignore_permissions=True)

		frappe.share.add("ToDo", self.todo.name, self.user, read=1)

		with set_user(self.user):
			readable = frappe.has_permission("Comment", "read", doc=tip.name)

		self.assertFalse(readable)

	def test_a_cycle_of_comments_is_refused_without_recursing(self):
		"""A cycle reaches no document, so it is refused rather than blowing the stack."""
		a = frappe.get_doc(doctype="Comment", comment_type="Comment", content="a").insert(
			ignore_permissions=True
		)
		b = frappe.get_doc(
			doctype="Comment",
			comment_type="Comment",
			content="b",
			reference_doctype="Comment",
			reference_name=a.name,
		).insert(ignore_permissions=True)
		a.reference_doctype = "Comment"
		a.reference_name = b.name
		a.save(ignore_permissions=True)

		with set_user(self.user):
			readable = frappe.has_permission("Comment", "read", doc=a.name)

		self.assertFalse(readable)

	def test_a_comment_on_nothing_stays_visible(self):
		orphan = frappe.get_doc(doctype="Comment", comment_type="Comment", content="no reference").insert(
			ignore_permissions=True
		)
		with set_user(self.user):
			visible = frappe.get_list("Comment", filters={"name": orphan.name}, pluck="name")

		self.assertEqual(visible, [orphan.name])


def hide_the_discussion(doc, ptype=None, user=None, debug=False):
	"""Test hook: a ToDo's discussion is agent-internal; its activity log is not."""
	return not (doc.reference_doctype == "ToDo" and doc.comment_type == "Comment")


HIDE = {"has_permission": {"Comment": ["frappe.core.doctype.comment.test_comment.hide_the_discussion"]}}


class TestCommentReadersHonourHooks(IntegrationTestCase):
	"""The readers that fetch with permissions ignored must still run the Comment hooks."""

	def setUp(self):
		self.todo = frappe.get_doc(doctype="ToDo", description="hook test").insert()
		self.comment = self.todo.add_comment("Comment", "internal discussion").name
		self.info = self.todo.add_comment("Info", "info log").name

	def docinfo(self):
		out = frappe._dict()
		add_comments(self.todo, out)
		return [c.name for c in out.comments], [c.name for c in out.info_logs]

	def timeline_types(self):
		timeline = get_activity_timeline("ToDo", self.todo.name)
		return {a["type"] for a in timeline["activities"]}

	def test_everything_is_returned_without_a_hook(self):
		self.assertEqual(self.docinfo(), ([self.comment], [self.info]))
		self.assertIn("comment", self.timeline_types())
		self.assertEqual(len(get_comments("ToDo", self.todo.name)), 1)

	def test_hook_reaches_docinfo(self):
		with self.patch_hooks(HIDE):
			comments, info_logs = self.docinfo()

		self.assertEqual(comments, [])
		self.assertEqual(info_logs, [self.info])

	def test_hook_reaches_the_activity_timeline(self):
		with self.patch_hooks(HIDE):
			types = self.timeline_types()

		self.assertNotIn("comment", types)
		self.assertIn("log", types)

	def test_hook_reaches_get_comments(self):
		with self.patch_hooks(HIDE):
			self.assertEqual(get_comments("ToDo", self.todo.name), [])
			self.assertEqual(len(get_comments("ToDo", self.todo.name, "Info")), 1)

	def test_a_limit_is_not_spent_on_hidden_rows(self):
		"""A limit counts only rows the reader gets."""
		for i in range(5):
			self.todo.add_comment("Comment", f"hidden {i}")
			self.todo.add_comment("Info", f"shown {i}")

		with self.patch_hooks(HIDE):
			rows = get_document_comments("ToDo", self.todo.name, fields=["name"], limit_page_length=5)

		self.assertEqual(len(rows), 5)

	def test_hook_reaches_a_read_composed_for_another_user(self):
		with self.patch_hooks(HIDE):
			permitted = get_document_comments("ToDo", self.todo.name, fields=["name"], user="Administrator")

		self.assertEqual([c.name for c in permitted], [self.info])
