import frappe

ISLAND_PREFIX = "frappe.studio."


def get_island_assets(name: str) -> dict | None:
	"""The assets of `frappe.studio.<app>`, for a built app that is published as an island."""
	if not name.startswith(ISLAND_PREFIX):
		return None
	app_name = name.removeprefix(ISLAND_PREFIX)
	if not frappe.db.exists("Studio App", {"name": app_name, "publish_as_island": 1}):
		return None
	app = frappe.get_cached_doc("Studio App", app_name)
	island = app.get_assets_from_manifest("island") if app.is_published else None
	if not island:
		return None
	stylesheet = next(iter(island["stylesheets"]), None)
	return {
		"js": island["script"],
		"css": stylesheet and stylesheet.removesuffix(".css") + ".host.css",
	}
