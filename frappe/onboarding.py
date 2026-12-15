import json

import frappe


@frappe.whitelist(methods=["GET", "POST"], allow_website_user=True)
def get_onboarding_status():
	onboarding_status = frappe.db.get_value("User", frappe.session.user, "onboarding_status")
	return frappe.parse_json(onboarding_status) if onboarding_status else {}


@frappe.whitelist(methods=["POST"])
def update_user_onboarding_status(steps: str | list | dict, appName: str):
	steps = frappe.parse_json(steps)

	# get the current onboarding status
	onboarding_status = frappe.db.get_value("User", frappe.session.user, "onboarding_status")
	onboarding_status = frappe.parse_json(onboarding_status)

	# update the onboarding status
	onboarding_status[appName + "_onboarding_status"] = steps

	frappe.db.set_value(
		"User", frappe.session.user, "onboarding_status", json.dumps(onboarding_status), update_modified=False
	)
