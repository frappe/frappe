# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import unittest

import frappe
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.desk.doctype.global_search_settings.global_search_settings import (
	get_doctypes_for_global_search,
)
from frappe.desk.page.setup_wizard.install_fixtures import update_global_search_doctypes
from frappe.model.naming import NamingSeries
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import make_test_objects
from frappe.utils import global_search, now_datetime


class TestGlobalSearch(IntegrationTestCase):
	def setUp(self):
		update_global_search_doctypes()
		global_search.setup_global_search_table()
		self.assertTrue("__global_search" in frappe.db.get_tables())
		doctype = "Event"
		global_search.reset()
		make_property_setter(doctype, "subject", "in_global_search", 1, "Int")
		make_property_setter(doctype, "event_type", "in_global_search", 1, "Int")
		make_property_setter(doctype, "roles", "in_global_search", 1, "Int")
		make_property_setter(doctype, "repeat_on", "in_global_search", 0, "Int")
		self.global_search_priorities = get_doctypes_for_global_search()

		counter_prefix = "rl:frappe.utils.global_search.web_search:"
		frappe.cache.delete_keys(counter_prefix)
		self.addCleanup(frappe.cache.delete_keys, counter_prefix)
		self.addCleanup(setattr, frappe.local, "request_ip", getattr(frappe.local, "request_ip", None))
		frappe.local.request_ip = "127.0.0.1"

	def tearDown(self):
		self.set_global_search_priorities(self.global_search_priorities)
		frappe.db.delete("ToDo", {"description": "Quarterly roadmap review"})
		frappe.db.delete("Property Setter", {"doc_type": "Event"})
		frappe.clear_cache(doctype="Event")
		frappe.db.delete("Event")
		frappe.db.delete("__global_search")
		make_test_objects("Event")
		frappe.db.commit()

	def insert_test_events(self):
		frappe.db.delete("Event")
		phrases = [
			'"The Sixth Extinction II: Amor Fati" is the second episode of the seventh season of the American science fiction.',
			"After Mulder awakens from his coma, he realizes his duty to prevent alien colonization. ",
			"Carter explored themes of extraterrestrial involvement in ancient mass extinctions in this episode, the third in a trilogy.",
		]

		for text in phrases:
			frappe.get_doc(
				doctype="Event", subject=text, repeat_on="Monthly", starts_on=now_datetime()
			).insert()

		global_search.sync_global_search()
		frappe.db.commit()

	def test_search(self):
		self.insert_test_events()
		results = global_search.search("awakens")
		self.assertTrue(
			"After Mulder awakens from his coma, he realizes his duty to prevent alien colonization. "
			in results[0].content
		)

		results = global_search.search("extraterrestrial")
		self.assertTrue(
			"Carter explored themes of extraterrestrial involvement in ancient mass extinctions in this episode, the third in a trilogy."
			in results[0].content
		)
		results = global_search.search("awakens & duty & alien")
		self.assertTrue(
			"After Mulder awakens from his coma, he realizes his duty to prevent alien colonization. "
			in results[0].content
		)

	def test_search_matches_word_prefixes(self):
		self.insert_test_events()
		results = global_search.search("extraterres")
		self.assertIn("extraterrestrial", results[0].content)

		results = global_search.search("Mulder awak")
		self.assertIn("Mulder awakens", results[0].content)

	@unittest.skipIf(frappe.conf.db_type != "postgres", "tsquery syntax is Postgres only")
	def test_search_handles_tsquery_syntax(self):
		frappe.db.delete("Event")
		frappe.get_doc(
			doctype="Event",
			subject="Mail mulder@example.com the overdue report.csv",
			starts_on=now_datetime(),
		).insert()
		global_search.sync_global_search()

		for text in ("mulder@example.com", "report.csv", "over"):
			self.assertIn(text, global_search.search(text)[0].content)

		for text in ("!!!", "it's", "back\\slash", "(x:*"):
			self.assertEqual(global_search.search(text), [])
			self.assertEqual(global_search.web_search(text), [])

	def test_search_drops_unreadable_hit_without_message(self):
		frappe.get_doc(
			doctype="Event", subject="Board meeting agenda", event_type="Private", starts_on=now_datetime()
		).insert()
		global_search.sync_global_search()
		frappe.clear_messages()

		with self.set_user("test@example.com"):
			results = global_search.search("agenda")

		self.assertEqual(results, [])
		self.assertEqual(frappe.get_message_log(), [])

	def test_search_results_follow_configured_doctype_priority(self):
		frappe.get_doc(doctype="ToDo", description="Quarterly roadmap review").insert()
		frappe.get_doc(doctype="Event", subject="Quarterly roadmap review", starts_on=now_datetime()).insert()
		global_search.sync_global_search()

		self.set_global_search_priorities(["ToDo", "Event"])
		self.assertEqual([r.doctype for r in global_search.search("roadmap")], ["ToDo", "Event"])

		self.set_global_search_priorities(["Event", "ToDo"])
		self.assertEqual([r.doctype for r in global_search.search("roadmap")], ["Event", "ToDo"])

	def set_global_search_priorities(self, doctypes):
		settings = frappe.get_doc("Global Search Settings")
		settings.allowed_in_global_search = []
		for doctype in doctypes:
			settings.append("allowed_in_global_search", {"document_type": doctype})
		settings.save()

	def test_exact_name_match_survives_the_result_limit(self):
		make_property_setter("Event", None, "show_name_in_global_search", 1, "Check", for_doctype=True)
		frappe.db.truncate("__global_search")
		target_name = f"EV{NamingSeries('EV.#####').get_current_value() + 26:05d}"
		for i in range(25):
			frappe.get_doc(
				doctype="Event", subject=f"Follow-up {i} for {target_name}", starts_on=now_datetime()
			).insert()
		target = frappe.get_doc(doctype="Event", subject="Kick-off", starts_on=now_datetime()).insert()
		self.assertEqual(target.name, target_name)
		global_search.sync_global_search()

		results = global_search.search(target.name.lower())

		self.assertEqual(results[0].name, target.name)

	def test_update_doc(self):
		self.insert_test_events()
		test_subject = "testing global search"
		event = frappe.get_doc("Event", frappe.get_all("Event")[0].name)
		event.subject = test_subject
		event.save()
		frappe.db.commit()
		global_search.sync_global_search()
		results = global_search.search("testing global search")

		self.assertTrue("testing global search" in results[0].content)

	def test_sync_values_upserts_batch(self):
		global_search.sync_values(
			[
				("Event", "first", "old content", 0, "Old title", "/old"),
				("Event", "second", "second content", 1, "Second title", "/second"),
			]
		)
		global_search.sync_values([("Event", "first", "new content", 1, "New title", "/new")])

		rows = frappe.db.sql(
			"""select `name`, `content`, `published`, `title`, `route`
			from `__global_search` where `doctype` = %s order by `name`""",
			("Event",),
			as_dict=True,
		)
		self.assertEqual(
			rows,
			[
				{
					"name": "first",
					"content": "new content",
					"published": 1,
					"title": "New title",
					"route": "/new",
				},
				{
					"name": "second",
					"content": "second content",
					"published": 1,
					"title": "Second title",
					"route": "/second",
				},
			],
		)

	def test_sync_values_uses_bounded_query_count(self):
		values = [
			("Event", f"batch-{index}", f"content {index}", 0, f"Title {index}", f"/route/{index}")
			for index in range(401)
		]

		expected_query_count = 5 if frappe.db.db_type == "sqlite" else 1
		with self.assertQueryCount(expected_query_count, query_type=("delete", "insert")):
			global_search.sync_values(values)

	def test_update_fields(self):
		self.insert_test_events()
		results = global_search.search("Monthly")
		self.assertEqual(len(results), 0)
		doctype = "Event"
		make_property_setter(doctype, "repeat_on", "in_global_search", 1, "Int")
		global_search.rebuild_for_doctype(doctype)
		results = global_search.search("Monthly")
		self.assertEqual(len(results), 3)

	def test_delete_doc(self):
		self.insert_test_events()
		event_name = frappe.get_all("Event")[0].name
		event = frappe.get_doc("Event", event_name)
		test_subject = event.subject
		results = global_search.search(test_subject)
		self.assertTrue(
			any(r["name"] == event_name for r in results), msg="Failed to search document by exact name"
		)

		frappe.delete_doc("Event", event_name)
		global_search.sync_global_search()
		frappe.db.commit()

		results = global_search.search(test_subject)
		self.assertTrue(
			all(r["name"] != event_name for r in results),
			msg="Deleted documents appearing in global search.",
		)

	def test_insert_child_table(self):
		frappe.db.delete("Event")
		phrases = [
			"Hydrus is a small constellation in the deep southern sky. ",
			"It was first depicted on a celestial atlas by Johann Bayer in his 1603 Uranometria. ",
			"The French explorer and astronomer Nicolas Louis de Lacaille charted the brighter stars and gave their Bayer designations in 1756. ",
			'Its name means "male water snake", as opposed to Hydra, a much larger constellation that represents a female water snake. ',
			"It remains below the horizon for most Northern Hemisphere observers.",
			"The brightest star is the 2.8-magnitude Beta Hydri, also the closest reasonably bright star to the south celestial pole. ",
			"Pulsating between magnitude 3.26 and 3.33, Gamma Hydri is a variable red giant some 60 times the diameter of our Sun. ",
			"Lying near it is VW Hydri, one of the brightest dwarf novae in the heavens. ",
			"Four star systems have been found to have exoplanets to date, most notably HD 10180, which could bear up to nine planetary companions.",
		]

		for text in phrases:
			doc = frappe.get_doc({"doctype": "Event", "subject": text, "starts_on": now_datetime()})
			doc.insert()

		global_search.sync_global_search()
		frappe.db.commit()

	def test_get_field_value(self):
		cases = [
			{
				"case_type": "generic",
				"data": """
					<style type="text/css"> p.p1 {margin: 0.0px 0.0px 0.0px 0.0px; font: 14.0px 'Open Sans';
					-webkit-text-stroke: #000000} span.s1 {font-kerning: none} </style>
					<script>
					var options = {
						foo: "bar"
					}
					</script>
					<p class="p1"><span class="s1">Contrary to popular belief, Lorem Ipsum is not simply random text. It has
					roots in a piece of classical Latin literature from 45 BC, making it over 2000 years old. Richard McClintock,
					a Latin professor at Hampden-Sydney College in Virginia, looked up one of the more obscure Latin words, consectetur,
					from a Lorem Ipsum passage, and going through the cites of the word in classical literature, discovered the undoubtable source.
					Lorem Ipsum comes from sections 1.10.32 and 1.10.33 of "de Finibus Bonorum et Malorum" (The Extremes of Good and Evil) by Cicero,
					written in 45 BC. This book is a treatise on the theory of ethics, very popular during the Renaissance. The first line of Lorem Ipsum,
					"Lorem ipsum dolor sit amet..", comes from a line in section 1.10.32.</span></p>
					""",
				"result": (
					"Description : Contrary to popular belief, Lorem Ipsum is not simply random text. It has roots in a piece of classical "
					"Latin literature from 45 BC, making it over 2000 years old. Richard McClintock, a Latin professor at Hampden-Sydney College in Virginia, "
					"looked up one of the more obscure Latin words, consectetur, from a Lorem Ipsum passage, and going through the cites of the word "
					'in classical literature, discovered the undoubtable source. Lorem Ipsum comes from sections 1.10.32 and 1.10.33 of "de Finibus Bonorum '
					'et Malorum" (The Extremes of Good and Evil) by Cicero, written in 45 BC. This book is a treatise on the theory of ethics, very popular '
					'during the Renaissance. The first line of Lorem Ipsum, "Lorem ipsum dolor sit amet..", comes from a line in section 1.10.32.'
				),
			},
			{
				"case_type": "with_style",
				"data": """
					<style type="text/css"> p.p1 {margin: 0.0px 0.0px 0.0px 0.0px; font: 14.0px 'Open Sans';
					-webkit-text-stroke: #000000} span.s1 {font-kerning: none} </style>Lorem Ipsum Dolor Sit Amet
					""",
				"result": "Description : Lorem Ipsum Dolor Sit Amet",
			},
			{
				"case_type": "with_script",
				"data": """
					<script>
					var options = {
						foo: "bar"
					}
					</script>
					Lorem Ipsum Dolor Sit Amet
					""",
				"result": "Description : Lorem Ipsum Dolor Sit Amet",
			},
		]

		for case in cases:
			doc = frappe.get_doc(
				{
					"doctype": "Event",
					"subject": "Lorem Ipsum",
					"starts_on": now_datetime(),
					"description": case["data"],
				}
			)

			field_as_text = ""
			for field in doc.meta.fields:
				if field.fieldname == "description":
					field_as_text = global_search.get_formatted_value(doc.description, field)

			self.assertEqual(case["result"], field_as_text)

	def test_login_page_is_indexed_when_a_social_login_is_enabled(self):
		from frappe.integrations.doctype.social_login_key.test_social_login_key import (
			create_github_social_login_key,
		)

		create_github_social_login_key().db_set("enable_social_login", 1)
		global_search.add_route_to_global_search("login")
		global_search.sync_global_search()
		indexed = frappe.db.sql(
			"select title from __global_search where doctype = 'Static Web Page' and name = 'login'"
		)
		self.assertEqual(indexed[0][0], "Login")

	def test_web_page_index(self):
		global_search.update_global_search_for_all_web_pages()
		global_search.sync_global_search()
		frappe.db.commit()
		results = global_search.web_search("login")
		self.assertTrue("login" in results[0].content)
		results = global_search.web_search(
			text="company", scope='manufacturing" UNION ALL SELECT 1,2,3,4,doctype from __global_search'
		)
		self.assertTrue(results == [])

	def test_web_search_bounds(self):
		from unittest.mock import patch

		with patch.object(frappe.db, "multisql", return_value=[]) as m:
			global_search.web_search("&".join(["a"] * 50), limit=10**6)
			self.assertEqual(m.call_count, 1)
			self.assertLessEqual(m.call_args.kwargs["values"]["limit"], 100)

			m.reset_mock()
			global_search.web_search("&".join(f"a{i}" for i in range(50)))
			self.assertLessEqual(m.call_count, 5)

			m.reset_mock()
			global_search.web_search("a" * 10**5, start=-5)
			values = m.call_args.kwargs["values"]
			self.assertEqual(values["start"], 0)
			self.assertLessEqual(len(m.call_args.args[0]["mariadb"]), 2000)

		rows = [frappe._dict(title=f"t{i}") for i in range(500)]
		with patch.object(frappe.db, "multisql", return_value=rows):
			self.assertLessEqual(len(global_search.web_search("a&b&c")), 100)

	@unittest.skipUnless(frappe.conf.db_type == "sqlite", "SQLite FTS5-specific behavior")
	def test_web_search_uses_sqlite_fts5_safely(self):
		global_search.sync_values(
			[
				(
					"Static Web Page",
					"public-docs",
					'release "candidate" documentation',
					1,
					"Release candidate",
					"/docs/release",
				),
				(
					"Static Web Page",
					"private-docs",
					'release "candidate" internal notes',
					0,
					"Private release candidate",
					"/internal/release",
				),
			]
		)

		for search_text in ("release cand", 'release "candidate"'):
			with self.subTest(search_text=search_text):
				results = global_search.web_search(search_text, scope="/docs")
				self.assertEqual([result.name for result in results], ["public-docs"])

	def test_settings_validate_rejects_core_doctype_row(self):
		core_dt = "File"
		self.assertEqual(frappe.get_meta(core_dt).module, "Core")

		settings = frappe.get_single("Global Search Settings")
		original_rows = [row.document_type for row in settings.allowed_in_global_search]

		try:
			settings.append("allowed_in_global_search", {"document_type": core_dt})
			with self.assertRaises(frappe.ValidationError):
				settings.save(ignore_permissions=True)
		finally:
			settings.reload()
			settings.allowed_in_global_search = []
			for dt in original_rows:
				settings.append("allowed_in_global_search", {"document_type": dt})
			settings.save(ignore_permissions=True)
