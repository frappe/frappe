"""Feedback from a Frappe Cloud trial to Frappe's sales CRM, sent even with telemetry off.

The site proves its team with a team identity token that Central signs, and retries from an
Integration Request outbox until the sales CRM confirms it recorded the feedback.
"""

import json

import requests

import frappe
from frappe import _
from frappe.integrations.frappe_providers.cloud_settings import PilotClient, is_v2_site
from frappe.rate_limiter import rate_limit
from frappe.utils import add_to_date, get_fullname, now_datetime

SALES_CRM_URL = "https://crm.frappe.io"
RECEIVE_METHOD = "crm.api.trial_feedback.receive_trial_feedback"
TOKEN_METHOD = "central/central.api.pilot.get_team_identity_token"
OUTBOX_SERVICE = "Trial Feedback to Frappe"
OUTBOX_HOURS = 24
RETRY_AFTER_MINUTES = 10


def sales_crm_url() -> str:
	"""`trial_feedback_crm_url` in site config points a test site elsewhere."""
	return (frappe.conf.get("trial_feedback_crm_url") or SALES_CRM_URL).rstrip("/")


@frappe.whitelist(methods=["POST"])
@rate_limit(limit=5, seconds=60 * 60)
def submit_trial_feedback(
	app: str,
	reasons: list[str] | None = None,
	note: str | None = None,
	contact_requested: bool = False,
) -> None:
	"""Send an app's trial feedback to Frappe, retried until it lands."""
	frappe.only_for("System Manager")
	if not is_v2_site():
		frappe.throw(_("Only a Frappe Cloud trial can send feedback to Frappe."), frappe.PermissionError)
	if app not in frappe.get_installed_apps():
		frappe.throw(_("{0} is not installed on this site.").format(app), frappe.ValidationError)
	queue_feedback(app, reasons or [], note or "", contact_requested)


def queue_feedback(app: str, reasons: list[str], note: str, contact_requested: bool) -> None:
	"""Save the feedback in the outbox first, so a lost job never loses it, then send it."""
	user = frappe.session.user
	feedback = {
		"submission_id": frappe.generate_hash(length=20),
		"app": app,
		"email": frappe.db.get_value("User", user, "email") or user,
		"full_name": get_fullname(user),
		"reasons": reasons,
		"note": note,
		"contact_requested": bool(contact_requested),
	}
	request = frappe.get_doc(
		{
			"doctype": "Integration Request",
			"integration_request_service": OUTBOX_SERVICE,
			"request_id": feedback["submission_id"],
			"status": "Queued",
			"data": json.dumps(feedback, indent=1),
		}
	).insert(ignore_permissions=True)
	frappe.enqueue(
		"frappe.integrations.frappe_providers.trial_feedback.send_feedback",
		queue="short",
		enqueue_after_commit=True,
		request=request.name,
	)


def send_feedback(request: str) -> None:
	"""Deliver one queued submission. A failure stays Queued for the hourly retry."""
	data = frappe.db.get_value("Integration Request", {"name": request, "status": "Queued"}, "data")
	if data and deliver(json.loads(data)):
		frappe.db.set_value("Integration Request", request, "status", "Completed")


def retry_pending_feedback() -> None:
	"""Resend undelivered feedback, giving up on what is over a day old."""
	if not is_v2_site():
		return
	now = now_datetime()
	pending = frappe.get_all(
		"Integration Request",
		filters={
			"integration_request_service": OUTBOX_SERVICE,
			"status": "Queued",
			"creation": ["<", add_to_date(now, minutes=-RETRY_AFTER_MINUTES)],
		},
		fields=["name", "data", "creation"],
	)
	for request in pending:
		if request.creation < add_to_date(now, hours=-OUTBOX_HOURS):
			frappe.db.set_value("Integration Request", request.name, "status", "Cancelled")
		elif deliver(json.loads(request.data)):
			frappe.db.set_value("Integration Request", request.name, "status", "Completed")


def deliver(feedback: dict) -> bool:
	"""True only when the sales CRM answered 200 with the request it recorded."""
	url = sales_crm_url()
	try:
		client = PilotClient()
		identity = client.post(client.site_path(TOKEN_METHOD), {"audience": url})
		response = requests.post(
			f"{url}/api/method/{RECEIVE_METHOD}",
			json={**feedback, "token": identity["token"]},
			timeout=15,
			allow_redirects=False,
		)
		if response.status_code != 200 or not (response.json().get("message") or {}).get("request"):
			raise ValueError(f"Unexpected answer {response.status_code} from {url}")
		return True
	except Exception:
		frappe.log_error(title="Could not send trial feedback to Frappe")
		return False
