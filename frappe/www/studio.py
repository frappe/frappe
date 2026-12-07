import frappe
from frappe.studio.build import get_editor_assets
from frappe.studio.doctype.studio_app.studio_app import get_vite_dev_server_port
from frappe.utils import cint

no_cache = 1


def get_context(context):
	csrf_token = frappe.sessions.get_csrf_token()
	frappe.db.commit()  # nosemgrep
	context.csrf_token = csrf_token
	context.site_url = get_site_url()
	context.site_name = frappe.local.site
	context.socketio_port = cint(frappe.conf.socketio_port)
	context.is_developer_mode = cint(frappe.conf.developer_mode)
	context.vite_dev_server_port = get_vite_dev_server_port() if context.is_developer_mode else 0
	context.assets = get_editor_assets("index.html")


@frappe.whitelist(methods=["POST"], allow_guest=True, rate_limit=None)  # nosemgrep: guest-whitelisted-method
def get_context_for_dev():
	if not frappe.conf.developer_mode:
		frappe.throw(frappe._("This method is only meant for developer mode"))
	return frappe._dict(
		{
			"site_url": get_site_url(),
			"site_name": frappe.local.site,
			"socketio_port": cint(frappe.conf.socketio_port),
			"is_developer_mode": cint(frappe.conf.developer_mode),
		}
	)


def get_site_url() -> str:
	return frappe.utils.get_site_url(frappe.local.site)
