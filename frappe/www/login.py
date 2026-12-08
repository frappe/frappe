# Copyright (c) 2015, Frappe Technologies Pvt. Ltd. and Contributors
# License: MIT. See LICENSE


from urllib.parse import urlencode, urljoin, urlparse

import frappe
import frappe.utils
from frappe import _
from frappe.apps import get_default_path
from frappe.auth import LoginManager, get_login_attempt_tracker
from frappe.core.doctype.navbar_settings.navbar_settings import get_app_logo
from frappe.rate_limiter import rate_limit
from frappe.twofactor import (
	LOGIN_LINK_2FA_COOKIE,
	get_login_link_verification,
	get_verification_method,
	should_run_2fa,
	start_2fa,
)
from frappe.utils import cint, get_request_host, get_url
from frappe.utils.data import escape_html
from frappe.utils.html_utils import get_icon_html
from frappe.utils.jinja import guess_is_path
from frappe.utils.oauth import get_oauth2_authorize_url, get_oauth_keys, redirect_post_login
from frappe.utils.password import get_decrypted_password
from frappe.website.utils import get_home_page

no_cache = True


def get_context(context):
	from frappe.integrations.frappe_providers.frappecloud_billing import get_site_login_url
	from frappe.utils.frappecloud import on_frappecloud

	redirect_to = frappe.local.request.args.get("redirect-to")
	redirect_to = sanitize_redirect(redirect_to)

	if frappe.session.user != "Guest":
		if not redirect_to:
			if frappe.session.data.user_type == "Website User":
				redirect_to = get_default_path() or get_home_page()
			else:
				redirect_to = get_default_path() or "/desk"

		if redirect_to != "login":
			frappe.local.flags.redirect_location = redirect_to
			raise frappe.Redirect

	context.no_header = True
	context.for_test = "login.html"
	context["title"] = "Login"
	context["hide_login"] = True  # dont show login link on login page again.
	context["provider_logins"] = []
	context["disable_signup"] = cint(frappe.get_website_settings("disable_signup"))
	context["show_footer_on_login"] = cint(frappe.get_website_settings("show_footer_on_login"))
	context["disable_user_pass_login"] = cint(frappe.get_system_settings("disable_user_pass_login"))
	context["logo"] = get_app_logo()
	context["app_name"] = (
		frappe.get_website_settings("app_name") or frappe.get_system_settings("app_name") or _("Frappe")
	)

	signup_form_template = frappe.get_hooks("signup_form_template")
	if signup_form_template and len(signup_form_template):
		path = signup_form_template[-1]
		if not guess_is_path(path):
			path = frappe.get_attr(signup_form_template[-1])()
	else:
		path = "frappe/templates/signup.html"

	if path:
		context["signup_form_template"] = frappe.get_template(path).render()

	providers = frappe.get_all(
		"Social Login Key",
		filters={"enable_social_login": 1},
		fields=["name", "client_id", "base_url", "provider_name", "icon"],
		order_by="name",
	)

	for provider in providers:
		client_secret = get_decrypted_password(
			"Social Login Key", provider.name, "client_secret", raise_exception=False
		)
		if not client_secret:
			continue

		icon = None
		if provider.icon:
			if provider.provider_name == "Custom":
				icon = get_icon_html(provider.icon, small=True)
			else:
				icon = f"<img src={escape_html(provider.icon)!r} alt={escape_html(provider.provider_name)!r}>"

		if provider.client_id and provider.base_url and get_oauth_keys(provider.name):
			context.provider_logins.append(
				{
					"name": provider.name,
					"provider_name": provider.provider_name,
					"auth_url": get_oauth2_authorize_url(provider.name, redirect_to),
					"icon": icon,
				}
			)
			context["social_login"] = True

	if cint(frappe.db.get_value("LDAP Settings", "LDAP Settings", "enabled")):
		from frappe.integrations.doctype.ldap_settings.ldap_settings import LDAPSettings

		context["ldap_settings"] = LDAPSettings.get_ldap_client_settings()

	login_label = [_("Email")]

	if frappe.utils.cint(frappe.get_system_settings("allow_login_using_mobile_number")):
		login_label.append(_("Mobile"))

	if frappe.utils.cint(frappe.get_system_settings("allow_login_using_user_name")):
		login_label.append(_("Username"))

	context["login_label"] = " / ".join(login_label)

	context["login_with_email_link"] = frappe.get_system_settings("login_with_email_link")
	context["login_link_verification"] = get_login_link_verification(
		frappe.request.cookies.get(LOGIN_LINK_2FA_COOKIE)
	)

	return context


@frappe.whitelist(allow_guest=True)
def login_via_token(login_token: str):
	sid = frappe.cache.get_value(f"login_token:{login_token}", expires=True)
	if not sid:
		frappe.respond_as_web_page(_("Invalid Request"), _("Invalid Login Token"), http_status_code=417)
		return

	frappe.local.form_dict.sid = sid
	frappe.local.login_manager = LoginManager()

	redirect_post_login(
		desk_user=frappe.db.get_value("User", frappe.session.user, "user_type") == "System User"
	)


def get_login_with_email_link_ratelimit() -> int:
	return frappe.get_system_settings("rate_limit_email_link_login") or 5


@frappe.whitelist(allow_guest=True, methods=["POST"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=get_login_with_email_link_ratelimit, seconds=60 * 60)
def send_login_link(email: str, redirect_to: str | None = None):
	if not frappe.get_system_settings("login_with_email_link"):
		return

	frappe.enqueue(
		_send_login_link,
		queue="short",
		email=email,
		lang=frappe.local.lang,
		redirect_to=site_redirect(redirect_to),
	)


def site_redirect(redirect_to: str | None) -> str | None:
	"""`redirect_to` on this site's own URL. Anyone can ask for a link to someone else's email, so the
	asking request's host is not trusted."""
	redirect_to = sanitize_redirect(redirect_to)
	if not redirect_to:
		return redirect_to
	path = urlparse(redirect_to)._replace(scheme="", netloc="").geturl()
	return get_url(path, allow_header_override=False)


def _send_login_link(email: str, lang: str, redirect_to: str | None = None):
	frappe.local.lang = lang

	try:
		expiry = frappe.get_system_settings("login_with_email_link_expiry") or 10
		link = _generate_temporary_login_link(email, expiry, redirect_to)

		app_name = (
			frappe.get_website_settings("app_name") or frappe.get_system_settings("app_name") or _("Frappe")
		)

		subject = _("Login To {0}").format(app_name)

		frappe.sendmail(
			subject=subject,
			recipients=email,
			template="login_with_email_link",
			args={"link": link, "minutes": expiry, "app_name": app_name},
			with_container=True,
			wrapper="templates/emails/auth_email.html",
			now=True,
		)
	except frappe.DoesNotExistError:
		frappe.clear_messages()
	except frappe.OutgoingEmailError:
		frappe.clear_messages()
		frappe.log_error(title="Login link email could not be sent", message=frappe.get_traceback())
	except Exception:
		frappe.clear_messages()
		frappe.log_error(title="Login link generation failed unexpectedly", message=frappe.get_traceback())


def _generate_temporary_login_link(email: str, expiry: int, redirect_to: str | None = None):
	assert isinstance(email, str)

	if not frappe.db.exists("User", {"name": email, "enabled": 1}):
		frappe.throw(_("No active user found with email address {0}").format(email), frappe.DoesNotExistError)
	key = frappe.generate_hash()
	frappe.cache.set_value(f"one_time_login_key:{key}", email, expires_in_sec=expiry * 60)
	if redirect_to:
		frappe.cache.set_value(f"one_time_login_redirect:{key}", redirect_to, expires_in_sec=expiry * 60)

	return get_url(f"/api/method/frappe.www.login.login_via_key?key={key}", allow_header_override=False)


@frappe.whitelist(allow_guest=True, methods=["GET"])  # nosemgrep: guest-whitelisted-method
@rate_limit(limit=get_login_with_email_link_ratelimit, seconds=60 * 60)
def login_via_key(key: str):
	cache_key = f"one_time_login_key:{key}"
	user = frappe.cache.get_value(cache_key)
	redirect_key = f"one_time_login_redirect:{key}"
	redirect_to = frappe.cache.get_value(redirect_key)

	if user:
		frappe.cache.delete_value([cache_key, redirect_key])
		if should_run_2fa(user) and get_verification_method() != "Email":
			redirect_to_2fa(user, redirect_to)
			return

		frappe.local.login_manager.login_as(user)

		redirect_post_login(
			desk_user=frappe.db.get_value("User", frappe.session.user, "user_type") == "System User",
			redirect_to=redirect_to,
		)
	else:
		frappe.respond_as_web_page(
			_("Not Permitted"),
			_("The link you trying to login is invalid or expired."),
			http_status_code=403,
			indicator_color="red",
		)


def redirect_to_2fa(user: str, redirect_to: str | None):
	try:
		get_login_attempt_tracker(user)
	except frappe.SecurityException as e:
		frappe.clear_messages()
		frappe.respond_as_web_page(_("Account Locked"), str(e), http_status_code=429, indicator_color="red")
		return

	tmp_id, _verification, expiry = start_2fa(user, from_login_link=True)
	# A GET request is rolled back; keep the new OTP secret and the queued code email.
	frappe.local.flags.commit = True
	frappe.local.cookie_manager.set_cookie(
		LOGIN_LINK_2FA_COOKIE,
		tmp_id,
		max_age=expiry,
		httponly=True,
		samesite="Lax",
	)
	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = "/login" + (
		f"?{urlencode({'redirect-to': redirect_to})}" if redirect_to else ""
	)


def sanitize_redirect(redirect: str | None) -> str | None:
	"""Only allow redirect on same domain.

	Allowed redirects:
	- Same host e.g. https://frappe.localhost/path
	- Just path e.g. /app gets converted to https://frappe.localhost/app
	"""
	if not redirect:
		return redirect

	parsed_redirect = urlparse(redirect)

	request_host = get_request_host(frappe.local.request)
	output_parsed_url = parsed_redirect._replace(netloc=request_host, scheme=frappe.local.request.scheme)
	if parsed_redirect.netloc:
		if request_host != parsed_redirect.netloc:
			output_parsed_url = output_parsed_url._replace(path="/desk")
		else:
			output_parsed_url = output_parsed_url._replace(path=parsed_redirect.path)

	return output_parsed_url.geturl()
