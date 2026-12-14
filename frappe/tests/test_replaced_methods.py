import inspect
import os
import types
import warnings
from contextlib import contextmanager
from unittest.mock import patch

import frappe
from frappe.deprecation_dumpster import FrappeDeprecationWarning
from frappe.tests import IntegrationTestCase
from frappe.tests.test_api import FrappeAPITestCase
from frappe.tests.utils import whitelist_for_tests
from frappe.utils import deprecations

MODULE = __name__


@whitelist_for_tests(methods=["GET"])
@frappe.read_only()
def get_new_count(doctype: str) -> int:
	return 1


@whitelist_for_tests(replaced_by=f"{MODULE}.get_new_count")
def get_old_count(doctype: str, cached: bool = True) -> int:
	return get_new_count(doctype)


@whitelist_for_tests(replaced_by=f"{MODULE}.get_new_count")
@frappe.read_only()
def get_old_read_only_count(doctype: str) -> int:
	return get_new_count(doctype)


@whitelist_for_tests(replaced_by="GET /api/v2/doctype/{doctype}/count")
def get_old_count_by_route(doctype: str) -> int:
	return 1


class TestReplacedBy(IntegrationTestCase):
	def setUp(self):
		for name in ("get_old_count", "get_old_read_only_count"):
			deprecations.logged_replaced_calls.discard((frappe.local.site, f"{MODULE}.{name}"))

	def test_replaced_by_none_changes_nothing(self):
		def get_count(doctype: str) -> int:
			return 1

		fn = frappe.whitelist(methods=["GET"], replaced_by=None)(get_count)
		self.assertIs(fn.__wrapped__, get_count)
		self.assertFalse(hasattr(fn, "replaced_by"))

	def test_replaced_method_keeps_its_registration(self):
		self.assertEqual(get_old_count.replaced_by, f"{MODULE}.get_new_count")
		self.assertIn(get_old_count, frappe.whitelisted)
		self.assertEqual(
			frappe.allowed_http_methods_for_whitelisted_func[get_old_count],
			("GET", "POST", "PUT", "DELETE", "QUERY"),
		)
		self.assertEqual(get_old_count.__module__, MODULE)
		self.assertEqual(list(inspect.signature(get_old_count).parameters), ["doctype", "cached"])
		self.assertTrue(get_old_read_only_count.read_only)
		self.assertEqual(get_old_count("ToDo"), 1)

	def test_positional_arguments_are_type_checked(self):
		def get_count(doctype: str, limit: int) -> int:
			return limit

		fn = frappe.whitelist(replaced_by=f"{MODULE}.get_new_count")(get_count)
		self.assertEqual(fn("ToDo", "5"), 5)
		with self.assertRaises(frappe.FrappeTypeError):
			fn("ToDo", "five")

	def test_python_call_warns_at_the_call_site_and_logs_once(self):
		logger = frappe.logger("deprecation").name
		with not_in_test(), self.assertLogs(logger, "WARNING") as logs:
			with self.assertWarns(FrappeDeprecationWarning) as warning:
				get_old_count("ToDo")
			get_old_count("ToDo")

		self.assertEqual(warning.filename, __file__)
		self.assertEqual(len(logs.records), 1)
		self.assertIn(f"{MODULE}.get_old_count is deprecated", logs.output[0])
		self.assertIn(f"Use {MODULE}.get_new_count instead", logs.output[0])

	def test_replaced_method_is_quiet_in_tests(self):
		with warnings.catch_warnings(record=True) as caught:
			warnings.simplefilter("always")
			get_old_count("ToDo")
		self.assertFalse([w for w in caught if issubclass(w.category, FrappeDeprecationWarning)])

	def test_assert_replaced_methods_valid(self):
		self.assertReplacedMethodsValid(frappe.get_module(MODULE))

	def test_assert_replaced_methods_valid_rejects_bad_replacements(self):
		not_whitelisted = make_module(get_count_from_nowhere=f"{MODULE}.make_module")
		narrower = make_module(get_count_with_post=f"{MODULE}.get_new_count", methods=["POST"])
		missing = make_module(get_count_from_typo=f"{MODULE}.get_new_cuont")
		missing_route = make_module(get_count_from_no_route="GET /api/v2/doctype/{doctype}/counts")
		wrong_route_method = make_module(get_count_by_delete="DELETE /api/v2/doctype/{doctype}/count")
		no_replaced_methods = types.ModuleType("frappe.tests.empty_module")
		no_replaced_methods.request = frappe.request  # unbound proxy

		for module in (
			not_whitelisted,
			narrower,
			missing,
			missing_route,
			wrong_route_method,
			no_replaced_methods,
		):
			with self.assertRaises(AssertionError):
				self.assertReplacedMethodsValid(module)


class TestReplacedByOverHTTP(FrappeAPITestCase):
	def test_http_call_answers_and_logs_once(self):
		deprecations.logged_replaced_calls.discard((frappe.local.site, f"{MODULE}.get_old_count"))
		logger = frappe.logger("deprecation").name
		with not_in_test(), self.assertLogs(logger, "WARNING") as logs:
			for _ in range(2):
				response = self.post(
					self.method(f"{MODULE}.get_old_count"), {"sid": self.sid, "doctype": "ToDo"}
				)
				self.assertEqual(response.status_code, 200)
				self.assertEqual(response.json["message"], 1)

		self.assertEqual(len(logs.records), 1)


@contextmanager
def not_in_test():
	"""Turn off `in_test`, which silences the deprecation; `CI` keeps the test endpoints open."""
	with patch.object(frappe, "in_test", False), patch.dict(os.environ, {"CI": "1"}):
		yield


def make_module(methods=None, **replaced) -> types.ModuleType:
	module = types.ModuleType("frappe.tests.replaced_module")
	for name, replaced_by in replaced.items():

		def fn():
			pass

		fn.__name__ = name
		fn.__module__ = module.__name__
		setattr(module, name, frappe.whitelist(methods=methods, replaced_by=replaced_by)(fn))
	return module
