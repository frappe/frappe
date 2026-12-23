import frappe

ISLAND_PREFIX = "frappe.studio."


def get_island_assets(name: str) -> dict | None:
	if not name.startswith(ISLAND_PREFIX):
		return None

	app_name = name.removeprefix(ISLAND_PREFIX)
	try:
		app = frappe.get_cached_doc("Studio App", app_name)
	except frappe.DoesNotExistError:
		frappe.clear_last_message()
		return None

	if not app.publish_as_island or not app.is_published:
		return None

	island = app.get_assets_from_manifest("island")
	if not island:
		return None
	stylesheet = next(iter(island["stylesheets"]), None)
	return {
		"js": island["script"],
		"css": stylesheet and stylesheet.removesuffix(".css") + ".host.css",
	}
