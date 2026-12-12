from typing import Any

import frappe
from frappe import _
from frappe.rate_limiter import rate_limit
from frappe.utils import validate_phone_number_with_country_code


def get_base_url():
	url = "https://frappecloud.com"
	if frappe.conf.developer_mode and frappe.conf.get("fc_base_url"):
		url = frappe.conf.get("fc_base_url")
	return url


def get_site_login_url():
	return f"{get_base_url()}/dashboard/login"


def get_site_name():
	site_name = frappe.local.site
	if frappe.conf.developer_mode and frappe.conf.get("saas_billing_site_name"):
		site_name = frappe.conf.get("saas_billing_site_name")
	return site_name


def mock_billing_enabled() -> bool:
	"""True when a developer asked for fake Frappe Cloud billing data.

	Put both of these in site_config.json to see the trial/upgrade banner on a
	local site that has no Frappe Cloud credentials:

	    "developer_mode": 1,
	    "mock_fc_billing": 1

	Optionally set "mock_fc_trial_days" (default 7) to move the trial end date.
	"""
	return bool(frappe.conf.developer_mode and frappe.conf.get("mock_fc_billing"))


def mock_site_info() -> dict:
	"""Stand-in for what Frappe Cloud would report for a site on a trial plan."""
	from frappe.utils import add_days, cint, nowdate

	trial_days = cint(frappe.conf.get("mock_fc_trial_days")) or 7
	site_name = get_site_name()

	return {
		"name": site_name,
		"site_name": site_name,
		"base_url": get_base_url(),
		"trial_end_date": add_days(nowdate(), trial_days),
		"plan": {"is_trial_plan": True},
		"is_fc_user": True,
		"setup_complete": cint(frappe.get_system_settings("setup_complete")),
		"consulting_cta": bool(frappe.conf.get("mock_fc_consulting_cta")),
	}


def get_headers():
	# check if user is system manager
	if frappe.get_roles(frappe.session.user).count("System Manager") == 0:
		frappe.throw(_("You are not allowed to access this resource"))

	# check if communication secret is set
	if not frappe.conf.get("fc_communication_secret"):
		frappe.throw(_("Communication secret not set"))

	return {
		"X-Site-Token": frappe.conf.get("fc_communication_secret"),
		"X-Site-User": frappe.utils.get_email_address(),
		"X-Site": get_site_name(),
	}


def post(method: str, json: dict | None = None):
	"""POST to a whitelisted method on Frappe Cloud with this site's credentials."""
	import requests

	return requests.post(
		f"{get_base_url()}/api/method/{method}", headers=get_headers(), json=json, timeout=(5, 10)
	)


@frappe.whitelist(methods=["GET", "POST"])
def current_site_info():
	import requests

	from frappe.utils import cint

	frappe.only_for("System Manager")

	if mock_billing_enabled():
		# not cached, so tweaking site_config shows up on the next reload
		return mock_site_info()

	cache_key = f"fc_current_site_info:{frappe.local.site}"
	cached_data = frappe.cache.get_value(cache_key)
	if cached_data:
		return cached_data

	res = {}
	try:
		request = post("press.saas.api.site.info")
	except requests.RequestException:
		return None
	if request.status_code == 200:
		res = request.json().get("message")
		if not res or not isinstance(res, dict):
			return None

	site_info = {
		**res,
		"site_name": get_site_name(),
		"base_url": get_base_url(),
		"setup_complete": cint(frappe.get_system_settings("setup_complete")),
	}

	frappe.cache.set_value(cache_key, site_info, expires_in_sec=600)

	return site_info


@frappe.whitelist(methods=["POST"])
def api(method: str, data: str | dict[str, Any] | None = None):
	if data is None:
		data = {}
	request = post(f"press.saas.api.{method}", json=data)
	if request.status_code == 200:
		return request.json().get("message")
	else:
		frappe.throw(_("Failed while calling API {0}", method))


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=5, seconds=60 * 60, user_based=True)
def consulting_request(
	company: str,
	mobile_no: str,
	note: str | None = None,
	current_business_tool: str | None = None,
	no_of_employees: str | None = None,
) -> None:
	"""Hand a request for a consulting call to Frappe Cloud.

	Frappe Cloud matches the request to this site from the request headers and owns what
	happens to it next. Calling this again with the optional fields amends the same request.
	"""
	import requests

	frappe.only_for("System Manager")

	company = (company or "").strip()
	if not company:
		frappe.throw(_("Please enter your company name."), title=_("Company Required"))

	if not mobile_no:
		frappe.throw(_("Please enter your phone number."), title=_("Phone Required"))
	validate_phone_number_with_country_code(mobile_no, label=_("Phone"))

	if mock_billing_enabled():
		return

	payload = {
		"company": company,
		"mobile_no": mobile_no,
		"note": note,
		"current_business_tool": current_business_tool,
		"no_of_employees": no_of_employees,
	}

	try:
		request = post("press.saas.api.site.consulting_request", json=payload)
	except requests.RequestException:
		frappe.throw(_("Could not reach Frappe Cloud. Please try again in a few minutes."))

	if request.status_code != 200:
		frappe.throw(_("Frappe Cloud could not accept your request. Please try again later."))


@frappe.whitelist(methods=["GET", "POST"])
def is_fc_site() -> bool:
	is_system_manager = frappe.get_roles(frappe.session.user).count("System Manager")
	if not is_system_manager:
		return False

	return bool(mock_billing_enabled() or frappe.conf.get("fc_communication_secret"))


# login to frappe cloud dashboard
@frappe.whitelist(methods=["POST"])
def send_verification_code():
	request = post(
		"press.api.developer.saas.send_verification_code",
		json={"domain": get_site_name()},
	)
	if request.status_code == 200:
		return request.json().get("message")
	else:
		frappe.throw(_("Failed to request login to Frappe Cloud"))


@frappe.whitelist(methods=["POST"])
def verify_verification_code(verification_code: str, route: str):
	request = post(
		"press.api.developer.saas.verify_verification_code",
		json={"domain": get_site_name(), "verification_code": verification_code, "route": route},
	)

	if request.status_code == 200:
		return {
			"base_url": get_base_url(),
			"login_token": request.json()["login_token"],
		}
	else:
		frappe.throw(_("Invalid Code. Please try again."))
