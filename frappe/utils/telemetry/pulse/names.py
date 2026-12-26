"""Which names may leave a site in a Pulse event.

A name goes out only if a public app ships it. A user-made record or one from a private app
goes as `custom`: a doctype named after a company or a project says who the site is.
"""

import os

import frappe
from frappe.modules.utils import get_doc_path
from frappe.utils import cint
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
		"india_payroll",
		"taxjar_integration",
		"telephony",
		"education",
	}
)

# Names the framework gives events that are not an app's: they say no site's own names.
PSEUDO_APPS = frozenset({"frappe_onboarding", "frappe_ui_tours", "setup"})

# Events the framework itself sends for any app, and the properties each has. Another event of an
# app that is not public is not sent: its name says what the app is. Of these, only the keys here.
OWN_EVENTS = {
	"pageview": frozenset({"route"}),
	"app_heartbeat": frozenset({"app_version", "frappe_version"}),
	"document_created": frozenset({"doctype", "action"}),
	"document_modified": frozenset({"doctype", "action"}),
}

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
	# the hook's value, not its presence: `pulse_public_app = 0` says no
	return app in PUBLIC_APPS or any(cint(v) for v in frappe.get_hooks("pulse_public_app", app_name=app))


# Doctype, filters of the records a public app may ship, and the kinds that are in a file
FILE_KINDS = {
	"doctypes": ("DocType", {"custom": 0}),
	"reports": ("Report", {"is_standard": "Yes"}),
	"pages": ("Page", {"standard": "Yes"}),
	"workspaces": ("Workspace", {"standard": 1}),
	"dashboards": ("Dashboard", {"is_standard": 1}),
	"form_tours": ("Form Tour", {"is_standard": 1}),
}


@site_cache(ttl=60 * 60)
def shipped() -> dict[str, frozenset[str]]:
	"""The names of everything the site's public apps ship, by kind.

	A record ships if it has a folder in a public app: its flags (`standard`, `module`) are
	fields that a user with a role can set on a record of their own.

	Kept for an hour in each worker: a new app or doctype shows as `custom` until then, which
	is the safe way round.
	"""
	apps = [app for app in frappe.get_installed_apps() if is_public_app(app)]
	modules = (
		frappe.get_all("Module Def", filters={"app_name": ["in", apps], "custom": 0}, pluck="name")
		if apps
		else []
	)

	onboardings, steps = _shipped_onboardings(modules)
	names = {kind: _with_file(modules, doctype, filters) for kind, (doctype, filters) in FILE_KINDS.items()}
	return {"apps": frozenset(apps), **names, "onboardings": onboardings, "steps": steps}


def _has_file(module: str, doctype: str, name: str) -> bool:
	folder = get_doc_path(module, doctype, name)
	return os.path.exists(os.path.join(folder, f"{frappe.scrub(name)}.json"))


def _with_file(modules: list[str], doctype: str, filters: dict) -> frozenset[str]:
	"""The records with a folder in their module's directory in the app: one listing per module."""
	if not modules:
		return frozenset()

	records = frappe.get_all(
		doctype, filters={"module": ["in", modules], **filters}, fields=["name", "module"]
	)
	folders = {}
	shipped_records = set()
	for record in records:
		if record.module not in folders:
			folders[record.module] = _folders(record.module, doctype)
		if frappe.scrub(record.name) in folders[record.module]:
			shipped_records.add(record.name)

	return frozenset(shipped_records)


def _folders(module: str, doctype: str) -> set[str]:
	path = os.path.join(frappe.get_module_path(module), frappe.scrub(doctype))
	try:
		return {entry.name for entry in os.scandir(path) if entry.is_dir()}
	except OSError:
		return set()


def _shipped_onboardings(modules: list[str]) -> tuple[frozenset[str], frozenset[str]]:
	"""Onboardings and steps with a file in a public app: neither says which app ships it."""
	if not modules:
		return frozenset(), frozenset()

	onboardings, steps = set(), set()
	for onboarding in frappe.get_all(
		"Module Onboarding", filters={"module": ["in", modules]}, fields=["name", "module"]
	):
		if not _has_file(onboarding.module, "Module Onboarding", onboarding.name):
			continue
		onboardings.add(onboarding.name)
		for step in frappe.get_all(
			"Onboarding Step Map",
			filters={"parenttype": "Module Onboarding", "parent": onboarding.name},
			pluck="step",
		):
			if _has_file(onboarding.module, "Onboarding Step", step):
				steps.add(step)

	return frozenset(onboardings), frozenset(steps)


def public_name(kind: str, name):
	"""`name` if a public app ships it, else `custom`. `kind` is one of KINDS."""
	if name and name in shipped()[kind]:
		return name

	return CUSTOM


def app_name(app):
	"""The app as an event names it: a public app or the framework's own name, else `custom`.

	An event with no app is `custom` too: it does not say whose it is.
	"""
	if app and (app in PSEUDO_APPS or app in shipped()["apps"]):
		return app

	return CUSTOM


def name_of_app(app, name):
	"""A name the code of `app` chose (a function, a step), as an event may carry it."""
	return name if app_name(app) != CUSTOM else CUSTOM


def is_sendable(event_name: str, app) -> bool:
	"""False for an event of an app that is not public, other than the ones the framework sends."""
	return app_name(app) != CUSTOM or event_name in OWN_EVENTS


def own_properties(event_name: str, properties: dict | None) -> dict | None:
	"""For an app that is not public: only the properties the framework's own event has, and no route."""
	properties = {k: v for k, v in (properties or {}).items() if k in OWN_EVENTS[event_name]}
	if "route" in properties:
		properties["route"] = CUSTOM

	return properties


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
