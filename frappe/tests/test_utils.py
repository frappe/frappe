# Copyright (c) 2022, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE

import io
import json
import os
import sys
from datetime import UTC, date, datetime, time, timedelta, timezone
from decimal import ROUND_HALF_UP, Decimal, localcontext
from enum import Enum
from io import StringIO
from mimetypes import guess_type
from typing import Literal
from unittest.mock import patch

import responses
from hypothesis import given
from hypothesis import strategies as st
from PIL import Image

import frappe
from frappe.installer import parse_app_name
from frappe.model.document import Document
from frappe.tests import IntegrationTestCase, MockedRequestTestCase, UnitTestCase
from frappe.utils import (
	ceil,
	dict_to_str,
	execute_in_shell,
	floor,
	flt,
	format_timedelta,
	get_bench_path,
	get_file_timestamp,
	get_identicon,
	get_link_to_report,
	get_safe_filters,
	get_site_info,
	get_sites,
	get_url,
	is_valid_iban,
	money_in_words,
	parse_and_map_trackers_from_url,
	parse_timedelta,
	random_string,
	remove_blanks,
	safe_json_loads,
	scrub_urls,
	validate_email_address,
	validate_name,
	validate_phone_number_with_country_code,
	validate_url,
)
from frappe.utils.change_log import (
	check_for_update,
	get_source_url,
	parse_github_url,
	parse_latest_non_beta_release,
)
from frappe.utils.data import (
	add_to_date,
	add_trackers_to_url,
	add_years,
	cast,
	cint,
	comma_and,
	comma_or,
	compare,
	cstr,
	duration_to_seconds,
	evaluate_filters,
	expand_relative_urls,
	format_duration,
	get_datetime,
	get_first_day_of_week,
	get_image_thumbnail_uri,
	get_time,
	get_timedelta,
	get_timespan_date_range,
	get_url_to_form,
	get_year_ending,
	getdate,
	is_invalid_date_string,
	map_trackers,
	now_datetime,
	nowtime,
	orjson_dumps,
	pretty_date,
	rounded,
	sha256_hash,
	to_timedelta,
	validate_python_code,
)
from frappe.utils.dateutils import get_dates_from_timegrain
from frappe.utils.diff import _get_value_from_version, get_version_diff, version_query
from frappe.utils.identicon import Identicon
from frappe.utils.image import optimize_image, strip_exif_data
from frappe.utils.make_random import can_make, get_random, how_many
from frappe.utils.response import json_handler
from frappe.utils.synchronization import LockTimeoutError, filelock
from frappe.utils.typing_validations import FrappeTypeError, validate_argument_types


class Capturing(list):
	# ref: https://stackoverflow.com/a/16571630/10309266
	def __enter__(self):
		self._stdout = sys.stdout
		sys.stdout = self._stringio = StringIO()
		return self

	def __exit__(self, *args):
		self.extend(self._stringio.getvalue().splitlines())
		del self._stringio
		sys.stdout = self._stdout


class TestFilters(IntegrationTestCase):
	def test_simple_dict(self):
		self.assertTrue(evaluate_filters({"doctype": "User", "status": "Open"}, {"status": "Open"}))
		self.assertFalse(evaluate_filters({"doctype": "User", "status": "Open"}, {"status": "Closed"}))

	def test_multiple_dict(self):
		self.assertTrue(
			evaluate_filters(
				{"doctype": "User", "status": "Open", "name": "Test 1"},
				{"status": "Open", "name": "Test 1"},
			)
		)
		self.assertFalse(
			evaluate_filters(
				{"doctype": "User", "status": "Open", "name": "Test 1"},
				{"status": "Closed", "name": "Test 1"},
			)
		)

	def test_list_filters(self):
		self.assertTrue(
			evaluate_filters(
				{"doctype": "User", "status": "Open", "name": "Test 1"},
				[{"status": "Open"}, {"name": "Test 1"}],
			)
		)
		self.assertFalse(
			evaluate_filters(
				{"doctype": "User", "status": "Open", "name": "Test 1"},
				[{"status": "Open"}, {"name": "Test 2"}],
			)
		)

	def test_list_filters_as_list(self):
		self.assertTrue(
			evaluate_filters(
				{"doctype": "User", "status": "Open", "name": "Test 1"},
				[["status", "=", "Open"], ["name", "=", "Test 1"]],
			)
		)
		self.assertFalse(
			evaluate_filters(
				{"doctype": "User", "status": "Open", "name": "Test 1"},
				[["status", "=", "Open"], ["name", "=", "Test 2"]],
			)
		)

	def test_lt_gt(self):
		self.assertTrue(
			evaluate_filters(
				{"doctype": "User", "status": "Open", "age": 20},
				{"status": "Open", "age": (">", 10)},
			)
		)
		self.assertFalse(
			evaluate_filters(
				{"doctype": "User", "status": "Open", "age": 20},
				{"status": "Open", "age": (">", 30)},
			)
		)

	def test_date_time(self):
		# date fields
		self.assertTrue(
			evaluate_filters(
				{"doctype": "User", "birth_date": "2023-02-28"},
				[("User", "birth_date", ">", "01-04-2022")],
			)
		)
		self.assertFalse(
			evaluate_filters(
				{"doctype": "User", "birth_date": "2023-02-28"},
				[("User", "birth_date", "<", "28-02-2023")],
			)
		)

		# datetime fields
		self.assertTrue(
			evaluate_filters(
				{"doctype": "User", "last_active": "2023-02-28 15:14:56"},
				[("User", "last_active", ">", "01-04-2022 00:00:00")],
			)
		)
		self.assertFalse(
			evaluate_filters(
				{"doctype": "User", "last_active": "2023-02-28 15:14:56"},
				[("User", "last_active", "<", "28-02-2023 00:00:00")],
			)
		)

	def test_filter_evaluation(self):
		doc = {
			"doctype": "User",
			"username": "test_abc",
			"prefix": "startswith",
			"suffix": "endswith",
			"empty": None,
			"number": 0,
		}

		test_cases = [
			([["username", "like", "test"]], True),
			([["username", "like", "user1"]], False),
			([["username", "not like", "test"]], False),
			([["username", "not like", "user1"]], True),
			([["prefix", "like", "start%"]], True),
			([["prefix", "not like", "end%"]], True),
			([["suffix", "like", "%with"]], True),
			([["suffix", "not like", "%end"]], True),
			([["suffix", "is", "set"]], True),
			([["suffix", "is", "not set"]], False),
			([["empty", "is", "set"]], False),
			([["empty", "is", "not set"]], True),
			([["number", "is", "set"]], True),
		]

		for filter, expected_result in test_cases:
			self.assertEqual(evaluate_filters(doc, filter), expected_result, msg=f"{filter}")

	def test_timespan(self):
		doc = {
			"doctype": "User",
			"last_password_reset_date": getdate(),
		}
		self.assertTrue(evaluate_filters(doc, [("last_password_reset_date", "Timespan", "today")]))
		self.assertFalse(evaluate_filters(doc, [("last_password_reset_date", "Timespan", "last year")]))

		doc = {
			"doctype": "User",
			"last_password_reset_date": None,
		}
		self.assertFalse(evaluate_filters(doc, [("last_password_reset_date", "Timespan", "today")]))

	def test_time_comparison(self):
		self.assertFalse(compare(time(8), "=", time(9), "Time"))
		self.assertTrue(compare(time(8), "<", "09:00:00", "Time"))
		self.assertTrue(compare(time(8, microsecond=1), "=", timedelta(hours=8, microseconds=1), "Time"))

	def test_between_operator(self):
		"""Test 'between' operator for inclusive range checks."""
		# Numbers
		self.assertTrue(compare(5, "between", [1, 10]))
		self.assertTrue(compare(1, "between", [1, 10]))
		self.assertTrue(compare(10, "between", [1, 10]))
		self.assertFalse(compare(0, "between", [1, 10]))
		self.assertFalse(compare(11, "between", [1, 10]))
		self.assertFalse(compare(None, "between", [1, 10]))

		# Numbers with fieldtype casting
		self.assertTrue(compare("5", "between", ["1", "10"], "Int"))
		self.assertFalse(compare("0", "between", ["1", "10"], "Int"))

		# Dates
		self.assertTrue(compare("2024-06-15", "between", ["2024-01-01", "2024-12-31"], "Date"))
		self.assertTrue(compare("2024-01-01", "between", ["2024-01-01", "2024-12-31"], "Date"))
		self.assertTrue(compare("2024-12-31", "between", ["2024-01-01", "2024-12-31"], "Date"))
		self.assertFalse(compare("2023-12-31", "between", ["2024-01-01", "2024-12-31"], "Date"))
		self.assertFalse(compare(None, "between", ["2024-01-01", "2024-12-31"], "Date"))

		# Datetime: date-only upper bound includes the full final day (matches DB between)
		self.assertTrue(compare("2024-12-31 15:30:00", "between", ["2024-01-01", "2024-12-31"], "Datetime"))
		self.assertTrue(compare("2024-12-31 23:59:59", "between", ["2024-01-01", "2024-12-31"], "Datetime"))
		self.assertFalse(compare("2025-01-01 00:00:00", "between", ["2024-01-01", "2024-12-31"], "Datetime"))
		# Explicit datetime upper bound is not expanded to end-of-day
		self.assertFalse(
			compare(
				"2024-12-31 15:30:00",
				"between",
				["2024-01-01 00:00:00", "2024-12-31 12:00:00"],
				"Datetime",
			)
		)

		# evaluate_filters: API lowercase and UI capitalized form
		doc = {"doctype": "User", "birth_date": "2024-06-15"}
		self.assertTrue(evaluate_filters(doc, [("birth_date", "between", ["2024-01-01", "2024-12-31"])]))
		self.assertTrue(evaluate_filters(doc, [("birth_date", "Between", ["2024-01-01", "2024-12-31"])]))
		self.assertFalse(evaluate_filters(doc, [("birth_date", "between", ["2025-01-01", "2025-12-31"])]))

	def test_between_iso_datetime_bounds(self):
		bounds = ["2024-12-31T11:00:00", "2024-12-31T12:00:00"]
		self.assertFalse(compare("2024-12-31 10:59:59", "between", bounds, "Datetime"))
		self.assertTrue(compare("2024-12-31 11:00:00", "between", bounds, "Datetime"))
		self.assertTrue(compare("2024-12-31 12:00:00", "between", bounds, "Datetime"))
		self.assertFalse(compare("2024-12-31 12:00:01", "between", bounds, "Datetime"))

	def test_between_datetime_bounds_with_timezone_offset(self):
		with self.change_settings("System Settings", time_zone="Asia/Kolkata"):
			utc_bounds = ["2024-12-31T11:00:00.000Z", "2024-12-31T12:00:00.000Z"]
			self.assertFalse(compare("2024-12-31 11:00:00", "between", utc_bounds, "Datetime"))
			self.assertTrue(compare("2024-12-31 16:30:00", "between", utc_bounds, "Datetime"))
			self.assertTrue(compare("2024-12-31 17:30:00", "between", utc_bounds, "Datetime"))
			self.assertFalse(compare("2024-12-31 17:30:01", "between", utc_bounds, "Datetime"))

			offset_bounds = ["2024-12-31 11:00:00+05:30", "2024-12-31 12:00:00+05:30"]
			self.assertTrue(compare("2024-12-31 11:00:00", "between", offset_bounds, "Datetime"))
			self.assertFalse(compare("2024-12-31 12:00:01", "between", offset_bounds, "Datetime"))

			utc_offset_bounds = ["2024-12-31 11:00:00+00:00", "2024-12-31 12:00:00+00:00"]
			self.assertTrue(compare("2024-12-31 11:30:00+00:00", "between", utc_offset_bounds, "Datetime"))
			self.assertFalse(compare("2024-12-31 12:00:01+00:00", "between", utc_offset_bounds, "Datetime"))

	def test_is_operator(self):
		"""Test 'is' operator for checking if values are set or not set."""
		# Test "is set" with different fieldtypes and values
		self.assertTrue(compare("1", "is", "set", "Int"))
		self.assertTrue(compare(1, "is", "set", "Int"))
		self.assertTrue(compare(0, "is", "set", "Int"))  # 0 is considered "set"
		self.assertTrue(compare("hello", "is", "set", "Data"))
		self.assertTrue(compare(0.0, "is", "set", "Float"))

		# Test "is set" with unset values - None should always be "not set" regardless of fieldtype
		self.assertFalse(compare(None, "is", "set", "Int"))
		self.assertFalse(compare(None, "is", "set", "Float"))
		self.assertFalse(compare(None, "is", "set", "Check"))
		self.assertFalse(compare(None, "is", "set", "Data"))
		self.assertFalse(compare("", "is", "set"))
		self.assertFalse(compare("", "is", "set", "Data"))
		self.assertFalse(compare(None, "is", "set"))

		# Test "is not set" with set values
		self.assertFalse(compare("1", "is", "not set", "Int"))
		self.assertFalse(compare(1, "is", "not set", "Int"))
		self.assertFalse(compare(0, "is", "not set", "Int"))
		self.assertFalse(compare("hello", "is", "not set", "Data"))
		self.assertFalse(compare(0.0, "is", "not set", "Float"))

		# Test "is not set" with unset values - None should always be "not set" regardless of fieldtype
		self.assertTrue(compare(None, "is", "not set", "Int"))
		self.assertTrue(compare(None, "is", "not set", "Float"))
		self.assertTrue(compare(None, "is", "not set", "Check"))
		self.assertTrue(compare(None, "is", "not set", "Data"))
		self.assertTrue(compare("", "is", "not set"))
		self.assertTrue(compare("", "is", "not set", "Data"))
		self.assertTrue(compare(None, "is", "not set"))

	def test_in_operators(self):
		"""Test 'in' and 'not in' operators with and without fieldtype casting."""
		test_list = ["a", "b", "c"]

		# Test "in" operator without fieldtype
		self.assertTrue(compare("a", "in", test_list))
		self.assertFalse(compare("", "in", test_list))
		self.assertFalse(compare("d", "in", test_list))
		self.assertFalse(compare(None, "in", test_list))

		# Test "not in" operator without fieldtype
		self.assertFalse(compare("a", "not in", test_list))
		self.assertTrue(compare("", "not in", test_list))
		self.assertTrue(compare("d", "not in", test_list))
		self.assertTrue(compare(None, "not in", test_list))

		# Test "in" operator with fieldtype casting - only first value should be cast
		string_list = ["1", "2", "3"]
		self.assertTrue(compare(1, "in", string_list, "Data"))
		self.assertTrue(compare("2", "in", string_list, "Data"))
		self.assertFalse(compare(4, "in", string_list, "Data"))

		# Test type mismatch: Int fieldtype with string list (val2 is NOT cast)
		mixed_list = ["1", "2", "3"]
		self.assertFalse(compare("1", "in", mixed_list, "Int"))
		self.assertFalse(compare(1, "in", mixed_list, "Int"))

		# Test with matching types: Int fieldtype with int list
		int_list = [1, 2, 3]
		self.assertTrue(compare("1", "in", int_list, "Int"))
		self.assertTrue(compare(2, "in", int_list, "Int"))
		self.assertFalse(compare("4", "in", int_list, "Int"))

		# Test "not in" operator with fieldtype casting
		self.assertFalse(compare(1, "not in", string_list, "Data"))
		self.assertFalse(compare("2", "not in", string_list, "Data"))
		self.assertTrue(compare(4, "not in", string_list, "Data"))

		# Test "not in" with type mismatch
		self.assertTrue(compare("1", "not in", mixed_list, "Int"))
		self.assertFalse(compare("1", "not in", int_list, "Int"))

		# Test with Float fieldtype
		float_list = [1.5, 2.5, 3.5]
		self.assertTrue(compare("1.5", "in", float_list, "Float"))
		self.assertFalse(compare("4.5", "in", float_list, "Float"))

		# Test None with "in"/"not in" operators - None should not be cast
		self.assertFalse(compare(None, "in", [""], "Data"))
		self.assertFalse(compare(None, "in", [0], "Int"))
		self.assertFalse(compare(None, "in", [0.0], "Float"))
		self.assertFalse(compare(None, "in", ["", "test"], "Data"))
		self.assertTrue(compare(None, "in", [None, "test"], "Data"))

		# Test "not in" with None
		self.assertTrue(compare(None, "not in", [""], "Data"))
		self.assertTrue(compare(None, "not in", [0], "Int"))
		self.assertTrue(compare(None, "not in", [0.0], "Float"))
		self.assertTrue(compare(None, "not in", ["", "test"], "Data"))
		self.assertFalse(compare(None, "not in", [None, "test"], "Data"))

	def test_is_operator_case_insensitive(self):
		"""Test that 'is' operator patterns are case insensitive."""
		self.assertTrue(compare("value", "is", "SET"))
		self.assertTrue(compare("value", "is", "Set"))
		self.assertTrue(compare("value", "is", "set"))

		self.assertTrue(compare(None, "is", "NOT SET"))
		self.assertTrue(compare(None, "is", "Not Set"))
		self.assertTrue(compare(None, "is", "not set"))

	def test_get_link_to_report_with_between_filter(self):
		filters = {
			"creation": [["between", ["2024-01-01", "2024-12-31"]]],
		}
		link = get_link_to_report(name="ToDo", filters=filters)
		self.assertIn('creation=["between",["2024-01-01","2024-12-31"]]', link)

	def test_safe_filters_scientific_notation(self):
		self.assertEqual(get_safe_filters("3E002"), "3E002")
		self.assertEqual(get_safe_filters("1E5"), "1E5")
		self.assertEqual(get_safe_filters("2e10"), "2e10")
		self.assertEqual(get_safe_filters("1.5"), "1.5")
		self.assertEqual(get_safe_filters("Infinity"), "Infinity")
		self.assertEqual(get_safe_filters("NaN"), "NaN")

	def test_safe_filters_json(self):
		self.assertEqual(get_safe_filters('{"name": "ABC"}'), {"name": "ABC"})
		self.assertEqual(get_safe_filters('[["name", "=", "ABC"]]'), [["name", "=", "ABC"]])
		# FrappeClient encodes scalar filters via frappe.as_json — must still unwrap
		self.assertEqual(get_safe_filters('"ABC"'), "ABC")
		self.assertIsNone(get_safe_filters("null"))
		self.assertIs(get_safe_filters("true"), True)
		self.assertIs(get_safe_filters("false"), False)

	def test_safe_filters_non_string(self):
		self.assertEqual(get_safe_filters({"name": "ABC"}), {"name": "ABC"})
		self.assertEqual(get_safe_filters([["name", "=", "ABC"]]), [["name", "=", "ABC"]])
		self.assertIsNone(get_safe_filters(None))


class TestMoney(IntegrationTestCase):
	def test_money_in_words(self):
		test_cases = {
			"BHD": [
				(5000, "BHD Five Thousand only."),
				(5000.0, "BHD Five Thousand only."),
				(0.1, "One Hundred Fils only."),
				(0, "BHD Zero only."),
				("Fail", ""),
			],
			"NGN": [
				(5000, "NGN Five Thousand only."),
				(5000.0, "NGN Five Thousand only."),
				(0.1, "Ten Kobo only."),
				(0, "NGN Zero only."),
				("Fail", ""),
			],
			"MRU": [
				(5000, "MRU Five Thousand only."),
				(5000.0, "MRU Five Thousand only."),
				(1.4, "MRU One and Two Khoums only."),
				(0.2, "One Khoums only."),
				(0, "MRU Zero only."),
				("Fail", ""),
			],
			"USD": [
				(0.29, "Twenty Nine Cent only."),
				(0.57, "Fifty Seven Cent only."),
				(0.58, "Fifty Eight Cent only."),
				(1.57, "USD One and Fifty Seven Cent only."),
			],
		}

		for currency, cases in test_cases.items():
			for money, expected_words in cases:
				words = money_in_words(money, currency)
				self.assertEqual(
					words,
					expected_words,
					f"{words} is not the same as {expected_words}",
				)

	def test_money_in_words_without_fraction(self):
		# VND doesn't have fractions
		words = money_in_words("42.01", "VND")
		self.assertEqual(words, "VND Forty Two only.")


class TestDataManipulation(IntegrationTestCase):
	def test_scrub_urls(self):
		html = """
			<p>You have a new message from: <b>John</b></p>
			<p>Hey, wassup!</p>
			<div class="more-info">
				<a href="http://test.com">Test link 1</a>
				<a href="/about">Test link 2</a>
				<a href="login">Test link 3</a>
				<img src="/assets/frappe/test.jpg">
			</div>
			<div style="background-image: url('/assets/frappe/bg.jpg')">
				Please mail us at <a href="mailto:test@example.com">email</a>
			</div>
		"""

		html = scrub_urls(html)
		url = get_url()

		self.assertTrue('<a href="http://test.com">Test link 1</a>' in html)
		self.assertTrue(f'<a href="{url}/about">Test link 2</a>' in html)
		self.assertTrue(f'<a href="{url}/login">Test link 3</a>' in html)
		self.assertTrue(f'<img src="{url}/assets/frappe/test.jpg">' in html)
		self.assertTrue(f"style=\"background-image: url('{url}/assets/frappe/bg.jpg') !important\"" in html)
		self.assertTrue('<a href="mailto:test@example.com">email</a>' in html)


class TestFieldCasting(IntegrationTestCase):
	def test_str_types(self):
		STR_TYPES = (
			"Data",
			"Text",
			"Small Text",
			"Long Text",
			"Text Editor",
			"Select",
			"Link",
			"Dynamic Link",
		)
		for fieldtype in STR_TYPES:
			self.assertIsInstance(cast(fieldtype, value=None), str)
			self.assertIsInstance(cast(fieldtype, value="12-12-2021"), str)
			self.assertIsInstance(cast(fieldtype, value=""), str)
			self.assertIsInstance(cast(fieldtype, value=[]), str)
			self.assertIsInstance(cast(fieldtype, value=set()), str)

	def test_float_types(self):
		FLOAT_TYPES = ("Currency", "Float", "Percent")
		for fieldtype in FLOAT_TYPES:
			self.assertIsInstance(cast(fieldtype, value=None), float)
			self.assertIsInstance(cast(fieldtype, value=1.12), float)
			self.assertIsInstance(cast(fieldtype, value=112), float)

	def test_int_types(self):
		INT_TYPES = ("Int", "Check")

		for fieldtype in INT_TYPES:
			self.assertIsInstance(cast(fieldtype, value=None), int)
			self.assertIsInstance(cast(fieldtype, value=1.12), int)
			self.assertIsInstance(cast(fieldtype, value=112), int)

	def test_datetime_types(self):
		self.assertIsInstance(cast("Datetime", value=None), datetime)
		self.assertIsInstance(cast("Datetime", value="12-2-22"), datetime)

	def test_date_types(self):
		self.assertIsInstance(cast("Date", value=None), date)
		self.assertIsInstance(cast("Date", value="12-12-2021"), date)

	def test_time_types(self):
		self.assertIsInstance(cast("Time", value=None), timedelta)
		self.assertIsInstance(cast("Time", value="12:03:34"), timedelta)


class TestMathUtils(IntegrationTestCase):
	def test_floor(self):
		from decimal import Decimal

		self.assertEqual(floor(2), 2)
		self.assertEqual(floor(12.32904), 12)
		self.assertEqual(floor(22.7330), 22)
		self.assertEqual(floor("24.7"), 24)
		self.assertEqual(floor("26.7"), 26)
		self.assertEqual(floor(Decimal("29.45")), 29)

	def test_ceil(self):
		from decimal import Decimal

		self.assertEqual(ceil(2), 2)
		self.assertEqual(ceil(12.32904), 13)
		self.assertEqual(ceil(22.7330), 23)
		self.assertEqual(ceil("24.7"), 25)
		self.assertEqual(ceil("26.7"), 27)
		self.assertEqual(ceil(Decimal("29.45")), 30)


class TestHTMLUtils(IntegrationTestCase):
	def test_clean_email_html(self):
		from frappe.utils.html_utils import clean_email_html

		sample = """<script>a=b</script><h1>Hello</h1><p>Para</p>"""
		clean = clean_email_html(sample)
		self.assertFalse("<script>" in clean)
		self.assertTrue("<h1>Hello</h1>" in clean)

		sample = """<style>body { font-family: Arial }</style><h1>Hello</h1><p>Para</p>"""
		clean = clean_email_html(sample)
		self.assertFalse("<style>" in clean)
		self.assertTrue("<h1>Hello</h1>" in clean)

		sample = """<h1>Hello</h1><p>Para</p><a href="http://test.com">text</a>"""
		clean = clean_email_html(sample)
		self.assertTrue("<h1>Hello</h1>" in clean)
		self.assertTrue('<a href="http://test.com" rel="noopener noreferrer">text</a>' in clean)

	def test_sanitize_html(self):
		from frappe.utils.html_utils import sanitize_html

		clean = sanitize_html("<ol data-list='ordered' unknown_attr='xyz'></ol>")
		self.assertIn("ordered", clean)
		self.assertNotIn("xyz", clean)

		# content that happens to parse as JSON is still sanitized when it carries tags
		self.assertNotIn("<script>", sanitize_html('"<script>alert(1)</script>"'))
		self.assertNotIn("<script>", sanitize_html('["<script>alert(1)</script>"]'))
		self.assertNotIn("<script>", sanitize_html('{"x": "<script>alert(1)</script>"}'))

		# tag-free content (including JSON) is returned unchanged
		self.assertEqual(sanitize_html('[["name", "=", "x"]]'), '[["name", "=", "x"]]')
		self.assertEqual(sanitize_html("plain text"), "plain text")

	def test_sanitize_html_payload(self):
		import json

		from frappe.utils.html_utils import sanitize_html, sanitize_html_payload

		# a web form submission: the Text Editor value carries a quoted attribute, and
		# sanitizing the serialized payload would rewrite that quote as `&quot;` and
		# leave the JSON unparseable
		payload = json.dumps({"requirement": '<div class="ql-editor read-mode"><p>Hi</p></div>'})
		self.assertEqual(sanitize_html_payload(payload), payload)
		self.assertEqual(json.loads(sanitize_html_payload(payload)), json.loads(payload))

		# markup inside a payload is still sanitized, at every depth
		for unsafe in (
			'"<script>alert(1)</script>"',
			'["<script>alert(1)</script>"]',
			'{"x": "<script>alert(1)</script>"}',
			'{"a": {"b": ["<img src=x onerror=alert(1)>"]}}',
		):
			clean = sanitize_html_payload(unsafe)
			self.assertNotIn("<script>", clean)
			self.assertNotIn("onerror", clean)

		# a payload nested inside another payload is handled too
		nested = json.dumps({"args": json.dumps({"desc": "<script>alert(1)</script>"})})
		self.assertNotIn("<script>", sanitize_html_payload(nested))
		self.assertEqual(json.loads(json.loads(sanitize_html_payload(nested))["args"])["desc"], "")

		# tag-free content is returned unchanged
		for untouched in ('[["name", "=", "x"]]', "plain text", "1-10", "", "null"):
			self.assertEqual(sanitize_html_payload(untouched), untouched)

		# content that is not JSON is sanitized exactly as before
		html = "<script>alert(1)</script><p>hi</p>"
		self.assertEqual(sanitize_html_payload(html), sanitize_html(html))

		# non-strings are left alone
		self.assertEqual(sanitize_html_payload(None), None)

		# a guest can post arbitrarily nested JSON cheaply (two bytes a level), so the
		# walk is bounded; past the bound it sanitizes the text as one blob instead of
		# running the interpreter out of stack
		self.assertEqual(sanitize_html_payload("[" * 5000 + "]" * 5000), "[" * 5000 + "]" * 5000)
		buried = json.dumps(json.loads("[" * 800 + '"<script>alert(1)</script>"' + "]" * 800))
		self.assertNotIn("<script>", sanitize_html_payload(buried))

		# a payload at a realistic depth is still walked, not treated as one blob
		nested_doc = json.dumps({"doc": {"items": [{"description": '<div class="x"><p>hi</p></div>'}]}})
		self.assertEqual(sanitize_html_payload(nested_doc), nested_doc)

	def test_sanitize_html_data_uri(self):
		from frappe.utils.html_utils import sanitize_html, sanitize_html_payload

		png = '<img src="data:image/png;base64,iVBORw0KGgo=">'
		self.assertEqual(sanitize_html(png), png)
		named = '<img src="data:image/png;filename=a.png;base64,iVBORw0KGgo=">'
		self.assertEqual(sanitize_html(named), named)
		payload = json.dumps({"description": f"<p>{png}</p>"})
		self.assertEqual(sanitize_html_payload(payload), payload)

		for unsafe in (
			'<img src="data:image/svg+xml;base64,PHN2Zz4=">',
			'<img src="data:text/html;base64,PHNjcmlwdD4=">',
			'<img src="data:image/png;filename=a.exe;base64,iVBORw0KGgo=">',
			'<img src="data:image/png;charset=x;base64,iVBORw0KGgo=">',
			'<img src="data:image/png,<svg onload=alert(1)>">',
			'<img src="&#100;ata:text/html,x">',
			'<img srcset="data:image/png;base64,iVBORw0KGgo= 1x">',
			'<a href="data:image/png;base64,iVBORw0KGgo=">x</a>',
			'<a href="data:text/html,<script>alert(1)</script>">x</a>',
			'<iframe src="data:text/html,<script>alert(1)</script>"></iframe>',
		):
			self.assertNotIn("data:", sanitize_html(unsafe).lower(), unsafe)

		for unsafe in (
			'<a href="da\tta:text/html,<script>alert(1)</script>">x</a>',
			'<a href="da&#9;ta:text/html,x">x</a>',
			'<a href="d\nata:text/html,x">x</a>',
			'<a href="\x01data:text/html,x">x</a>',
			'<img src="data\t:image/svg+xml;base64,PHN2Zz4=">',
		):
			self.assertNotIn("href", sanitize_html(unsafe), unsafe)
			self.assertNotIn("src", sanitize_html(unsafe), unsafe)

		for text in ('<img src="/a.png" alt="Data: sales chart">', '<span title="data: x">s</span>'):
			self.assertEqual(sanitize_html(text), text)

	def test_sanitize_svg(self):
		from frappe.utils.html_utils import sanitize_svg

		clean = sanitize_svg('<svg onload="alert(1)"><script>alert(1)</script><circle r="4"/></svg>')
		self.assertIn("<circle", clean)
		self.assertNotIn("script", clean)
		self.assertNotIn("onload", clean)

		self.assertIsNone(sanitize_svg(None))

	def test_md_to_html_with_html_tag_over_lines(self):
		from frappe.utils import md_to_html

		source = '<table border="1"\n\tstyle="width:100%">\n<tr><td>Snack</td></tr>\n</table>'
		html = md_to_html(source)
		self.assertIn("<td>Snack</td>", html)
		self.assertIsNone(html.toc_html)


class TestValidationUtils(IntegrationTestCase):
	def test_valid_url(self):
		# Edge cases
		self.assertFalse(validate_url(""))
		self.assertFalse(validate_url(None))

		# Valid URLs
		self.assertTrue(validate_url("https://google.com"))
		self.assertTrue(validate_url("http://frappe.io", throw=True))

		# Invalid URLs without throw
		self.assertFalse(validate_url("google.io"))
		self.assertFalse(validate_url("google.io"))

		# Invalid URL with throw
		self.assertRaises(frappe.ValidationError, validate_url, "frappe", throw=True)

		# Scheme validation
		self.assertFalse(validate_url("https://google.com", valid_schemes="http"))
		self.assertTrue(validate_url("ftp://frappe.cloud", valid_schemes=["https", "ftp"]))
		self.assertFalse(validate_url("bolo://frappe.io", valid_schemes=("http", "https", "ftp", "ftps")))
		self.assertRaises(
			frappe.ValidationError,
			validate_url,
			"gopher://frappe.io",
			valid_schemes="https",
			throw=True,
		)

	def test_valid_email(self):
		# Edge cases
		self.assertFalse(validate_email_address(""))
		self.assertFalse(validate_email_address(None))

		# Valid addresses
		self.assertTrue(validate_email_address("someone@frappe.com"))
		self.assertTrue(validate_email_address("someone@frappe.com, anyone@frappe.io"))
		self.assertTrue(validate_email_address("test%201@frappe.com"))

		# Invalid address
		self.assertFalse(validate_email_address("someone"))
		self.assertFalse(validate_email_address("someone@----.com"))
		self.assertFalse(validate_email_address("test 1@frappe.com"))
		self.assertFalse(validate_email_address("test@example.com test2@example.com,undisclosed-recipient"))

		# Invalid with throw
		self.assertRaises(
			frappe.InvalidEmailAddressError,
			validate_email_address,
			"someone.com",
			throw=True,
		)

		self.assertEqual(validate_email_address("Some%20One@frappe.com"), "Some%20One@frappe.com")
		self.assertEqual(
			validate_email_address("erp+Job%20Applicant=JA00004@frappe.com"),
			"erp+Job%20Applicant=JA00004@frappe.com",
		)

		# RFC 5322 format - Display name with comma (main bug fix)
		self.assertEqual(
			validate_email_address('"Lastname, Firstname" <test@example.com>'), "test@example.com"
		)
		self.assertEqual(validate_email_address('"Doe, John" <john.doe@example.com>'), "john.doe@example.com")

		# RFC 5322 format - Display name without comma
		self.assertEqual(validate_email_address("Test User <test@example.com>"), "test@example.com")

		# RFC 5322 format - Multiple emails
		self.assertEqual(
			validate_email_address('"Last, First" <test1@example.com>, "Another, Name" <test2@example.com>'),
			"test1@example.com, test2@example.com",
		)

		# RFC 5322 format - Mixed with plain emails
		self.assertEqual(
			validate_email_address("Test User <test@example.com>, plain@example.com"),
			"test@example.com, plain@example.com",
		)

		# Emails with newlines
		self.assertEqual(
			validate_email_address("test1@example.com\ntest2@example.com"),
			"test1@example.com, test2@example.com",
		)

		# Undisclosed recipients should be filtered
		self.assertEqual(validate_email_address("undisclosed-recipients:;"), "")
		self.assertEqual(
			validate_email_address("test@example.com, undisclosed-recipients:;"), "test@example.com"
		)

		# Recover valid addresses from a list that contains malformed entries.
		# Previously a single bad entry (here: `foo@bar.baz@baz`) caused strict
		# mode to drop the whole list including the valid `bar@bar.baz`.
		self.assertEqual(
			validate_email_address("invalid, foo@bar.baz@baz, bar@bar.baz"),
			"bar@bar.baz",
		)

		# Quoted display name preserved on the slow path: one entry is bad
		# (`bad@@email`), but the valid `john@example.com` must still be
		# recovered without the quoted comma in the display name corrupting
		# the split.
		self.assertEqual(
			validate_email_address('"Smith, John" <john@example.com>, bad@@email'),
			"john@example.com",
		)

		# Silently-truncated inputs must be rejected, not sanitized.
		# `alice@example.com)` should NOT become `alice@example.com` just
		# because the parser can extract a clean prefix.
		self.assertFalse(validate_email_address("alice@example.com)"))
		self.assertFalse(validate_email_address("alice@example.com (unclosed comment"))
		self.assertFalse(validate_email_address("alice@[192.168.0.1"))

		# Trailing garbage after a valid prefix must be rejected. The parser
		# returns these addrs as-is (with the trailing chars attached); only a
		# full-string regex anchor catches them. `re.match` would have accepted
		# the valid prefix and ignored the tail.
		self.assertFalse(validate_email_address("alice@example.com."))
		self.assertFalse(validate_email_address("alice@example.com.."))
		self.assertFalse(validate_email_address("alice@example.com#fragment"))
		self.assertFalse(validate_email_address("alice@example.com\x00"))

		# CRLF separator (Windows-style line endings)
		self.assertEqual(
			validate_email_address("test1@example.com\r\ntest2@example.com"),
			"test1@example.com, test2@example.com",
		)

		# Throw mode rejects silently-truncated input
		self.assertRaises(
			frappe.InvalidEmailAddressError,
			validate_email_address,
			"alice@example.com)",
			throw=True,
		)

	def test_valid_phone(self):
		valid_phones = ["+91 1234567890", ""]

		for phone in valid_phones:
			validate_phone_number_with_country_code(phone, "field")
		self.assertRaises(
			frappe.InvalidPhoneNumberError,
			validate_phone_number_with_country_code,
			"+420 1234567890",
			"field",
		)

	def test_validate_name(self):
		valid_names = ["", "abc", "asd a13", "asd-asd"]
		for name in valid_names:
			validate_name(name, True)

		invalid_names = ["asd$wat", "asasd/ads"]
		for name in invalid_names:
			self.assertRaises(frappe.InvalidNameError, validate_name, name, True)

	def test_validate_iban(self):
		valid_ibans = [
			"GB82 WEST 1234 5698 7654 32",
			"DE91 1000 0000 0123 4567 89",
			"FR76 3000 6000 0112 3456 7890 189",
		]

		invalid_ibans = [
			# wrong checksum (3rd place)
			"GB72 WEST 1234 5698 7654 32",
			"DE81 1000 0000 0123 4567 89",
			"FR66 3000 6000 0112 3456 7890 189",
		]

		for iban in valid_ibans:
			self.assertTrue(is_valid_iban(iban))

		for not_iban in invalid_ibans:
			self.assertFalse(is_valid_iban(not_iban))

	def test_parse_json_passthrough_and_decode(self):
		from frappe.utils.data import parse_json

		# already-native values pass through untouched (the new JSON request-body path)
		self.assertEqual(parse_json({"a": 1}), {"a": 1})
		self.assertEqual(parse_json([1, 2]), [1, 2])
		self.assertEqual(parse_json(None), None)
		self.assertEqual(parse_json(1), 1)

		# strings still decode (legacy form-encoded path)
		self.assertEqual(parse_json('{"a": 1}'), {"a": 1})
		self.assertEqual(parse_json("[1, 2]"), [1, 2])

		# decoded dicts become frappe._dict (attribute access)
		self.assertEqual(parse_json('{"a": 1}').a, 1)


class TestImage(IntegrationTestCase):
	def test_strip_exif_data(self):
		original_image = Image.open(frappe.get_app_path("frappe", "tests", "data", "exif_sample_image.jpg"))
		original_image_content = open(
			frappe.get_app_path("frappe", "tests", "data", "exif_sample_image.jpg"),
			mode="rb",
		).read()

		new_image_content = strip_exif_data(original_image_content, "image/jpeg")
		new_image = Image.open(io.BytesIO(new_image_content))

		self.assertEqual(new_image._getexif(), None)
		self.assertNotEqual(original_image._getexif(), new_image._getexif())

		# Testing idempotency of strip_exif_data()
		restripped_image_content = strip_exif_data(new_image_content, "image/jpeg")
		self.assertEqual(restripped_image_content, new_image_content)

	def test_image_thumbnail_does_not_read_outside_public_or_private(self):
		sample = frappe.get_app_path("frappe", "tests", "data", "exif_sample_image.jpg")
		secret = frappe.get_site_path("private", "files", "thumbnail_traversal_secret.jpg")
		os.makedirs(os.path.dirname(secret), exist_ok=True)
		with open(sample, "rb") as src, open(secret, "wb") as dst:
			dst.write(src.read())
		self.addCleanup(os.remove, secret)

		frappe.local._print_thumbnail_cache = {}
		url = "/../private/files/thumbnail_traversal_secret.jpg"
		self.assertEqual(get_image_thumbnail_uri(url), url)

		link = frappe.get_site_path("public", "files", "thumbnail_traversal_link.jpg")
		os.symlink(os.path.abspath(secret), link)
		self.addCleanup(os.remove, link)
		self.assertEqual(
			get_image_thumbnail_uri("/files/thumbnail_traversal_link.jpg"),
			"/files/thumbnail_traversal_link.jpg",
		)

		public = frappe.get_site_path("public", "files", "thumbnail_public.jpg")
		with open(sample, "rb") as src, open(public, "wb") as dst:
			dst.write(src.read())
		self.addCleanup(os.remove, public)
		self.assertTrue(get_image_thumbnail_uri("/files/thumbnail_public.jpg").startswith("data:image/"))

	def test_image_thumbnail_fetch_rechecks_resolved_address(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		frappe.local._print_thumbnail_cache = {}
		url = "https://images.example.com/photo.jpg"
		addresses = iter(("93.184.216.34", "127.0.0.1"))

		def getaddrinfo(host, *args, **kwargs):
			return [(2, 1, 6, "", (next(addresses), 0))]

		with (
			open(frappe.get_app_path("frappe", "tests", "data", "exif_sample_image.jpg"), "rb") as image,
			responses.RequestsMock(assert_all_requests_are_fired=False) as mocked,
			patch("socket.getaddrinfo", side_effect=getaddrinfo),
		):
			mocked.add(responses.GET, url, body=image.read())
			self.assertEqual(get_image_thumbnail_uri(url), url)
			self.assertFalse(mocked.calls)

	def test_optimize_image(self):
		image_file_path = frappe.get_app_path("frappe", "tests", "data", "sample_image_for_optimization.jpg")
		content_type = guess_type(image_file_path)[0]
		original_content = open(image_file_path, mode="rb").read()

		optimized_content = optimize_image(original_content, content_type, max_width=500, max_height=500)
		optimized_image = Image.open(io.BytesIO(optimized_content))
		width, height = optimized_image.size

		self.assertLessEqual(width, 500)
		self.assertLessEqual(height, 500)
		self.assertLess(len(optimized_content), len(original_content))

	def test_optimize_image_fills_transparency_with_white(self):
		image_file_path = frappe.get_app_path("frappe", "tests", "data", "sample_image_for_optimization.jpg")
		image = Image.open(image_file_path).convert("RGBA")
		image.paste((0, 0, 0, 0), (0, 0, image.width // 2, image.height))
		content = io.BytesIO()
		image.save(content, format="PNG")

		with self.set_user("test@example.com"):
			optimized_content = optimize_image(content.getvalue(), "image/jpeg")

		self.assertEqual(Image.open(io.BytesIO(optimized_content)).getpixel((10, 10)), (255, 255, 255))

	def test_optimize_pdf(self):
		from pypdf import PdfReader

		from frappe.utils.pdf import optimize_pdf

		image_file_path = frappe.get_app_path("frappe", "tests", "data", "sample_image_for_optimization.jpg")
		image = Image.open(image_file_path)

		buf = io.BytesIO()
		image.save(buf, format="PDF")
		original_content = buf.getvalue()

		optimized_content = optimize_pdf(original_content)

		self.assertLess(len(optimized_content), len(original_content))
		# still a valid, readable PDF with the image intact
		reader = PdfReader(io.BytesIO(optimized_content))
		images = list(reader.pages[0].images)
		self.assertEqual(len(images), 1)

	@staticmethod
	def _count_image_objects(content: bytes) -> int:
		"""Count distinct indirect objects with /Subtype /Image."""
		from pypdf import PdfReader

		reader = PdfReader(io.BytesIO(content))
		count = 0
		for i in range(1, reader.trailer["/Size"]):
			obj = reader.get_object(i)
			if obj is not None and hasattr(obj, "get") and obj.get("/Subtype") == "/Image":
				count += 1
		return count

	def test_optimize_pdf_deduplicates_repeated_objects(self):
		from pypdf import PdfReader, PdfWriter

		from frappe.utils.pdf import optimize_pdf

		image = Image.new("RGB", (800, 800), (20, 150, 90))
		buf = io.BytesIO()
		image.save(buf, format="PDF")
		single_page_pdf = buf.getvalue()

		writer = PdfWriter()
		for _ in range(4):
			writer.append(PdfReader(io.BytesIO(single_page_pdf)))
		out = io.BytesIO()
		writer.write(out)
		duplicated_content = out.getvalue()

		self.assertEqual(self._count_image_objects(duplicated_content), 4)

		optimized_content = optimize_pdf(duplicated_content)

		# the precise signal that dedup (not just quality recompression) ran:
		# 4 duplicate image objects merged into 1 shared object
		self.assertEqual(self._count_image_objects(optimized_content), 1)
		self.assertLess(len(optimized_content), len(duplicated_content))
		reader = PdfReader(io.BytesIO(optimized_content))
		self.assertEqual(len(reader.pages), 4)
		self.assertEqual(next(iter(reader.pages[0].images)).image.size, (800, 800))

	def test_optimize_pdf_encodes_an_image_shared_by_every_page_once(self):
		from pypdf import PdfReader, PdfWriter
		from pypdf._page import ImageFile

		from frappe.utils.pdf import optimize_pdf

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		buf = io.BytesIO()
		Image.new("RGB", (800, 800), (20, 150, 90)).save(buf, format="PDF")
		page = PdfReader(buf).pages[0]
		writer = PdfWriter()
		for _ in range(4):
			writer.add_page(page)
		out = io.BytesIO()
		writer.write(out)

		with patch.object(ImageFile, "replace", autospec=True, side_effect=ImageFile.replace) as replace:
			optimize_pdf(out.getvalue())

		replace.assert_called_once()

	def test_optimize_pdf_skips_large_content_stream_drawn_on_every_page(self):
		from pypdf import PdfWriter
		from pypdf.generic import ArrayObject, DecodedStreamObject, NameObject

		from frappe.utils.pdf import MAX_REPEATED_CONTENT_BYTES, optimize_pdf

		stream = DecodedStreamObject()
		stream.set_data(b"q Q\n" * (MAX_REPEATED_CONTENT_BYTES // 8))

		for wrap in (
			lambda writer, ref: ref,
			lambda writer, ref: ArrayObject([ref]),
			lambda writer, ref: writer._add_object(ArrayObject([ref])),
		):
			writer = PdfWriter()
			ref = writer._add_object(stream.flate_encode())
			for _ in range(4):
				writer.add_blank_page(100, 100)[NameObject("/Contents")] = wrap(writer, ref)
			out = io.BytesIO()
			writer.write(out)
			content = out.getvalue()

			with patch("pypdf.PdfWriter.compress_identical_objects") as compress_identical:
				self.assertEqual(optimize_pdf(content), content)
			compress_identical.assert_not_called()

	def test_optimize_pdf_skips_unprocessable_image_but_optimizes_rest(self):
		from pypdf import PdfReader, PdfWriter

		from frappe.utils.pdf import optimize_pdf

		# a 1-bit bilevel image (common for pure B&W text scans) is embedded via
		# CCITT/TIFF, not JPEG, and raises ValueError when passed quality/optimize
		# kwargs -- that must not abort optimizing the rest of the document
		large_image = Image.new("RGB", (2200, 1600), (30, 90, 180))
		rgb_buf = io.BytesIO()
		large_image.save(rgb_buf, format="PDF")

		bilevel_buf = io.BytesIO()
		large_image.convert("1").save(bilevel_buf, format="PDF")

		writer = PdfWriter()
		writer.append(PdfReader(io.BytesIO(rgb_buf.getvalue())))
		writer.append(PdfReader(io.BytesIO(bilevel_buf.getvalue())))
		out = io.BytesIO()
		writer.write(out)
		mixed_content = out.getvalue()

		optimized_content = optimize_pdf(mixed_content)

		self.assertLess(len(optimized_content), len(mixed_content))
		reader = PdfReader(io.BytesIO(optimized_content))
		self.assertEqual(len(reader.pages), 2)

		rgb_result = next(iter(reader.pages[0].images)).image
		self.assertLessEqual(max(rgb_result.size), 1600)

		bilevel_result = next(iter(reader.pages[1].images)).image
		self.assertEqual(bilevel_result.size, (2200, 1600))
		self.assertEqual(bilevel_result.mode, "1")

	def test_optimize_pdf_skips_oversized_image(self):
		from pypdf import PdfReader, PdfWriter
		from pypdf.generic import NameObject, NumberObject

		from frappe.utils.pdf import optimize_pdf

		small_image = Image.new("RGB", (10, 10), (10, 90, 200))
		buf = io.BytesIO()
		small_image.save(buf, format="PDF")

		reader = PdfReader(buf)
		writer = PdfWriter(clone_from=reader)
		xobjects = writer.pages[0]["/Resources"]["/XObject"]
		for xobj in xobjects.values():
			xobj = xobj.get_object()
			if xobj.get("/Subtype") == "/Image":
				xobj[NameObject("/Width")] = NumberObject(12000)
				xobj[NameObject("/Height")] = NumberObject(12000)

		out = io.BytesIO()
		writer.write(out)
		oversized_pdf = out.getvalue()

		self.assertEqual(optimize_pdf(oversized_pdf), oversized_pdf)

	def test_optimize_pdf_falls_back_on_failure(self):
		from frappe.utils.pdf import optimize_pdf

		garbage_content = b"not a real pdf"

		with patch("frappe.msgprint") as mock_msgprint:
			result = optimize_pdf(garbage_content)

		self.assertEqual(result, garbage_content)
		mock_msgprint.assert_called_once()
		self.assertIn("Failed to optimize PDF", mock_msgprint.call_args[0][0])

	def test_optimize_pdf_does_not_log_expected_failures(self):
		from frappe.utils.pdf import optimize_pdf

		# malformed/untrusted PDF content is a routine failure mode, not a bug --
		# must not spam Error Log for every bad upload
		with patch("frappe.log_error") as mock_log_error:
			result = optimize_pdf(b"not a real pdf")

		self.assertEqual(result, b"not a real pdf")
		mock_log_error.assert_not_called()

	def test_optimize_pdf_logs_unexpected_errors(self):
		from frappe.utils.pdf import optimize_pdf

		image_file_path = frappe.get_app_path("frappe", "tests", "data", "sample_image_for_optimization.jpg")
		buf = io.BytesIO()
		Image.open(image_file_path).save(buf, format="PDF")
		original_content = buf.getvalue()

		with patch("pypdf.PdfWriter.compress_identical_objects", side_effect=TypeError("simulated bug")):
			with patch("frappe.log_error") as mock_log_error:
				result = optimize_pdf(original_content)

		self.assertEqual(result, original_content)
		mock_log_error.assert_called_once()

	@staticmethod
	def _build_signed_pdf() -> bytes:
		"""Build a PDF with a structurally valid (cryptographically fake) signature field."""
		from pypdf import PdfReader, PdfWriter
		from pypdf.generic import ArrayObject, DictionaryObject, NameObject, NumberObject, TextStringObject

		buf = io.BytesIO()
		Image.new("RGB", (300, 300), (0, 120, 255)).save(buf, format="PDF")
		reader = PdfReader(io.BytesIO(buf.getvalue()))
		writer = PdfWriter(clone_from=reader)
		page = writer.pages[0]

		sig_dict = DictionaryObject()
		sig_dict.update(
			{
				NameObject("/Type"): NameObject("/Sig"),
				NameObject("/ByteRange"): ArrayObject(
					[NumberObject(0), NumberObject(10), NumberObject(20), NumberObject(30)]
				),
				NameObject("/Contents"): TextStringObject("fakebytes"),
			}
		)
		sig_ref = writer._add_object(sig_dict)

		field = DictionaryObject()
		field.update(
			{
				NameObject("/FT"): NameObject("/Sig"),
				NameObject("/T"): TextStringObject("Signature1"),
				NameObject("/V"): sig_ref,
				NameObject("/Rect"): ArrayObject(
					[NumberObject(0), NumberObject(0), NumberObject(100), NumberObject(20)]
				),
				NameObject("/Subtype"): NameObject("/Widget"),
				NameObject("/Type"): NameObject("/Annot"),
				NameObject("/P"): page.indirect_reference,
			}
		)
		field_ref = writer._add_object(field)
		page[NameObject("/Annots")] = ArrayObject([field_ref])

		acroform = DictionaryObject()
		acroform.update(
			{NameObject("/Fields"): ArrayObject([field_ref]), NameObject("/SigFlags"): NumberObject(3)}
		)
		acroform_ref = writer._add_object(acroform)
		writer._root_object[NameObject("/AcroForm")] = acroform_ref

		out = io.BytesIO()
		writer.write(out)
		return out.getvalue()

	def test_reader_has_signature(self):
		from pypdf import PdfReader

		from frappe.utils.pdf import _reader_has_signature

		signed_pdf = self._build_signed_pdf()
		self.assertTrue(_reader_has_signature(PdfReader(io.BytesIO(signed_pdf))))

		image_file_path = frappe.get_app_path("frappe", "tests", "data", "sample_image_for_optimization.jpg")
		unsigned_buf = io.BytesIO()
		Image.open(image_file_path).save(unsigned_buf, format="PDF")
		self.assertFalse(_reader_has_signature(PdfReader(io.BytesIO(unsigned_buf.getvalue()))))

	def test_reader_has_signature_fails_safe_for_encrypted_pdf(self):
		from pypdf import PdfReader, PdfWriter

		from frappe.utils.pdf import _reader_has_signature

		image_file_path = frappe.get_app_path("frappe", "tests", "data", "sample_image_for_optimization.jpg")
		buf = io.BytesIO()
		Image.open(image_file_path).save(buf, format="PDF")

		reader = PdfReader(io.BytesIO(buf.getvalue()))
		writer = PdfWriter(clone_from=reader)
		writer.encrypt("secret123")
		out = io.BytesIO()
		writer.write(out)
		encrypted_content = out.getvalue()
		encrypted_reader = PdfReader(io.BytesIO(encrypted_content))
		self.assertTrue(_reader_has_signature(encrypted_reader))

	def test_optimize_pdf_skips_signed_pdf(self):
		from frappe.utils.pdf import optimize_pdf

		signed_pdf = self._build_signed_pdf()
		self.assertEqual(optimize_pdf(signed_pdf), signed_pdf)


class TestPythonExpressions(IntegrationTestCase):
	def test_validation_for_good_python_expression(self):
		valid_expressions = [
			"foo == bar",
			"foo == 42",
			"password != 'hunter2'",
			"complex != comparison and more_complex == condition",
			"escaped_values == 'str with newline\\n'",
			"check_box_field",
		]
		for expr in valid_expressions:
			try:
				validate_python_code(expr)
			except Exception as e:
				self.fail(f"Invalid error thrown for valid expression: {expr}: {e!s}")

	def test_validation_for_bad_python_expression(self):
		invalid_expressions = [
			"these_are && js_conditions",
			"more || js_conditions",
			"curly_quotes_bad == “const”",
			"oops = forgot_equals",
		]
		for expr in invalid_expressions:
			self.assertRaises(frappe.ValidationError, validate_python_code, expr)


class TestDiffUtils(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.doc = frappe.get_doc(doctype="Client Script", dt="Client Script", name="test_client_script")
		cls.doc.insert()
		cls.doc.script = "2;"
		cls.doc.save(ignore_version=False)
		cls.doc.script = "42;"
		cls.doc.save(ignore_version=False)

		cls.versions = version_query(
			doctype="Version",
			txt="",
			searchfield="name",
			start=0,
			page_len=20,
			filters={"ref_doctype": cls.doc.doctype, "docname": cls.doc.name},
		)

	@classmethod
	def tearDownClass(cls):
		cls.doc.delete()

	def test_version_query(self):
		self.assertGreaterEqual(len(self.versions), 2)

	def test_get_field_value_from_version(self):
		latest_version = self.versions[0][0]
		self.assertEqual("42;", _get_value_from_version(latest_version, fieldname="script")[0])
		old_version = self.versions[1][0]
		self.assertEqual("2;", _get_value_from_version(old_version, fieldname="script")[0])

	def test_get_version_diff(self):
		old_version = self.versions[1][0]
		latest_version = self.versions[0][0]

		diff = get_version_diff(old_version, latest_version)
		self.assertIn("-2;", diff)
		self.assertIn("+42;", diff)


class TestDateUtils(IntegrationTestCase):
	def test_first_day_of_week(self):
		# Monday as start of the week
		with patch.object(frappe.utils.data, "get_first_day_of_the_week", return_value="Monday"):
			self.assertEqual(
				frappe.utils.get_first_day_of_week("2020-12-25"),
				frappe.utils.getdate("2020-12-21"),
			)
			self.assertEqual(
				frappe.utils.get_first_day_of_week("2020-12-20"),
				frappe.utils.getdate("2020-12-14"),
			)

		# Sunday as start of the week
		self.assertEqual(
			frappe.utils.get_first_day_of_week("2020-12-25"),
			frappe.utils.getdate("2020-12-20"),
		)
		self.assertEqual(
			frappe.utils.get_first_day_of_week("2020-12-21"),
			frappe.utils.getdate("2020-12-20"),
		)

	def test_last_day_of_week(self):
		self.assertEqual(
			frappe.utils.get_last_day_of_week("2020-12-24"),
			frappe.utils.getdate("2020-12-26"),
		)
		self.assertEqual(
			frappe.utils.get_last_day_of_week("2020-12-28"),
			frappe.utils.getdate("2021-01-02"),
		)

	def test_is_last_day_of_the_month(self):
		self.assertEqual(frappe.utils.is_last_day_of_the_month("2020-12-24"), False)
		self.assertEqual(frappe.utils.is_last_day_of_the_month("2020-12-31"), True)

	def test_get_timezone_utc_offset(self):
		self.assertEqual(frappe.utils.data.get_timezone_utc_offset("UTC"), "+00:00")
		self.assertEqual(frappe.utils.data.get_timezone_utc_offset("Asia/Kolkata"), "+05:30")
		self.assertEqual(frappe.utils.data.get_timezone_utc_offset("Pacific/Marquesas"), "-09:30")

	def test_get_time(self):
		datetime_input = now_datetime()
		timedelta_input = get_timedelta()
		time_input = nowtime()

		self.assertIsInstance(get_time(datetime_input), time)
		self.assertIsInstance(get_time(timedelta_input), time)
		self.assertIsInstance(get_time(time_input), time)
		self.assertIsInstance(get_time("100:2:12"), time)
		self.assertIsInstance(get_time(str(datetime_input)), time)
		self.assertIsInstance(get_time(str(timedelta_input)), time)
		self.assertIsInstance(get_time(str(time_input)), time)

	def test_get_timedelta(self):
		datetime_input = now_datetime()
		timedelta_input = get_timedelta()
		time_input = nowtime()

		self.assertIsInstance(get_timedelta(), timedelta)
		self.assertIsInstance(get_timedelta("100:2:12"), timedelta)
		self.assertIsInstance(get_timedelta("17:21:00"), timedelta)
		self.assertIsInstance(get_timedelta("2012-01-19 17:21:00"), timedelta)
		self.assertIsInstance(get_timedelta(str(datetime_input)), timedelta)
		self.assertIsInstance(get_timedelta(str(timedelta_input)), timedelta)
		self.assertIsInstance(get_timedelta(str(time_input)), timedelta)
		self.assertIsInstance(get_timedelta(get_timedelta("100:2:12")), timedelta)

	def test_to_timedelta(self):
		self.assertEqual(to_timedelta("00:00:01"), timedelta(seconds=1))
		self.assertEqual(to_timedelta("10:00:01"), timedelta(seconds=1, hours=10))
		self.assertEqual(to_timedelta(time(hour=2)), timedelta(hours=2))

	def test_add_date_utils(self):
		self.assertEqual(add_years(datetime(2020, 1, 1), 1), datetime(2021, 1, 1))

	def test_duration_to_sec(self):
		self.assertEqual(duration_to_seconds("3h 34m 45s"), 12885)
		self.assertEqual(duration_to_seconds("1h"), 3600)
		self.assertEqual(duration_to_seconds("110m"), 110 * 60)
		self.assertEqual(duration_to_seconds("110m"), 110 * 60)

	def test_format_duration(self):
		# Basic positive durations
		self.assertEqual(format_duration(0), "")
		self.assertEqual(format_duration(45.7), "45s")
		self.assertEqual(format_duration(90.9), "1m 30s")
		self.assertEqual(format_duration(3600), "1h")
		self.assertEqual(format_duration("12885"), "3h 34m 45s")
		self.assertEqual(format_duration(86400), "1d")
		self.assertEqual(format_duration(86401), "1d 1s")

		# Negative durations
		self.assertEqual(format_duration(-45.3), "-45s")
		self.assertEqual(format_duration(-12885), "-3h 34m 45s")

		# hide_days parameter
		self.assertEqual(format_duration(86400, hide_days=True), "24h")
		self.assertEqual(format_duration(90061, hide_days=True), "25h 1m 1s")

	def test_get_timespan_date_range(self):
		supported_timespans = [
			"last week",
			"last month",
			"last quarter",
			"last 6 months",
			"last year",
			"yesterday",
			"today",
			"tomorrow",
			"this week",
			"this month",
			"this quarter",
			"this year",
			"next week",
			"next month",
			"next quarter",
			"next 6 months",
			"next year",
		]

		for ts in supported_timespans:
			res = get_timespan_date_range(ts)
			self.assertEqual(len(res), 2)

			# Manual type checking eh?
			self.assertIsInstance(res[0], date)
			self.assertIsInstance(res[1], date)

	def test_timesmap_utils(self):
		self.assertEqual(get_year_ending(date(2021, 1, 1)), date(2021, 12, 31))
		self.assertEqual(get_year_ending(date(2021, 1, 31)), date(2021, 12, 31))

	@given(st.datetimes())
	def test_get_datetime(self, original):
		if is_invalid_date_string(str(original)):
			return
		parsed = get_datetime(str(original))
		self.assertEqual(parsed, original)

	@given(st.datetimes(timezones=st.timezones()))
	def test_get_datetime_tz_aware(self, original):
		if is_invalid_date_string(str(original)):
			return
		parsed = get_datetime(str(original))
		self.assertEqual(parsed.replace(tzinfo=None), original.replace(tzinfo=None))
		self.assertEqual(parsed.utcoffset(), original.utcoffset())

	def test_pretty_date(self):
		from frappe import _

		now = get_datetime()

		test_cases = {
			now: _("1 second ago"),
			add_to_date(now, minutes=-1): _("1 minute ago"),
			add_to_date(now, minutes=-3): _("3 minutes ago"),
			add_to_date(now, hours=-1): _("1 hour ago"),
			add_to_date(now, hours=-2): _("2 hours ago"),
			add_to_date(now, days=-1): _("1 day ago"),
			add_to_date(now, days=-5): _("5 days ago"),
			add_to_date(now, days=-8): _("1 week ago"),
			add_to_date(now, days=-14): _("2 weeks ago"),
			add_to_date(now, days=-32): _("1 month ago"),
			add_to_date(now, days=-32 * 2): _("2 months ago"),
			add_to_date(now, years=-1, days=-5): _("1 year ago"),
			add_to_date(now, years=-2, days=-10): _("2 years ago"),
		}

		for dt, exp_message in test_cases.items():
			self.assertEqual(pretty_date(dt), exp_message)

		self.assertEqual(pretty_date(add_to_date(now, days=-5), mini=True), "5d")

	def test_date_from_timegrain(self):
		start_date = getdate("2021-01-01")

		daily = get_dates_from_timegrain(start_date, add_to_date(start_date, days=6), "Daily")
		self.assertEqual(len(daily), 7)
		for idx, d in enumerate(daily):
			self.assertEqual(d, add_to_date(start_date, days=idx))

		start = get_first_day_of_week(start_date)
		end = add_to_date(add_to_date(start, weeks=52), days=-1)
		weekly = get_dates_from_timegrain(start, end, "Weekly")
		self.assertEqual(len(weekly), 52)
		for idx, d in enumerate(weekly, start=1):
			self.assertEqual(d, add_to_date(start, days=7 * idx - 1))

		quarterly = get_dates_from_timegrain(start_date, add_to_date(start_date, months=5), "Quarterly")
		self.assertEqual(len(quarterly), 2)
		for idx, d in enumerate(quarterly, start=1):
			self.assertEqual(d, add_to_date(start_date, months=idx * 3, days=-1))

		yearly = get_dates_from_timegrain(start_date, add_to_date(start_date, years=2), "Yearly")
		self.assertEqual(len(yearly), 3)
		for idx, d in enumerate(yearly, start=1):
			self.assertEqual(d, add_to_date(start_date, years=idx, days=-1))


class TestResponse(IntegrationTestCase):
	def test_json_handler(self):
		class TEST(Enum):
			ABC = "!@)@)!"
			BCE = "ENJD"

		GOOD_OBJECT = {
			"time_types": [
				date(year=2020, month=12, day=2),
				datetime(
					year=2020,
					month=12,
					day=2,
					hour=23,
					minute=23,
					second=23,
					microsecond=23,
					tzinfo=UTC,
				),
				time(hour=23, minute=23, second=23, microsecond=23, tzinfo=UTC),
				timedelta(days=10, hours=12, minutes=120, seconds=10),
			],
			"float": [
				Decimal("29.21"),
			],
			"doc": [
				frappe.get_doc("System Settings"),
			],
			"iter": [
				{1, 2, 3},
				(1, 2, 3),
				"abcdef",
			],
			"string": "abcdef",
		}

		BAD_OBJECT = {"Enum": TEST}

		processed_object = json.loads(json.dumps(GOOD_OBJECT, default=json_handler))

		self.assertTrue(all([isinstance(x, str) for x in processed_object["time_types"]]))
		self.assertTrue(all([isinstance(x, float) for x in processed_object["float"]]))
		self.assertTrue(all([isinstance(x, list | str) for x in processed_object["iter"]]))
		self.assertIsInstance(processed_object["string"], str)
		with self.assertRaises(TypeError):
			json.dumps(BAD_OBJECT, default=json_handler)


class TestTimeDeltaUtils(IntegrationTestCase):
	def test_format_timedelta(self):
		self.assertEqual(format_timedelta(timedelta(seconds=0)), "0:00:00")
		self.assertEqual(format_timedelta(timedelta(hours=10)), "10:00:00")
		self.assertEqual(format_timedelta(timedelta(hours=100)), "100:00:00")
		self.assertEqual(format_timedelta(timedelta(seconds=100, microseconds=129)), "0:01:40.000129")
		self.assertEqual(
			format_timedelta(timedelta(seconds=100, microseconds=12212199129)),
			"3:25:12.199129",
		)

	def test_parse_timedelta(self):
		self.assertEqual(parse_timedelta("0:0:0"), timedelta(seconds=0))
		self.assertEqual(parse_timedelta("10:0:0"), timedelta(hours=10))
		self.assertEqual(
			parse_timedelta("7 days, 0:32:18.192221"),
			timedelta(days=7, seconds=1938, microseconds=192221),
		)
		self.assertEqual(parse_timedelta("7 days, 0:32:18"), timedelta(days=7, seconds=1938))


class TestXlsxUtils(IntegrationTestCase):
	def test_unescape(self):
		from frappe.utils.xlsxutils import handle_html

		val = handle_html("<p>html data &gt;</p>")
		self.assertIn("html data >", val)
		self.assertEqual("abc", handle_html("abc"))

	def test_formula_like_strings_are_not_written_as_formulas(self):
		"""A leading =, +, -, @ etc must not cause the cell to be written as a real formula."""
		from openpyxl import load_workbook

		from frappe.utils.xlsxutils import make_xlsx

		data = [
			["notes", "amount", "phone"],
			["=1+1", 1500.5, "+1-555-0100"],
			["+91-1234567890", -5, "555-1234"],
			["normal text", 10, "@handle-as-text"],
		]
		xlsx_file = make_xlsx(data, "Test Sheet")
		wb = load_workbook(xlsx_file, data_only=False)
		ws = wb.active

		rows = list(ws.iter_rows(values_only=False))

		# formula-trigger strings must be forced to string type, value unchanged
		for coord, expected_value in (
			((1, 0), "=1+1"),
			((1, 2), "+1-555-0100"),
			((2, 0), "+91-1234567890"),
			((2, 2), "555-1234"),
			((3, 2), "@handle-as-text"),
		):
			row_idx, col_idx = coord
			cell = rows[row_idx][col_idx]
			self.assertEqual(cell.data_type, "s")
			self.assertEqual(cell.value, expected_value)

		# real numeric values must keep their native type, not get stringified
		self.assertEqual(rows[1][1].data_type, "n")
		self.assertEqual(rows[1][1].value, 1500.5)
		self.assertEqual(rows[2][1].data_type, "n")
		self.assertEqual(rows[2][1].value, -5)

	def test_time_values_get_number_format(self):
		"""time / timedelta values must not be written as raw day fractions."""
		from openpyxl import load_workbook

		from frappe.utils.xlsxutils import XLSXStyleBuilder, make_xlsx

		data = [
			["in_time", "duration"],
			[time(8, 0), timedelta(hours=9, minutes=30)],
		]
		wb = load_workbook(make_xlsx(data, "Test Sheet"))
		ws = wb.active

		self.assertEqual(ws["A2"].number_format, XLSXStyleBuilder.get_time_format())
		self.assertEqual(ws["B2"].number_format, "[h]:mm:ss")


class TestCsvUtils(IntegrationTestCase):
	def test_escape_formula_injection_prefixes_trigger_chars(self):
		from frappe.utils.csvutils import FORMULA_TRIGGER_CHARS, escape_formula_injection

		for char in FORMULA_TRIGGER_CHARS:
			value = f"{char}1+1"
			self.assertEqual(escape_formula_injection(value), "'" + value)

	def test_escape_formula_injection_leaves_normal_values_untouched(self):
		from frappe.utils.csvutils import escape_formula_injection

		self.assertEqual(escape_formula_injection("normal text"), "normal text")
		self.assertEqual(escape_formula_injection("555-1234"), "555-1234")
		self.assertEqual(escape_formula_injection(100), 100)
		self.assertEqual(escape_formula_injection(None), None)

	def test_unescape_reverses_escape(self):
		from frappe.utils.csvutils import (
			FORMULA_TRIGGER_CHARS,
			escape_formula_injection,
			unescape_formula_injection,
		)

		for char in FORMULA_TRIGGER_CHARS:
			original = f"{char}1+1"
			self.assertEqual(unescape_formula_injection(escape_formula_injection(original)), original)

	def test_unescape_does_not_strip_literal_leading_quote(self):
		"""A user-typed apostrophe not followed by a trigger char must survive untouched."""
		from frappe.utils.csvutils import unescape_formula_injection

		self.assertEqual(unescape_formula_injection("'hello"), "'hello")
		self.assertEqual(unescape_formula_injection("'"), "'")

	def test_to_csv_escapes_formula_like_values(self):
		from frappe.utils.csvutils import to_csv

		out = to_csv([["notes", "amount"], ["=1+1", "10"]])
		self.assertIn("'=1+1", out)
		self.assertNotIn('"=1+1"', out)

	def test_export_reimport_round_trip_preserves_legit_data(self):
		"""Export followed by reimport must not corrupt values that start with trigger chars."""
		from frappe.utils.csvutils import read_csv_content, to_csv

		rows = [
			["name", "notes", "phone", "qty_text"],
			["REC-001", "=1+1", "+1-555-0100", "-5"],
			["REC-002", "normal text", "555-1234", "10"],
		]

		exported = to_csv(rows)
		# a formula-like value must round-trip through escape_formula_injection
		self.assertIn("'=1+1", exported)

		reimported = read_csv_content(exported)
		self.assertEqual(reimported, rows)

		# a second export/import cycle must not accumulate extra quote markers
		reexported = to_csv(reimported)
		self.assertEqual(reexported, exported)
		self.assertEqual(read_csv_content(reexported), rows)


class TestLinkTitle(IntegrationTestCase):
	def test_link_title_doctypes_in_boot_info(self):
		"""
		Test that doctypes are added to link_title_map in boot_info
		"""
		custom_doctype = frappe.get_doc(
			{
				"doctype": "DocType",
				"module": "Core",
				"custom": 1,
				"fields": [
					{
						"label": "Test Field",
						"fieldname": "test_title_field",
						"fieldtype": "Data",
					}
				],
				"show_title_field_in_link": 1,
				"title_field": "test_title_field",
				"permissions": [{"role": "System Manager", "read": 1}],
				"name": "Test Custom Doctype for Link Title",
			}
		)
		custom_doctype.insert()

		prop_setter = frappe.get_doc(
			{
				"doctype": "Property Setter",
				"doc_type": "User",
				"property": "show_title_field_in_link",
				"property_type": "Check",
				"doctype_or_field": "DocType",
				"value": "1",
			}
		).insert()

		from frappe.boot import get_link_title_doctypes

		link_title_doctypes = get_link_title_doctypes()
		self.assertTrue("User" in link_title_doctypes)
		self.assertTrue("Test Custom Doctype for Link Title" in link_title_doctypes)

		prop_setter.delete()
		custom_doctype.delete()

	def test_link_titles_on_getdoc(self):
		"""
		Test that link titles are added to the doctype on getdoc
		"""
		prop_setter = frappe.get_doc(
			{
				"doctype": "Property Setter",
				"doc_type": "User",
				"property": "show_title_field_in_link",
				"property_type": "Check",
				"doctype_or_field": "DocType",
				"value": "1",
			}
		).insert()

		user = frappe.get_doc(
			{
				"doctype": "User",
				"user_type": "Website User",
				"email": "test_user_for_link_title@example.com",
				"send_welcome_email": 0,
				"first_name": "Test User for Link Title",
			}
		).insert(ignore_permissions=True)

		todo = frappe.get_doc(
			{
				"doctype": "ToDo",
				"description": "test-link-title-on-getdoc",
				"allocated_to": user.name,
			}
		).insert()

		from frappe.desk.form.load import getdoc

		getdoc("ToDo", todo.name)
		link_titles = frappe.local.response["_link_titles"]

		self.assertTrue(f"{user.doctype}::{user.name}" in link_titles)
		self.assertEqual(link_titles[f"{user.doctype}::{user.name}"], user.full_name)

		todo.delete()
		user.delete()
		prop_setter.delete()

	def test_link_title_of_missing_document(self):
		"""
		Test that a link value with no target returns the docname without raising
		"""
		prop_setter = frappe.get_doc(
			{
				"doctype": "Property Setter",
				"doc_type": "User",
				"property": "show_title_field_in_link",
				"property_type": "Check",
				"doctype_or_field": "DocType",
				"value": "1",
			}
		).insert()

		from frappe.desk.search import get_link_title

		frappe.clear_messages()
		self.assertEqual(get_link_title("User", "meera.iyer@example.com"), "meera.iyer@example.com")
		self.assertEqual(frappe.get_message_log(), [])

		prop_setter.delete()

	def test_link_title_without_read_permission(self):
		"""
		Test that a link to a document the user cannot read returns the docname without raising
		"""
		prop_setter = frappe.get_doc(
			{
				"doctype": "Property Setter",
				"doc_type": "ToDo",
				"property": "show_title_field_in_link",
				"property_type": "Check",
				"doctype_or_field": "DocType",
				"value": "1",
			}
		).insert()

		user = frappe.get_doc(
			{
				"doctype": "User",
				"user_type": "Website User",
				"email": "arjun.nair@example.com",
				"send_welcome_email": 0,
				"first_name": "Arjun",
			}
		).insert(ignore_permissions=True)

		todo = frappe.get_doc(
			{"doctype": "ToDo", "description": "Renew the Contoso support contract"}
		).insert()

		from frappe.desk.search import get_link_title

		self.assertEqual(get_link_title("ToDo", todo.name), todo.description)

		frappe.clear_messages()
		with self.set_user(user.name):
			self.assertEqual(get_link_title("ToDo", todo.name), todo.name)
		self.assertEqual(frappe.get_message_log(), [])

		todo.delete()
		user.delete()
		prop_setter.delete()


class TestAppParser(MockedRequestTestCase):
	def test_app_name_parser(self):
		self.responses.add(
			"HEAD",
			"https://api.github.com/repos/frappe/healthcare",
			status=200,
			json={},
		)
		bench_path = get_bench_path()
		frappe_app = os.path.join(bench_path, "apps", "frappe")
		self.assertEqual("frappe", parse_app_name(frappe_app))
		self.assertEqual("healthcare", parse_app_name("healthcare"))
		self.assertEqual("healthcare", parse_app_name("https://github.com/frappe/healthcare.git"))
		self.assertEqual("healthcare", parse_app_name("git@github.com:frappe/healthcare.git"))
		self.assertEqual("healthcare", parse_app_name("frappe/healthcare@develop"))


class TestIntrospectionMagic(IntegrationTestCase):
	"""Test utils that inspect live objects"""

	def test_get_newargs(self):
		# `kwargs` is just convention any **varname should work.
		def f(a, b=2, **args):
			pass

		safe_kwargs = {"company": "Wind Power", "b": 1}
		self.assertEqual(frappe.get_newargs(f, safe_kwargs), safe_kwargs)

		unsafe_args = dict(safe_kwargs)
		unsafe_args.update({"ignore_permissions": True, "flags": {"ignore_mandatory": True}})
		self.assertEqual(frappe.get_newargs(f, unsafe_args), safe_kwargs)

	def test_strip_off_kwargs_when_not_supported(self):
		def f(a, b=2):
			pass

		args = {"company": "Wind Power", "b": 1}
		self.assertEqual(frappe.get_newargs(f, args), {"b": 1})

		# No args
		self.assertEqual(frappe.get_newargs(lambda: None, args), {})


class TestMakeRandom(IntegrationTestCase):
	def test_get_random(self):
		self.assertIsInstance(get_random("DocType", doc=True), Document)
		self.assertIsInstance(get_random("DocType"), str)

	def test_can_make(self):
		self.assertIsInstance(can_make("User"), bool)

	def test_how_many(self):
		self.assertIsInstance(how_many("User"), int)


class TestLazyLoader(IntegrationTestCase):
	def test_lazy_import_module(self):
		from frappe.utils.lazy_loader import lazy_import

		with Capturing() as output:
			ls = lazy_import("frappe.tests.data.load_sleep")
		self.assertEqual(output, [])

		with Capturing() as output:
			ls.time
		self.assertEqual(["Module `frappe.tests.data.load_sleep` loaded"], output)


class TestIdenticon(IntegrationTestCase):
	def test_get_identicon(self):
		identicon_url = get_identicon("developers@frappe.io")
		self.assertIsInstance(identicon_url, str)
		self.assertTrue(identicon_url.startswith("data:image/png;base64,"))

		identicon_url = get_identicon(f"developers{random_string(6)}@frappe.io")
		self.assertIsInstance(identicon_url, str)
		self.assertTrue(identicon_url.startswith("data:image/png;base64,"))

	def test_generate_identicon(self):
		identicon = Identicon(random_string(6))
		with patch.object(identicon.image, "show") as show:
			identicon.generate()
			show.assert_called_once()

		identicon_bs64 = identicon.base64()
		self.assertIsInstance(identicon_bs64, str)
		self.assertTrue(identicon_bs64.startswith("data:image/png;base64,"))


class TestContainerUtils(IntegrationTestCase):
	def test_dict_to_str(self):
		self.assertEqual(dict_to_str({"a": "b"}), "a=b")

	def test_remove_blanks(self):
		a = {"asd": "", "b": None, "c": "d"}
		remove_blanks(a)
		self.assertEqual(len(a), 1)
		self.assertEqual(a["c"], "d")


class TestLocks(IntegrationTestCase):
	def test_locktimeout(self):
		lock_name = "test_lock"
		with filelock(lock_name):
			with self.assertRaises(LockTimeoutError):
				with filelock(lock_name, timeout=1):
					self.fail("Locks not working")

	def test_global_lock(self):
		lock_name = "test_global"
		with filelock(lock_name, is_global=True):
			with self.assertRaises(LockTimeoutError):
				with filelock(lock_name, timeout=1, is_global=True):
					self.fail("Global locks not working")


class TestMiscUtils(IntegrationTestCase):
	def test_get_file_timestamp(self):
		self.assertIsInstance(get_file_timestamp(__file__), str)

	def test_execute_in_shell(self):
		_err, out = execute_in_shell("ls")
		self.assertIn("apps", cstr(out))

	def test_get_all_sites(self):
		self.assertIn(frappe.local.site, get_sites())

	def test_get_site_info(self):
		from frappe.core.doctype.user.test_user import test_user

		with test_user(roles=["System Manager"], generated_id=True) as user:
			info = get_site_info()

		installed_apps = [app["app_name"] for app in info["installed_apps"]]
		self.assertIn("frappe", installed_apps)
		self.assertIn(user.email, [u["email"] for u in info["users"]])

	def test_get_url_to_form(self):
		self.assertTrue(get_url_to_form("System Settings").endswith("/desk/system-settings"))
		self.assertTrue(get_url_to_form("User", "Test User").endswith("/desk/user/Test%20User"))

	@patch.dict(
		frappe.conf,
		{
			"host_name": None,
			"hostname": None,
			"http_port": None,
			"webserver_port": 8000,
			"developer_mode": 0,
			"restart_supervisor_on_update": 1,
		},
	)
	def test_get_url_dev(self):
		self.assertNotIn(":8000", get_url("/desk", allow_header_override=False))
		self.assertEqual(
			get_url("/desk", allow_header_override=False, for_dev_server=True),
			f"http://{frappe.local.site}:8000/desk",
		)

	def test_safe_json_load(self):
		self.assertEqual(safe_json_loads("{}"), {})
		self.assertEqual(safe_json_loads("{ /}"), "{ /}")
		self.assertEqual(safe_json_loads("12"), 12)  # this is a quirk

	def test_url_expansion(self):
		unchanged_links = [
			"<a href='tel:12345432'>My Phone</a>)",
			"<a href='mailto:hello@example.com'>My Email</a>)",
			"<a href='data:hello@example.com'>Data</a>)",
		]
		for link in unchanged_links:
			self.assertEqual(link, expand_relative_urls(link))

		site = get_url()

		transforms = [("<a href='/about'>About</a>)", f"<a href='{site}/about'>About</a>)")]
		for input, output in transforms:
			self.assertEqual(output, expand_relative_urls(input))


class TestTypingValidations(IntegrationTestCase):
	ERR_REGEX = "^Argument '.*' should be of type '.*' but got '.*' instead.$"

	def test_validate_whitelisted_api(self):
		@validate_argument_types
		def simple(string: str, number: int):
			return

		@validate_argument_types
		def varkw(string: str, **kwargs):
			return

		test_cases = [
			(simple, (object(), object()), {}),
			(varkw, (object(),), {"xyz": object()}),
		]

		for fn, args, kwargs in test_cases:
			with self.assertRaisesRegex(frappe.FrappeTypeError, self.ERR_REGEX):
				fn(*args, **kwargs)

	def test_validate_whitelisted_doc_method(self):
		report = frappe.get_last_doc("Report")

		with self.assertRaisesRegex(frappe.FrappeTypeError, self.ERR_REGEX):
			report.toggle_disable(["disable"])

		current_value = report.disabled
		changed_value = not current_value

		report.toggle_disable(changed_value)
		report.toggle_disable(current_value)

	def test_forced_types(self):
		def func(a, b=None, **kwargs):
			pass

		lax_types = frappe.whitelist(force_types=False)(func)
		lax_types(1)  # should run without error

		forced_types = frappe.whitelist(force_types=True)(func)
		with self.assertRaises(frappe.FrappeTypeError):
			forced_types(1)

		@frappe.whitelist(force_types=True)
		def func(a: int, b=None, **kwargs):
			pass

		with self.assertRaises(frappe.FrappeTypeError):
			func(1)

		@frappe.whitelist(force_types=True)
		def func(a: int, b: int | None = None, **kwargs):
			pass

		func(1)  # should run without error

	def test_whitelisted_http_methods_are_stored_as_tuple(self):
		def default_methods():
			pass

		def list_methods():
			pass

		def tuple_methods():
			pass

		def string_method():
			pass

		default_methods = frappe.whitelist()(default_methods)
		list_methods = frappe.whitelist(methods=["GET", "POST"])(list_methods)
		tuple_methods = frappe.whitelist(methods=("PUT", "DELETE"))(tuple_methods)
		string_method = frappe.whitelist(methods="GET")(string_method)

		self.assertEqual(
			frappe.allowed_http_methods_for_whitelisted_func[default_methods],
			("GET", "POST", "PUT", "DELETE", "QUERY"),
		)
		self.assertEqual(
			frappe.allowed_http_methods_for_whitelisted_func[list_methods], ("GET", "POST", "QUERY")
		)
		self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func[tuple_methods], ("PUT", "DELETE"))
		self.assertEqual(frappe.allowed_http_methods_for_whitelisted_func[string_method], ("GET", "QUERY"))


class TestTBSanitization(IntegrationTestCase):
	def test_traceback_sanitization(self):
		handle = io.BufferedWriter(io.BytesIO())
		try:
			password = "424242"  # noqa: F841
			values = {"password": "424242", "pwd": "424242", "safe": "safe_value", "handle": handle}
			args = frappe._dict(values)  # noqa: F841
			raise Exception
		except Exception:
			with patch.dict(frappe.conf, {"developer_mode": 1}):
				traceback = frappe.get_traceback(with_context=True)
		finally:
			handle.close()

		self.assertNotIn("424242", traceback)
		self.assertNotIn("cannot pickle", traceback)
		self.assertIn("********", traceback)
		self.assertIn("password =", traceback)
		self.assertIn("safe_value", traceback)

	def test_sanitization_catches_keys_not_matching_blocklist_exactly(self):
		try:
			headers = {"Authorization": "Token super-secret-value"}  # noqa: F841
			config = frappe._dict({"stripe_secret_key": "sk_live_should_not_leak", "other": "val"})  # noqa: F841
			raise Exception
		except Exception:
			with patch.dict(frappe.conf, {"developer_mode": 1}):
				traceback = frappe.get_traceback(with_context=True)

		self.assertNotIn("super-secret-value", traceback)
		self.assertNotIn("sk_live_should_not_leak", traceback)
		self.assertIn("val", traceback)  # the unrelated "other" key must survive

	def test_sanitization_masks_keys_of_nested_dicts(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		try:
			kwargs = {"headers": {"Authorization": "Token super-secret-value"}}  # noqa: F841
			raise Exception
		except Exception:
			with patch.dict(frappe.conf, {"developer_mode": 1}):
				traceback = frappe.get_traceback(with_context=True)

		self.assertIn("kwargs =", traceback)
		self.assertNotIn("super-secret-value", traceback)

	def test_sanitization_masks_urlencoded_string_secrets(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		try:
			body = (  # noqa: F841
				"redirect_uri=https://example.com/cb?token=nested-secret"
				"&grant_type=refresh_token&client_id=public-client"
				"&client_secret=super-secret-client&refresh_token=super-secret-refresh"
			)
			url = (  # noqa: F841
				"https://example.com/cb?access_token=super-secret-access"
				"&%74oken=encoded-secret&password=part-one?part-two&state=ok#id_token=super-secret-fragment"
			)
			raise Exception
		except Exception:
			with patch.dict(frappe.conf, {"developer_mode": 1}):
				traceback = frappe.get_traceback(with_context=True)

		self.assertNotIn("nested-secret", traceback)
		self.assertNotIn("super-secret-client", traceback)
		self.assertNotIn("super-secret-refresh", traceback)
		self.assertNotIn("super-secret-access", traceback)
		self.assertNotIn("encoded-secret", traceback)
		self.assertNotIn("part-one", traceback)
		self.assertNotIn("part-two", traceback)
		self.assertNotIn("super-secret-fragment", traceback)
		self.assertIn("grant_type=refresh_token", traceback)
		self.assertIn("client_id=public-client", traceback)
		self.assertIn("state=ok", traceback)

	def test_sanitization_masks_mapping_subclasses(self):
		from oauthlib.oauth2.rfc6749.tokens import OAuth2Token
		from requests.structures import CaseInsensitiveDict

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		try:
			data = OAuth2Token(  # noqa: F841
				{
					"access_token": "super-secret-access",
					"refresh_token": "super-secret-refresh",
					"scope": "openid",
				}
			)
			headers = CaseInsensitiveDict(  # noqa: F841
				{"Authorization": "Bearer super-secret-bearer", "Accept": "application/json"}
			)
			raise Exception
		except Exception:
			with patch.dict(frappe.conf, {"developer_mode": 1}):
				traceback = frappe.get_traceback(with_context=True)

		self.assertNotIn("super-secret-access", traceback)
		self.assertNotIn("super-secret-refresh", traceback)
		self.assertNotIn("super-secret-bearer", traceback)
		self.assertIn("openid", traceback)
		self.assertIn("application/json", traceback)

	def test_sanitization_is_case_insensitive(self):
		try:
			PASSWORD = "should_be_masked_now"  # noqa: F841
			raise Exception
		except Exception:
			with patch.dict(frappe.conf, {"developer_mode": 1}):
				traceback = frappe.get_traceback(with_context=True)

		self.assertIn("Traceback with variables", traceback)  # with_context genuinely activated
		self.assertNotIn("should_be_masked_now", traceback)

	def test_sanitization_masks_session_id(self):
		try:
			sid = "super-secret-session-id"  # noqa: F841
			raise Exception
		except Exception:
			with patch.dict(frappe.conf, {"developer_mode": 1}):
				traceback = frappe.get_traceback(with_context=True)

		self.assertIn("Traceback with variables", traceback)  # with_context genuinely activated
		self.assertNotIn("super-secret-session-id", traceback)

	def test_sanitization_exact_match_rule_does_not_over_match(self):
		try:
			inside = "should_be_visible"  # noqa: F841
			consider = "should_be_visible"  # noqa: F841
			raise Exception
		except Exception:
			with patch.dict(frappe.conf, {"developer_mode": 1}):
				traceback = frappe.get_traceback(with_context=True)

		self.assertIn("should_be_visible", traceback)

	def test_sanitization_hides_object_attributes(self):
		class Connection:
			def __init__(self):
				self.password = "should_not_leak"

		try:
			connection = Connection()  # noqa: F841
			raise Exception
		except Exception:
			with patch.dict(frappe.conf, {"developer_mode": 1}):
				traceback = frappe.get_traceback(with_context=True)

		self.assertIn("connection =", traceback)
		self.assertNotIn("should_not_leak", traceback)

	def test_get_traceback_with_context_only_active_in_developer_mode(self):
		def boom():
			marker = "visible-marker"  # noqa: F841
			raise ValueError("boom")

		with patch.dict(frappe.conf, {"developer_mode": 0}):
			try:
				boom()
			except ValueError:
				traceback = frappe.get_traceback(with_context=True)
		self.assertNotIn("visible-marker", traceback)
		self.assertNotIn("Traceback with variables", traceback)

		with patch.dict(frappe.conf, {"developer_mode": 1}):
			try:
				boom()
			except ValueError:
				traceback = frappe.get_traceback(with_context=True)
		self.assertIn("visible-marker", traceback)
		self.assertIn("Traceback with variables", traceback)


class TestRounding(IntegrationTestCase):
	"""`flt(value, precision, rounding_method)` supports two tie-breaking rules:

	  - "Commercial Rounding": ties round away from zero  (== Decimal ROUND_HALF_UP)
	  - "Banker's Rounding":   ties round to nearest even  (== Decimal ROUND_HALF_EVEN)

	The exhaustive numeric behaviour is verified against those stdlib oracles in the
	property tests below. The example tests only document the contrast between methods
	and cover behaviour the oracles can't reach (string parsing, invalid input, etc.).
	"""

	def test_flt_parses_strings_and_ignores_invalid_input(self):
		self.assertEqual(flt(None), 0)
		self.assertEqual(flt("what"), 0)
		self.assertEqual(flt("0.3"), 0.3)
		# Thousands separators are stripped before conversion.
		self.assertEqual(flt("1,500.5", 2), 1500.5)

	def test_commercial_rounding_examples(self):
		method = "Commercial Rounding"
		# Ties round away from zero (contrast with banker's rounding below).
		self.assertEqual(flt("0.5", 0, rounding_method=method), 1)
		self.assertEqual(flt(2.5, 0, rounding_method=method), 3)
		self.assertEqual(flt(-0.5, 0, rounding_method=method), -1)
		# Representation-error tie that must still round up.
		self.assertEqual(flt(2.675, 2, rounding_method=method), 2.68)

	def test_bankers_rounding_examples(self):
		method = "Banker's Rounding"
		self.assertEqual(rounded(0, 0, rounding_method=method), 0)
		self.assertEqual(rounded(5.551115123125783e-17, 2, rounding_method=method), 0.0)
		# Ties round to the nearest even digit (contrast with commercial rounding above).
		self.assertEqual(flt("0.5", 0, rounding_method=method), 0)
		self.assertEqual(flt(2.5, 0, rounding_method=method), 2)
		self.assertEqual(flt(-0.5, 0, rounding_method=method), 0)
		self.assertEqual(flt(2.675, 2, rounding_method=method), 2.68)

	def test_rounding_does_not_inflate_exactly_representable_values(self):
		self.assertEqual(flt(9750000.0, 9, rounding_method="Commercial Rounding"), 9750000.0)
		self.assertEqual(flt(6500000.0, 9, rounding_method="Commercial Rounding"), 6500000.0)
		self.assertEqual(flt(26509905246072.0, 2, rounding_method="Commercial Rounding"), 26509905246072.0)
		self.assertEqual(flt(26509905246072.01, 2, rounding_method="Banker's Rounding"), 26509905246072.01)

	def test_commercial_rounding_breaks_representable_ties_away_from_zero(self):
		# Past 2**50 floats are spaced 0.25 apart, so a .5 tie is exactly representable.
		method = "Commercial Rounding"
		self.assertEqual(flt(2**50 + 0.5, 0, rounding_method=method), 2**50 + 1)
		self.assertEqual(flt(-(2**50) - 0.5, 0, rounding_method=method), -(2**50) - 1)

	@given(
		st.sampled_from(["Commercial Rounding", "Banker's Rounding"]),
		st.floats(min_value=-1e14, max_value=1e14, allow_nan=False, allow_infinity=False),
		st.integers(min_value=0, max_value=9),
	)
	def test_rounding_is_idempotent(self, rounding_method, number, precision):
		rounded_once = flt(number, precision, rounding_method=rounding_method)
		self.assertEqual(flt(rounded_once, precision, rounding_method=rounding_method), rounded_once)

	@IntegrationTestCase.change_settings("System Settings", {"rounding_method": "Commercial Rounding"})
	@given(
		st.decimals(min_value=-1e8, max_value=1e8),
		st.integers(min_value=-2, max_value=4),
	)
	def test_commercial_rounding_matches_round_half_up(self, number, precision):
		with localcontext() as ctx:
			ctx.rounding = ROUND_HALF_UP
			self.assertEqual(Decimal(str(flt(float(number), precision))), round(number, precision))

	@IntegrationTestCase.change_settings("System Settings", {"rounding_method": "Banker's Rounding"})
	@given(
		st.decimals(min_value=-1e8, max_value=1e8),
		st.integers(min_value=-2, max_value=4),
	)
	def test_bankers_rounding_matches_round_half_even(self, number, precision):
		self.assertEqual(Decimal(str(flt(float(number), precision))), round(number, precision))

	@given(
		st.sampled_from(["Commercial Rounding", "Banker's Rounding"]),
		st.floats(min_value=-1e8, max_value=1e8, allow_nan=False, allow_infinity=False),
		st.integers(min_value=-2, max_value=4),
	)
	def test_rounding_is_sign_symmetric(self, rounding_method, number, precision):
		# Regression: rounding a negated value must equal negating the rounded value.
		self.assertEqual(
			flt(-number, precision, rounding_method=rounding_method),
			-flt(number, precision, rounding_method=rounding_method),
		)

	def test_default_rounding(self):
		self.assertEqual(frappe.get_system_settings("rounding_method"), "Banker's Rounding")

	@given(
		st.floats(min_value=-(2**32) - 1, max_value=2**32 + 1),
		st.integers(min_value=-(2**63) - 1, max_value=2**63 + 1),
	)
	def test_cint(self, floating_point, integer):
		self.assertEqual(cint(integer), integer)
		self.assertEqual(cint(str(integer)), integer)
		self.assertEqual(cint(str(floating_point)), int(floating_point))


class TestArgumentTypingValidations(IntegrationTestCase):
	def test_validate_argument_types(self):
		from unittest.mock import AsyncMock, MagicMock, Mock

		from frappe.core.doctype.doctype.doctype import DocType

		@validate_argument_types
		def test_simple_types(a: int, b: float, c: bool):
			return a, b, c

		@validate_argument_types
		def test_sequence(a: str, b: list[dict] | None = None, c: dict[str, int] | None = None):
			return a, b, c

		@validate_argument_types
		def test_doctypes(a: DocType | dict):
			return a

		@validate_argument_types
		def test_mocks(a: str):
			return a

		self.assertEqual(test_simple_types(True, 2.0, True), (1, 2.0, True))
		self.assertEqual(test_simple_types(1, 2, 1), (1, 2.0, True))
		self.assertEqual(test_simple_types(1.0, 2, 1), (1, 2.0, True))
		self.assertEqual(test_simple_types(1, 2, "1"), (1, 2.0, True))
		with self.assertRaises(FrappeTypeError):
			test_simple_types(1, 2, "a")
		with self.assertRaises(FrappeTypeError):
			test_simple_types(1, 2, None)

		self.assertEqual(test_sequence("a", [{"a": 1}], {"a": 1}), ("a", [{"a": 1}], {"a": 1}))
		self.assertEqual(test_sequence("a", None, None), ("a", None, None))
		self.assertEqual(test_sequence("a", [{"a": 1}], None), ("a", [{"a": 1}], None))
		self.assertEqual(test_sequence("a", None, {"a": 1}), ("a", None, {"a": 1}))
		self.assertEqual(test_sequence("a", [{"a": 1}], {"a": "1.0"}), ("a", [{"a": 1}], {"a": 1}))
		with self.assertRaises(FrappeTypeError):
			test_sequence("a", [{"a": 1}], True)

		doctype = frappe.get_last_doc("DocType")
		self.assertEqual(test_doctypes(doctype), doctype)
		self.assertEqual(test_doctypes(doctype.as_dict()), doctype.as_dict())
		with self.assertRaises(FrappeTypeError):
			test_doctypes("a")

		self.assertEqual(test_mocks("Hello World"), "Hello World")
		for obj in (AsyncMock, MagicMock, Mock):
			obj_instance = obj()
			self.assertEqual(test_mocks(obj_instance), obj_instance)
		with self.assertRaises(FrappeTypeError):
			test_mocks(1)

	def test_validate_string_annotations(self):
		@validate_argument_types
		def test_strings(name: "str", count: "int | None" = None, other: "Undefined" = None):  # noqa: F821
			return name, count, other

		self.assertEqual(test_strings("a", "1"), ("a", 1, None))
		with self.assertRaises(FrappeTypeError):
			test_strings({"name": ("like", "%")})

		# unresolvable forward refs are not validated
		obj = object()
		self.assertEqual(test_strings("a", other=obj), ("a", None, obj))

		@validate_argument_types
		def test_nested(docs: "str | list[dict | Undefined]"):  # noqa: F821
			return docs

		self.assertEqual(test_nested([obj]), [obj])

	def test_skip_invalid_string_annotation(self):
		@validate_argument_types
		def test_invalid(name: "free text"):
			return name

		self.assertEqual(test_invalid({"a": 1}), {"a": 1})

	def test_whitelisted_method_validates_string_annotations(self):
		from frappe.handler import execute_cmd

		# document_follow uses `from __future__ import annotations`, so its annotations are strings
		form_dict = frappe._dict(doctype="ToDo", doc_name={"owner": "Administrator"})
		with (
			self.set_user("test@example.com"),
			patch.object(frappe.local, "request", frappe._dict(method="POST"), create=True),
			patch.object(frappe.local, "form_dict", form_dict),
		):
			self.assertRaises(
				FrappeTypeError, execute_cmd, "frappe.desk.form.document_follow.follow_document"
			)

	def test_validate_literal(self):
		@validate_argument_types
		def test_literal(kind: Literal["a", "b"]):
			return kind

		self.assertEqual(test_literal("a"), "a")
		with self.assertRaises(FrappeTypeError):
			test_literal("c")


class TestChangeLog(IntegrationTestCase):
	def test_parse_latest_non_beta_release_skips_invalid_tags(self):
		from semantic_version import Version

		current_version = Version("16.28.0")
		self.assertEqual(
			parse_latest_non_beta_release(
				[
					{"tag_name": "v14-baseline"},
					{"tag_name": "v16.29.0"},
					{"tag_name": "v16.30.0", "prerelease": True},
				],
				current_version,
			),
			"16.29.0",
		)
		self.assertIsNone(parse_latest_non_beta_release([{"tag_name": "v14-baseline"}], current_version))
		self.assertEqual(
			parse_latest_non_beta_release([{"tag_name": "v16.29.0-dev"}], current_version),
			"16.29.0-dev",
		)
		self.assertIsNone(parse_latest_non_beta_release([{"tag_name": "vv16.29.0"}], current_version))

	def test_get_remote_url(self):
		self.assertIsInstance(get_source_url("frappe"), str)

	def test_parse_github_url(self):
		# using erpnext as repo in order to be different from the owner
		owner, repo = parse_github_url("https://github.com/frappe/erpnext.git")
		self.assertEqual(owner, "frappe")
		self.assertEqual(repo, "erpnext")

		owner, repo = parse_github_url("https://github.com/frappe/erpnext")
		self.assertEqual(owner, "frappe")
		self.assertEqual(repo, "erpnext")

		owner, repo = parse_github_url("git@github.com:frappe/erpnext.git")
		self.assertEqual(owner, "frappe")
		self.assertEqual(repo, "erpnext")

		owner, repo = parse_github_url("https://gitlab.com/gitlab-org/gitlab")
		self.assertIsNone(owner)
		self.assertIsNone(repo)

		self.assertRaises(ValueError, parse_github_url, remote_url=None)

	def test_check_for_update_skips_develop_branch(self):
		from semantic_version import Version

		versions = {
			"on_develop": {"title": "On Develop", "branch_version": "develop"},
			"released": {"title": "Released", "version": "1.0.0"},
		}
		with (
			patch("frappe.get_system_settings", return_value=0),
			patch("frappe.is_setup_complete", return_value=True),
			patch("frappe.utils.change_log.get_app_versions", return_value=versions),
			patch("frappe.utils.change_log.get_source_url", return_value="https://github.com/frappe/app"),
			patch(
				"frappe.utils.change_log.check_release_on_github", return_value=(Version("2.0.0"), "frappe")
			),
			patch("frappe.utils.change_log.security_issues_count", return_value=0),
			patch("frappe.utils.change_log.add_message_to_redis"),
		):
			updates = check_for_update()

		self.assertEqual([u.app_name for u in updates.major], ["released"])


class TestCrypto(IntegrationTestCase):
	def test_hashing(self):
		self.assertEqual(sha256_hash(""), "e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855")
		self.assertEqual(
			sha256_hash(b"The quick brown fox jumps over the lazy dog"),
			"d7a8fbb307d7809469ca9abcb0082e4f8d5651e46d3cdb762d02d0bf37c9e592",
		)


class TestURLTrackers(IntegrationTestCase):
	def test_add_trackers_to_url(self):
		url = "https://example.com"
		source = "test_source"
		campaign = "test_campaign"
		medium = "test_medium"
		content = "test_content"

		with patch("frappe.db.get_value") as mock_get_value:
			mock_get_value.side_effect = lambda *args: args[1]  # Return unslugged input value
			result = add_trackers_to_url(url, source, campaign, medium, content)

		expected = "https://example.com?utm_source=test_source&utm_medium=test_medium&utm_campaign=test_campaign&utm_content=test_content"
		self.assertEqual(result, expected)

	def test_parse_and_map_trackers_from_url(self):
		url = "https://example.com?utm_source=test_source&utm_medium=test_medium&utm_campaign=test_campaign&utm_content=test_content"

		with patch("frappe.db.get_value") as mock_get_value:
			mock_get_value.return_value = None  # Simulate no existing records
			result = parse_and_map_trackers_from_url(url)

		expected = {
			"utm_source": "test_source",
			"utm_medium": "test_medium",
			"utm_campaign": "test_campaign",
			"utm_content": "test_content",
		}
		self.assertEqual(result, expected)

	def test_map_trackers(self):
		url_trackers = {
			"utm_source": "test_source",
			"utm_medium": "test_medium",
			"utm_campaign": "test_campaign",
			"utm_content": "test_content",
		}

		result = map_trackers(url_trackers, create=True)

		expected = {
			"utm_source": frappe.get_doc("UTM Source", "test_source"),
			"utm_medium": frappe.get_doc("UTM Medium", "test_medium"),
			"utm_campaign": frappe.get_doc("UTM Campaign", "test_campaign"),
			"utm_content": "test_content",
		}
		self.assertDocumentEqual(result["utm_source"], expected["utm_source"])
		self.assertDocumentEqual(result["utm_medium"], expected["utm_medium"])
		self.assertDocumentEqual(result["utm_campaign"], expected["utm_campaign"])
		self.assertEqual(result["utm_content"], expected["utm_content"])


class TestDataUtils(UnitTestCase):
	def setUp(self):
		frappe.local.lang = "en"

	def tearDown(self):
		frappe.local.lang = "en"

	def test_orjson_dumps_fallback_on_large_integers(self):
		def normalize(v):
			return json.loads(v)

		big = 2**63 + 1
		result = orjson_dumps({"big": big})
		self.assertEqual(normalize(result), normalize(json.dumps({"big": big})))

		result_bytes = orjson_dumps({"big": big}, decode=False)
		self.assertIsInstance(result_bytes, bytes)
		self.assertEqual(normalize(result_bytes), normalize(json.dumps({"big": big}).encode()))

	def test_comma_and(self):
		self.assertEqual(comma_and(["a", "b", "c"]), "'a', 'b', and 'c'")
		self.assertEqual(comma_and(["a", "b", "c"], add_quotes=False), "a, b, and c")
		self.assertEqual(comma_and(["a", "b"]), "'a' and 'b'")

		frappe.local.lang = "pt-BR"

		self.assertEqual(comma_and(["a", "b", "c"]), "'a', 'b' e 'c'")
		self.assertEqual(comma_and(["a", "b", "c"], add_quotes=False), "a, b e c")

	def test_comma_or(self):
		self.assertEqual(comma_or(["a", "b", "c"]), "'a', 'b', or 'c'")
		self.assertEqual(comma_or(["a", "b", "c"], add_quotes=False), "a, b, or c")
		self.assertEqual(comma_or(["a", "b"]), "'a' or 'b'")

		frappe.local.lang = "pt-BR"

		self.assertEqual(comma_or(["a", "b", "c"]), "'a', 'b' ou 'c'")
		self.assertEqual(comma_or(["a", "b", "c"], add_quotes=False), "a, b ou c")


class TestMsgPrint(UnitTestCase):
	def tearDown(self) -> None:
		super().tearDown()
		frappe.clear_messages()

	def test_msgprint(self):
		frappe.msgprint("Validate: <script>alert('bounty')</script>")
		message = frappe.get_message_log()[-1]

		self.assertNotIn("script", message.message)

		frappe.msgprint("<ul><li>abc<li></ul>")
		message = frappe.get_message_log()[-1]
		self.assertIn("<ul><li>", message.message)

	def test_raised_message_keeps_html_in_a_terminal(self):
		with (
			patch("sys.stdin") as stdin,
			patch.dict(frappe.local.flags, {"print_messages": True}),
			patch("builtins.print") as printed,
		):
			stdin.isatty.return_value = True
			with self.assertRaises(frappe.ValidationError) as raised:
				frappe.throw("first<br>second")  # nosemgrep: frappe-missing-translate-function-python

		self.assertEqual(str(raised.exception), "first<br>second")
		printed.assert_called_once()
		self.assertNotIn("<br>", printed.call_args.args[0])

	def test_thrown_message_names_its_flow_skill(self):
		with self.assertRaises(frappe.ValidationError):
			# nosemgrep: frappe-missing-translate-function-python
			frappe.throw("Stock is negative", flow_skill="erpnext/negative-stock")

		self.assertEqual(frappe.get_message_log()[-1].flow_skill, "erpnext/negative-stock")

	def test_thrown_message_names_its_request(self):
		from frappe.utils import set_request

		with patch.object(frappe.local, "request", None, create=True):
			set_request(path="/api/method/frappe.client.get")
			with self.assertRaises(frappe.ValidationError):
				# nosemgrep: frappe-missing-translate-function-python
				frappe.throw("Stock is negative")

		self.assertEqual(frappe.get_message_log()[-1].request_path, "/api/method/frappe.client.get")


class TestAddUserInfo(IntegrationTestCase):
	def test_add_user_info_by_id_or_email(self):
		from frappe.core.doctype.user.test_user import test_user

		with test_user(roles=[], generated_id=True) as user:
			user_info = {}
			frappe.utils.add_user_info([user.name, user.email.upper(), None], user_info)

			self.assertEqual(user_info[user.name].name, user.name)
			self.assertEqual(user_info[user.email.upper()].name, user.name)

	def test_add_user_info_prefers_the_id(self):
		from frappe.core.doctype.user.test_user import test_user

		with test_user(roles=[], generated_id=True) as other:
			legacy = frappe.new_doc(
				"User", email=f"legacy_{other.email}", first_name="Legacy", send_welcome_email=0
			)
			# a clash from before v17, which validation refuses now
			legacy.flags.ignore_validate = True
			legacy.insert(set_name=other.email)
			self.addCleanup(legacy.delete, force=True, ignore_permissions=True)

			user_info = {}
			frappe.utils.add_user_info(other.email, user_info)
			self.assertEqual(user_info[other.email].name, legacy.name)
