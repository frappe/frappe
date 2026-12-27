import types
from unittest.mock import patch

import frappe
import frappe.integrations.utils
import frappe.utils.safe_exec as safe_exec_utils
from frappe.tests import IntegrationTestCase
from frappe.tests.utils import drop_test_doctypes
from frappe.utils.jinja import get_jenv, get_jinja_hooks, render_template
from frappe.utils.safe_exec import (
	SAFE_EXEC_CONFIG_KEY,
	SafeDoc,
	ServerScriptNotEnabled,
	get_safe_globals,
	safe_exec,
)


class TestSafeExec(IntegrationTestCase):
	@classmethod
	def setUpClass(cls) -> None:
		cls.enterClassContext(cls.enable_safe_exec())
		return super().setUpClass()

	def test_import_fails(self):
		self.assertRaises(ImportError, safe_exec, "import os")

	def test_enable_safe_exec_restores_existing_setting_after_error(self):
		with (
			patch("frappe.get_common_site_config", return_value={SAFE_EXEC_CONFIG_KEY: 1}),
			patch("frappe.installer.update_site_config") as update_config,
			self.assertRaisesRegex(RuntimeError, "test error"),
			self.enable_safe_exec(),
		):
			raise RuntimeError("test error")

		self.assertEqual(
			[call.args[:2] for call in update_config.call_args_list],
			[(SAFE_EXEC_CONFIG_KEY, 1), (SAFE_EXEC_CONFIG_KEY, 1)],
		)

	def test_enable_safe_exec_removes_setting_that_was_originally_absent(self):
		missing = object()
		previous_local_value = frappe.local.conf.get(SAFE_EXEC_CONFIG_KEY, missing)
		frappe.local.conf[SAFE_EXEC_CONFIG_KEY] = 1
		try:
			with (
				patch("frappe.get_common_site_config", return_value={}),
				patch("frappe.installer.update_site_config") as update_config,
				self.enable_safe_exec(),
			):
				pass

			self.assertEqual(
				[call.args[:2] for call in update_config.call_args_list],
				[(SAFE_EXEC_CONFIG_KEY, 1), (SAFE_EXEC_CONFIG_KEY, "None")],
			)
			self.assertNotIn(SAFE_EXEC_CONFIG_KEY, frappe.local.conf)
		finally:
			if previous_local_value is missing:
				frappe.local.conf.pop(SAFE_EXEC_CONFIG_KEY, None)
			else:
				frappe.local.conf[SAFE_EXEC_CONFIG_KEY] = previous_local_value

	def test_internal_attributes(self):
		self.assertRaises(SyntaxError, safe_exec, "().__class__.__call__")

	def test_env_outside_server_script(self):
		with (
			self.set_user("test@example.com"),
			self.assertRaisesRegex(frappe.ValidationError, "only available in Server Scripts"),
		):
			safe_exec("x = frappe.env.API_TOKEN")

	def test_utils(self):
		_locals = dict(out=None)
		safe_exec("""out = frappe.utils.cint("1")""", None, _locals)
		self.assertEqual(_locals["out"], 1)

	def test_user_utils(self):
		_locals = dict(out=None)
		safe_exec("out = frappe.utils.get_email_address('Administrator')", None, _locals)
		self.assertEqual(_locals["out"], frappe.db.get_value("User", "Administrator", "email"))

		template = "{{ frappe.utils.get_user_display_id('Guest') }}"
		self.assertEqual(render_template(template, {}, restrict_globals=True), "Guest")

	def test_safe_eval_reads_documents(self):
		note = frappe.new_doc("Note", title="Title")
		note.append("seen_by", {"user": "Administrator"})
		context = {"doc": note}

		for expression, expected in {
			"doc.title": "Title",
			"doc.get('title')": "Title",
			"doc.seen_by[0].user": "Administrator",
			"doc.is_new()": True,
		}.items():
			with self.subTest(expression):
				self.assertEqual(frappe.safe_eval(expression, eval_locals=context), expected)

		self.assertRaises(
			frappe.DocumentAccessNotAllowedError, frappe.safe_eval, "doc.as_dict()", eval_locals=context
		)

	def test_safe_eval_reads_optional_fields(self):
		note = frappe.new_doc("Note", title="Title")
		note._assign = '["Administrator"]'
		context = {"doc": note}

		self.assertTrue(frappe.safe_eval("'Administrator' in doc.get('_assign')", eval_locals=context))
		self.assertRaises(
			AttributeError, frappe.safe_eval, "doc.get('_table_fieldnames')", eval_locals=context
		)

	def test_safe_eval_expression_globals(self):
		from frappe.utils.safe_exec import expression_safe_globals

		self.assertEqual(frappe.safe_eval("frappe.utils.flt('1.5')", expression_safe_globals()), 1.5)
		self.assertRaises(
			AttributeError, frappe.safe_eval, "frappe.get_doc('User', 'Guest')", expression_safe_globals()
		)

		utils = get_safe_globals().frappe.utils
		self.assertIsNone(frappe.safe_eval("utils.get('map_trackers')", None, {"utils": utils}))
		self.assertIsNotNone(utils.get("map_trackers"))

	def test_safe_eval(self):
		TEST_CASES = {
			"1+1": 2,
			'"abc" in "abl"': False,
			'"a" in "abl"': True,
			'"a" in ("a", "b")': True,
			'"a" in {"a", "b"}': True,
			'"a" in {"a": 1, "b": 2}': True,
			'"a" in ["a" ,"b"]': True,
		}

		for code, result in TEST_CASES.items():
			self.assertEqual(frappe.safe_eval(code), result)

		self.assertRaises(AttributeError, frappe.safe_eval, "frappe.utils.os.path", get_safe_globals())

		# Doc/dict objects
		user = frappe.new_doc("User")
		user.user_type = "System User"
		user.enabled = 1
		self.assertTrue(frappe.safe_eval("user_type == 'System User'", eval_locals=user.as_dict()))
		self.assertEqual(
			"System User Test", frappe.safe_eval("user_type + ' Test'", eval_locals=user.as_dict())
		)
		self.assertEqual(1, frappe.safe_eval("int(enabled)", eval_locals=user.as_dict()))

	def test_safe_eval_wal(self):
		self.assertRaises(SyntaxError, frappe.safe_eval, "(x := (40+2))")

	def test_sql(self):
		_locals = dict(out=None)
		safe_exec(
			"""out = frappe.db.sql("select name from tabDocType where name='DocType'")""", None, _locals
		)
		self.assertEqual(_locals["out"][0][0], "DocType")

		self.assertRaises(
			frappe.PermissionError, safe_exec, 'frappe.db.sql("update tabToDo set description=NULL")'
		)

	def test_sql_export_blocked_with_comment_separator(self):
		for separator in ("/**/", "/*!50000 */", "-- x\n", "#x\n", " ", "\n"):
			for keyword in ("outfile", "dumpfile"):
				query = f"select 1 into{separator}{keyword} '/tmp/x'"
				self.assertFalse(safe_exec_utils.check_safe_sql_query(query, throw=False), query)

		self.assertFalse(
			safe_exec_utils.check_safe_sql_query("select 1 /*! into outfile '/tmp/x' */", throw=False)
		)
		self.assertTrue(safe_exec_utils.check_safe_sql_query("select /* note */ 1 -- end", throw=False))

	def test_sql_export_blocked_when_split_by_comment_like_text(self):
		for query in (
			"select 1--1 into/**/outfile '/tmp/x'",
			"select '/*' into/**/outfile '/tmp/x' -- */",
			"select 1 /*!into*/ /*!outfile*/ '/tmp/x'",
			"select 1 into/*!50000dumpfile*/'/tmp/x'",
		):
			self.assertFalse(safe_exec_utils.check_safe_sql_query(query, throw=False), query)

	def test_sql_explain_analyze_blocked(self):
		for query in (
			"explain analyze update tabToDo set description=null",
			"EXPLAIN ANALYSE delete from tabToDo",
			"explain (analyze) update tabToDo set description=null",
			"explain (costs off, analyze true) update tabToDo set description=null",
			"explain/**/analyze update tabToDo set description=null",
		):
			self.assertFalse(safe_exec_utils.check_safe_sql_query(query, throw=False), query)

		self.assertTrue(safe_exec_utils.check_safe_sql_query("explain select name from tabToDo", throw=False))

	def test_query_builder(self):
		_locals = dict(out=None)
		safe_exec(
			script="""out = frappe.qb.from_("User").select(frappe.qb.terms.PseudoColumn("Max(name)")).run()""",
			_globals=None,
			_locals=_locals,
		)
		self.assertEqual(frappe.db.sql("SELECT Max(name) FROM tabUser"), _locals["out"])

	def test_safe_query_builder(self):
		self.assertRaises(frappe.PermissionError, safe_exec, """frappe.qb.from_("User").delete().run()""")

	def test_safe_query_builder_in_render(self):
		self.assertRaises(
			frappe.PermissionError,
			render_template,
			""" {{ frappe.qb.from_("User").delete().run() }} """,
		)

		# Allowed read query
		frappe.render_template(""" {{ frappe.qb.from_("User").select("*").run() }} """)

	def test_auth_table_not_readable(self):
		with self.set_user("Guest"):
			for template in (
				"""{{ frappe.db.sql("select password from __Auth") }}""",
				"""{{ frappe.qb.from_("__Auth").select("password").run() }}""",
				"""{{ frappe.db.exists("__Auth", {"name": "Administrator"}) }}""",
				"""{{ frappe.db.sql("select private_key from __OAuthSigningKey") }}""",
				"""{{ frappe.qb.from_("__OAuthSigningKey").select("private_key").run() }}""",
			):
				self.assertRaises(frappe.PermissionError, render_template, template)

			self.assertEqual(render_template("""{{ frappe.db.exists("User", "Guest") }}"""), "Guest")

		self.assertRaises(frappe.PermissionError, safe_exec, """frappe.db.sql("select * from `__Auth`")""")

	def test_call(self):
		# call non whitelisted method
		self.assertRaises(frappe.PermissionError, safe_exec, """frappe.call("frappe.get_user")""")

		# call whitelisted method
		safe_exec("""frappe.call("ping")""")

	def test_enqueue(self):
		# enqueue non whitelisted method
		self.assertRaises(
			frappe.PermissionError, safe_exec, """frappe.enqueue("frappe.get_user", now=True)"""
		)

		# enqueue whitelisted method
		safe_exec("""frappe.enqueue("ping", now=True)""")

	def test_ensure_getattrable_globals(self):
		def check_safe(objects):
			for obj in objects:
				if isinstance(obj, types.ModuleType | types.CodeType | types.TracebackType | types.FrameType):
					self.fail(f"{obj} wont work in safe exec.")
				elif isinstance(obj, dict):
					check_safe(obj.values())

		check_safe(get_safe_globals().values())

	def test_unsafe_objects(self):
		unsafe_global = {"frappe": frappe}
		self.assertRaises(SyntaxError, safe_exec, """frappe.msgprint("Hello")""", unsafe_global)

	def test_attrdict(self):
		# jinja
		frappe.render_template("{% set my_dict = _dict() %} {{- my_dict.works -}}")

		# RestrictedPython
		safe_exec("my_dict = _dict()")

	def test_write_wrapper(self):
		# Allow modifying _dict instance
		safe_exec("_dict().x = 1")

		# dont Allow modifying _dict class
		self.assertRaises(Exception, safe_exec, "_dict.x = 1")

	def test_print(self):
		test_str = frappe.generate_hash()
		safe_exec(f"print('{test_str}')")
		self.assertEqual(frappe.local.debug_log[-1], test_str)


class TestSSRFGuard(IntegrationTestCase):
	def start_server(self, handler_cls):
		import http.server
		import threading

		server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler_cls)
		threading.Thread(target=server.serve_forever, daemon=True).start()
		self.addCleanup(server.shutdown)
		return server.server_address[1]

	def get_handler_class(self):
		import http.server

		test = self

		class Handler(http.server.BaseHTTPRequestHandler):
			def do_GET(self):
				if self.path == "/redirect":
					self.send_response(302)
					self.send_header("Location", f"http://127.0.0.1:{test.port}/internal")
				elif self.path == "/loop":
					self.send_response(302)
					self.send_header("Location", f"http://127.0.0.1:{test.port}/loop")
				else:
					self.send_response(200)
					self.send_header("Content-Length", "2")
				self.end_headers()
				if self.path not in ("/redirect", "/loop"):
					self.wfile.write(b"ok")

			def log_message(self, *args):
				pass

		return Handler

	def setUp(self):
		self.port = self.start_server(self.get_handler_class())
		self.session = safe_exec_utils.get_safe_request_session()

	def test_blocked_urls(self):
		blocked = [
			"http://127.0.0.1/",
			"http://localhost/",
			"http://169.254.169.254/latest/meta-data/",
			"http://[::1]/",
			"file:///etc/passwd",
			"ftp://example.com/",
		]
		for url in blocked:
			with self.subTest(url=url):
				self.assertRaises(safe_exec_utils.BlockedRequest, safe_exec_utils.validate_request_url, url)

	def test_every_redirect_hop_is_validated(self):
		hops = []
		with (
			patch.object(safe_exec_utils, "validate_request_url", hops.append),
			patch.object(safe_exec_utils, "validate_request_address", lambda ip: None),
		):
			self.session.get(f"http://127.0.0.1:{self.port}/redirect")

		self.assertEqual(len(hops), 2)
		self.assertTrue(hops[1].endswith("/internal"))
		self.assertRaises(safe_exec_utils.BlockedRequest, safe_exec_utils.validate_request_url, hops[1])

	def test_connection_to_internal_peer_is_blocked(self):
		# A hostname that passes pre-flight and then resolves to a private address
		# (DNS rebinding) is still caught, because the peer address is checked too.
		with patch.object(safe_exec_utils, "validate_request_url", lambda url: None):
			self.assertRaises(
				safe_exec_utils.BlockedRequest, self.session.get, f"http://127.0.0.1:{self.port}/ok"
			)

	def test_redirect_budget(self):
		from requests.exceptions import TooManyRedirects

		self.assertEqual(self.session.max_redirects, frappe.utils.DEFAULT_MAX_REDIRECTS)
		with (
			patch.object(safe_exec_utils, "validate_request_url", lambda url: None),
			patch.object(safe_exec_utils, "validate_request_address", lambda ip: None),
		):
			self.assertRaises(TooManyRedirects, self.session.get, f"http://127.0.0.1:{self.port}/loop")

	def test_all_verbs_are_guarded_in_sandbox(self):
		verbs = ["get", "post", "put", "patch", "delete"]
		sandbox_globals = get_safe_globals()["frappe"]
		for verb in verbs:
			with self.subTest(verb=verb):
				self.assertIs(
					sandbox_globals[f"make_{verb}_request"],
					getattr(safe_exec_utils, f"make_safe_{verb}_request"),
				)

	def test_frappe_client_in_sandbox(self):
		url = f"http://127.0.0.1:{self.port}"
		with self.enable_safe_exec():
			_, _locals = safe_exec(f"client = FrappeClient('{url}')\nsession = client.session", None, {})
			self.assertIsNone(_locals["session"])
			self.assertRaises(SyntaxError, safe_exec, f"FrappeClient('{url}')._client", None, {})
			self.assertRaises(
				safe_exec_utils.BlockedRequest, safe_exec, f"FrappeClient('{url}').get_api('ping')", None, {}
			)

	def test_request_has_a_timeout(self):
		captured = {}
		with (
			patch.object(safe_exec_utils, "validate_request_url", lambda url: None),
			patch.object(frappe.integrations.utils, "make_request", lambda *a, **kw: captured.update(kw)),
		):
			safe_exec_utils.make_safe_get_request("http://example.com/")

		self.assertEqual(captured["timeout"], safe_exec_utils.SAFE_REQUEST_TIMEOUT)


class TestSafeDoc(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		if not frappe.db.exists("DocType", "Test SafeDoc Row"):
			frappe.get_doc(
				{
					"doctype": "DocType",
					"module": "Core",
					"name": "Test SafeDoc Row",
					"istable": 1,
					"custom": 1,
					"fields": [
						{"fieldname": "description", "fieldtype": "Data", "label": "Description"},
						{"fieldname": "rate", "fieldtype": "Float", "label": "Rate"},
						{"fieldname": "amount", "fieldtype": "Currency", "label": "Amount"},
					],
				}
			).insert(ignore_permissions=True)

		if not frappe.db.exists("DocType", "Test SafeDoc Parent"):
			frappe.get_doc(
				{
					"doctype": "DocType",
					"module": "Core",
					"name": "Test SafeDoc Parent",
					"custom": 1,
					"fields": [
						{"fieldname": "absolute_value", "fieldtype": "Check", "label": "Absolute Value"},
						{
							"fieldname": "rows",
							"fieldtype": "Table",
							"label": "Rows",
							"options": "Test SafeDoc Row",
						},
					],
				}
			).insert(ignore_permissions=True)

		frappe.db.commit()

	@classmethod
	def tearDownClass(cls):
		drop_test_doctypes("Test SafeDoc Parent", "Test SafeDoc Row")
		super().tearDownClass()

	def _make_parent(self, absolute_value=0):
		return SafeDoc(
			{
				"doctype": "Test SafeDoc Parent",
				"name": "TEST-001",
				"absolute_value": absolute_value,
				"rows": [
					{
						"doctype": "Test SafeDoc Row",
						"description": "Test Row",
						"rate": 18.0,
						"amount": -90.0,
					}
				],
			}
		)

	def test_safe_doc_instance(self):
		from frappe.utils.safe_exec import get_doc_as_dict

		doc = get_doc_as_dict("User", frappe.session.user)
		self.assertIsInstance(doc, SafeDoc)

		parent = self._make_parent()
		row = parent.get("rows")[0]
		self.assertIsInstance(row, SafeDoc)

	def test_parent_doc_attr(self):
		parent = self._make_parent()
		row = parent.get("rows")[0]
		self.assertIs(row.parent_doc, parent)

	def test_safe_get_formatted(self):
		from frappe.utils.safe_exec import get_doc_as_dict

		doc = get_doc_as_dict("User", frappe.session.user)
		# email is a Data field — formatted value equals the raw value
		self.assertEqual(doc.get_formatted("email"), doc.get("email"))

		parent = self._make_parent()
		row = parent.get("rows")[0]
		result = row.get_formatted("rate")
		self.assertIn("18", result)

		result = row.get_formatted("amount", currency="INR")
		self.assertIn("₹", result)

	def test_get_label_from_fieldname(self):
		from frappe.utils.safe_exec import get_doc_as_dict

		doc = get_doc_as_dict("User", frappe.session.user)
		self.assertEqual(doc.get_label_from_fieldname("email"), "Email")
		self.assertIsNone(doc.get_label_from_fieldname("nonexistent_field"))

		parent = self._make_parent()
		row = parent.get("rows")[0]
		self.assertEqual(row.get_label_from_fieldname("rate"), "Rate")
		self.assertEqual(row.get_label_from_fieldname("amount"), "Amount")

	def test_meta_property(self):
		from frappe.utils.safe_exec import get_doc_as_dict

		doc = get_doc_as_dict("User", frappe.session.user)
		# meta returns a plain dict, not a live Meta object
		self.assertIsInstance(doc.meta, frappe._dict)
		self.assertIsNotNone(doc.meta.get("is_submittable"))

		# works on child rows too
		parent = self._make_parent()
		row = parent.get("rows")[0]
		self.assertIsInstance(row.meta, frappe._dict)
		self.assertEqual(row.meta.get("name"), "Test SafeDoc Row")

		# no mutating methods exposed
		self.assertIsNone(doc.meta.get("save"))
		self.assertIsNone(doc.meta.get("insert"))

	def test_in_format_data(self):
		parent = self._make_parent()
		row = parent.get("rows")[0]

		# no format_data_map set — all fields visible
		self.assertTrue(row.in_format_data("rate"))
		self.assertTrue(row.in_format_data("amount"))

		# parent itself has no parent_doc — falls back to self
		self.assertTrue(parent.in_format_data("absolute_value"))

		# with format_data_map on parent — only listed fields visible
		parent["format_data_map"] = {"rate": True}
		self.assertTrue(row.in_format_data("rate"))
		self.assertFalse(row.in_format_data("amount"))

	def test_is_print_hide(self):
		parent = self._make_parent()
		row = parent.get("rows")[0]

		# field with no print_hide set — should not be hidden
		self.assertFalse(row.is_print_hide("description"))

		# explicit df with print_hide=1
		df = frappe._dict(print_hide=1, print_hide_if_no_value=0)
		self.assertTrue(row.is_print_hide("description", df=df))

	def test_absolute_value_from_parent(self):
		parent = self._make_parent(absolute_value=1)
		row = parent.get("rows")[0]
		result = row.get_formatted("amount")
		self.assertNotIn("-", result)

	def test_absolute_value_not_set(self):
		parent = self._make_parent(absolute_value=0)
		row = parent.get("rows")[0]
		result = row.get_formatted("amount")
		self.assertIn("-", result)

	def test_jinja_get_formatted_in_template(self):
		expected = frappe.db.get_value("User", frappe.session.user, "first_name")
		result = render_template(
			"{{ frappe.get_doc('User', frappe.session.user).get_formatted('first_name') }}",
			restrict_globals=True,
		)
		self.assertEqual(result.strip(), expected)


class TestNoSafeExec(IntegrationTestCase):
	def test_safe_exec_disabled_by_default(self):
		with patch("frappe.get_common_site_config", return_value={}):
			self.assertRaises(ServerScriptNotEnabled, safe_exec, "pass")


class TestJinjaGlobals(IntegrationTestCase):
	def test_jenv_thread_safety(self):
		first = get_jenv()
		# reinit to create a new local ctx, this "simulates" two request running in two diff
		# thread.
		frappe.db.rollback()
		frappe.db.close()
		frappe.init(frappe.local.site, force=True)
		frappe.connect()
		second = get_jenv()
		self.assertIsNot(first, second)
		self.assertIsNot(first.globals, second.globals)
		self.assertIsNot(first.filters, second.filters)
		self.assertIsNot(first.globals["frappe"], second.globals["frappe"])
		self.assertIsNot(first.globals["frappe"]["form_dict"], second.globals["frappe"]["form_dict"])

	def test_globals_override(self):
		"""Test that when restrict_globals is parsed, the correct globals are injected."""
		from frappe.utils.safe_exec import SafeFrappeClient, safe_get_all

		jenv_restricted = get_jenv(restrict_globals=True)
		self.assertIs(jenv_restricted.globals["frappe"]["get_all"], safe_get_all)
		with self.assertRaises(KeyError):
			jenv_restricted.globals["FrappeClient"]

		jenv_unrestricted = get_jenv(restrict_globals=False)
		self.assertIs(jenv_unrestricted.globals["frappe"]["get_all"], frappe.get_all)
		self.assertIs(jenv_unrestricted.globals["FrappeClient"], SafeFrappeClient)  # test exclusivity

		self.assertIsNot(jenv_restricted, jenv_unrestricted)  # globals cache check
		self.assertIsNot(jenv_restricted.globals, jenv_unrestricted.globals)
		self.assertIs(get_jenv(restrict_globals=True), jenv_restricted)
		self.assertIs(get_jenv(restrict_globals=False), jenv_unrestricted)

	def test_module_path_hook_excludes_merely_imported_functions(self):
		"""Module-path jinja hooks must not expose functions merely imported into that module."""
		from subprocess import check_output

		fixture = types.ModuleType("frappe_test_jinja_hook_fixture")

		def run_echo(cmd):
			# uses the module-level import internally; this must keep working
			return check_output(cmd)

		run_echo.__module__ = fixture.__name__
		fixture.run_echo = run_echo
		fixture.check_output = check_output  # imported, not defined here

		with (
			patch.object(
				frappe,
				"get_hooks",
				return_value={"methods": ["frappe_test_jinja_hook_fixture"], "filters": []},
			),
			patch.object(frappe, "get_module", return_value=fixture),
		):
			method_dict, _ = get_jinja_hooks()

		self.assertIn("run_echo", method_dict)
		self.assertIs(method_dict["run_echo"], run_echo)
		self.assertNotIn("check_output", method_dict)

		# the filter only controls what's exposed to templates; the function's own
		# internal use of the imported name is completely unaffected
		self.assertEqual(method_dict["run_echo"](["echo", "ok"]).strip(), b"ok")
