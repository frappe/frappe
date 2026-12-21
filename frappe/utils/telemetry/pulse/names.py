"""Which names may leave a site in a Pulse event.

A name goes out only if a public app ships it. A user-made record or one from a private app
goes as `custom`: a doctype named after a company or a project says who the site is.
"""

import os

import frappe
from frappe.modules.utils import get_doc_path
from frappe.utils.caching import site_cache

CUSTOM = "custom"

# Apps Frappe maintains in public. A third-party public app opts in with `pulse_public_app = 1`
# in its hooks.
PUBLIC_APPS = frozenset(
	{
		"frappe",
		"erpnext",
		"hrms",
		"payments",
		"lending",
		"print_designer",
		"builder",
		"helpdesk",
		"crm",
		"insights",
		"lms",
		"wiki",
		"gameplan",
		"drive",
		"raven",
		"webshop",
		"blog",
		"newsletter",
		"pulse",
	}
)

# What a Desk route or an event can name. The values are what the site's public apps ship.
KINDS = (
	"apps",
	"doctypes",
	"reports",
	"pages",
	"workspaces",
	"dashboards",
	"form_tours",
	"onboardings",
	"steps",
)


def is_public_app(app: str) -> bool:
	return app in PUBLIC_APPS or bool(frappe.get_hooks("pulse_public_app", app_name=app))


@site_cache(ttl=60 * 60)
def shipped() -> dict[str, frozenset[str]]:
	"""The names of everything the site's public apps ship, by kind.

	Kept for an hour in each worker: a new app or doctype shows as `custom` until then, which
	is the safe way round.
	"""
	apps = [app for app in frappe.get_installed_apps() if is_public_app(app)]
	modules = (
		frappe.get_all("Module Def", filters={"app_name": ["in", apps], "custom": 0}, pluck="name")
		if apps
		else []
	)

	def names(doctype: str, **filters) -> frozenset[str]:
		if not modules:
			return frozenset()
		return frozenset(
			frappe.get_all(doctype, filters={"module": ["in", modules], **filters}, pluck="name")
		)

	onboardings, steps = _shipped_onboardings(modules)
	return {
		"apps": frozenset(apps),
		"doctypes": names("DocType", custom=0),
		"reports": names("Report", is_standard="Yes"),
		"pages": names("Page", standard="Yes"),
		"workspaces": names("Workspace", standard=1),
		"dashboards": names("Dashboard", is_standard=1),
		"form_tours": names("Form Tour", is_standard=1),
		"onboardings": onboardings,
		"steps": steps,
	}


def _shipped_onboardings(modules: list[str]) -> tuple[frozenset[str], frozenset[str]]:
	"""Onboardings and steps with a file in a public app: neither says which app ships it."""
	if not modules:
		return frozenset(), frozenset()

	def has_file(module: str, doctype: str, name: str) -> bool:
		folder = get_doc_path(module, doctype, name)
		return os.path.exists(os.path.join(folder, f"{frappe.scrub(name)}.json"))

	onboardings, steps = set(), set()
	for onboarding in frappe.get_all(
		"Module Onboarding", filters={"module": ["in", modules]}, fields=["name", "module"]
	):
		if not has_file(onboarding.module, "Module Onboarding", onboarding.name):
			continue
		onboardings.add(onboarding.name)
		for step in frappe.get_all(
			"Onboarding Step Map",
			filters={"parenttype": "Module Onboarding", "parent": onboarding.name},
			pluck="step",
		):
			if has_file(onboarding.module, "Onboarding Step", step):
				steps.add(step)

	return frozenset(onboardings), frozenset(steps)


def public_name(kind: str, name):
	"""`name` if a public app ships it, else `custom`. `kind` is one of KINDS."""
	if name and name in shipped()[kind]:
		return name

	return CUSTOM


def app_name(app):
	"""The app as an event names it: an installed app that is not public is `custom`.

	Names that are not apps (`frappe_onboarding`, `setup`) are the caller's own and stay.
	"""
	if not app or app in shipped()["apps"] or app not in frappe.get_installed_apps():
		return app

	return CUSTOM


def scrub_properties(properties: dict | None) -> dict:
	"""Properties with the names of doctypes and apps that only this site has replaced."""
	if not properties:
		return {}

	scrubbed = dict(properties)
	if "doctype" in scrubbed:
		scrubbed["doctype"] = public_name("doctypes", scrubbed["doctype"])
	if "app" in scrubbed:
		scrubbed["app"] = app_name(scrubbed["app"])
	if isinstance(scrubbed.get("apps"), list | tuple):
		scrubbed["apps"] = [app_name(app) for app in scrubbed["apps"]]

	return scrubbed
