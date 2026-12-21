# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import frappe
from frappe.core.doctype.custom_icon.custom_icon import (
	clear_symbol_cache,
	get_custom_icons,
	get_symbols,
	to_symbol,
)
from frappe.tests import IntegrationTestCase

SAFE_SVG = '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 16 16"><circle cx="8" cy="8" r="6" fill="currentColor"></circle></svg>'
LUCIDE_SVG = '<svg xmlns="http://www.w3.org/2000/svg" width="24" height="24" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2"><path d="M3 3h18"></path></svg>'


class TestCustomIcon(IntegrationTestCase):
	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		# the cache outlives the rolled back transaction
		clear_symbol_cache()

	def test_safe_svg_is_kept(self):
		icon = frappe.get_doc({"doctype": "Custom Icon", "icon_name": "test-dot", "svg": SAFE_SVG}).insert()
		self.assertIn("<circle", icon.svg)
		self.assertIn('fill="currentColor"', icon.svg)

	def test_scripts_and_handlers_are_stripped(self):
		icon = frappe.get_doc(
			{
				"doctype": "Custom Icon",
				"icon_name": "test-evil",
				"svg": '<svg viewBox="0 0 16 16" onload="alert(1)"><script>alert(1)</script><path d="M0 0h16v16H0z"/></svg>',
			}
		).insert()
		self.assertNotIn("script", icon.svg)
		self.assertNotIn("onload", icon.svg)
		self.assertIn("<path", icon.svg)

	def test_plain_html_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{"doctype": "Custom Icon", "icon_name": "test-html", "svg": "<div>not an icon</div>"}
			).insert()

	def test_trailing_content_after_svg_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc(
				{"doctype": "Custom Icon", "icon_name": "test-trailing", "svg": SAFE_SVG + "<svg></svg>"}
			).insert()

	def test_empty_svg_is_rejected(self):
		with self.assertRaises(frappe.ValidationError):
			frappe.get_doc({"doctype": "Custom Icon", "icon_name": "test-empty", "svg": ""}).insert()

	def test_symbol_carries_the_id_and_drawing(self):
		symbol = to_symbol("test-dot", SAFE_SVG)
		self.assertIn('id="icon-test-dot"', symbol)
		self.assertIn('viewBox="0 0 16 16"', symbol)
		self.assertIn("<circle", symbol)
		self.assertTrue(symbol.startswith("<symbol"))
		self.assertNotIn("ns0:", symbol)

	def test_symbol_keeps_presentation_attributes_but_drops_sizing(self):
		symbol = to_symbol("test-line", LUCIDE_SVG)
		self.assertIn('stroke="currentColor"', symbol)
		self.assertIn('stroke-width="2"', symbol)
		self.assertIn('fill="none"', symbol)
		self.assertNotIn('width="24"', symbol)
		self.assertNotIn('height="24"', symbol)
		self.assertNotIn('stroke="none"', symbol)

	def test_names_that_carry_markup_are_rejected(self):
		# `<` and `>` never reach validate, since document naming rejects them first
		for icon_name in ('evil" onload="alert(1)', "<img src=x>", "spaced name", "quote'name"):
			with self.assertRaises((frappe.ValidationError, frappe.NameError)):
				frappe.get_doc({"doctype": "Custom Icon", "icon_name": icon_name, "svg": SAFE_SVG}).insert()

	def test_symbol_without_a_stroke_opts_out_of_the_desk_stroke(self):
		self.assertIn('stroke="none"', to_symbol("test-dot", SAFE_SVG))

	def test_saved_icons_reach_the_sprite(self):
		frappe.get_doc({"doctype": "Custom Icon", "icon_name": "test-dot", "svg": SAFE_SVG}).insert()
		symbols = get_symbols()
		self.assertIn("test-dot", [symbol["name"] for symbol in symbols])

	def test_deleting_an_icon_drops_it_from_the_sprite(self):
		icon = frappe.get_doc({"doctype": "Custom Icon", "icon_name": "test-dot", "svg": SAFE_SVG}).insert()
		get_symbols()
		icon.delete()
		self.assertNotIn("test-dot", [symbol["name"] for symbol in get_symbols()])

	def test_any_logged_in_user_reads_the_icons(self):
		frappe.get_doc({"doctype": "Custom Icon", "icon_name": "test-dot", "svg": SAFE_SVG}).insert()
		# a website user with no roles: desk sends the icons to everyone
		reader = frappe.get_doc(
			{
				"doctype": "User",
				"email": "icon-reader@example.com",
				"first_name": "Icon",
				"send_welcome_email": 0,
			}
		).insert(ignore_permissions=True)
		frappe.set_user(reader.name)
		frappe.is_whitelisted(get_custom_icons)
		icons = get_custom_icons()["icons"]
		self.assertIn({"icon_name": "test-dot", "symbol": to_symbol("test-dot", SAFE_SVG)}, icons)

	def test_guests_cannot_read_the_icons(self):
		frappe.set_user("Guest")
		with self.assertRaises(frappe.PermissionError):
			frappe.is_whitelisted(get_custom_icons)

	def test_icons_are_read_with_get(self):
		self.assertNotIn("POST", frappe.allowed_http_methods_for_whitelisted_func[get_custom_icons])

	def test_icons_arrive_sanitized(self):
		frappe.get_doc(
			{
				"doctype": "Custom Icon",
				"icon_name": "test-evil",
				"svg": '<svg viewBox="0 0 16 16" onload="alert(1)"><script>alert(1)</script><path d="M0 0h16v16H0z"/></svg>',
			}
		).insert()
		symbol = next(
			icon["symbol"] for icon in get_custom_icons()["icons"] if icon["icon_name"] == "test-evil"
		)
		self.assertNotIn("script", symbol)
		self.assertNotIn("onload", symbol)
		self.assertIn('id="icon-test-evil"', symbol)

	def test_icons_come_from_the_symbol_cache(self):
		frappe.get_doc({"doctype": "Custom Icon", "icon_name": "test-dot", "svg": SAFE_SVG}).insert()
		get_symbols()
		# a row written behind the document's back reaches no reader until the cache is cleared
		frappe.db.set_value("Custom Icon", "test-dot", "svg", LUCIDE_SVG, update_modified=False)
		icons = get_custom_icons()["icons"]
		self.assertIn({"icon_name": "test-dot", "symbol": to_symbol("test-dot", SAFE_SVG)}, icons)

	def test_icons_are_bounded(self):
		for name in ("test-a", "test-b"):
			frappe.get_doc({"doctype": "Custom Icon", "icon_name": name, "svg": SAFE_SVG}).insert()
		total = len(get_symbols())
		answer = get_custom_icons(limit=total - 1)
		self.assertEqual(len(answer["icons"]), total - 1)
		self.assertTrue(answer["has_more"])
		self.assertFalse(get_custom_icons()["has_more"])

	def test_icons_page_through_with_start(self):
		for name in ("test-a", "test-b", "test-c"):
			frappe.get_doc({"doctype": "Custom Icon", "icon_name": name, "svg": SAFE_SVG}).insert()
		names = [icon["name"] for icon in get_symbols()]
		first = get_custom_icons(limit=2)
		rest = get_custom_icons(start=2, limit=500)
		self.assertEqual([icon["icon_name"] for icon in first["icons"] + rest["icons"]], names)
		self.assertTrue(first["has_more"])
		self.assertFalse(rest["has_more"])
		self.assertEqual(get_custom_icons(start=len(names))["icons"], [])
