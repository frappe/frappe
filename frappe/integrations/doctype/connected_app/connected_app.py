# Copyright (c) 2019, Frappe Technologies and contributors
# License: MIT. See LICENSE

import os
from datetime import datetime
from urllib.parse import urlencode, urljoin

import requests
from oauthlib.oauth2 import BackendApplicationClient, WebApplicationClient
from requests_oauthlib import OAuth2Session

import frappe
from frappe import _
from frappe.integrations.frappe_providers.email_oauth import FRAPPE_CLOUD_RELAY, relay_refresh
from frappe.integrations.utils import make_get_request
from frappe.model.document import Document
from frappe.utils.synchronization import filelock
from frappe.www.login import sanitize_redirect

if any((os.getenv("CI"), frappe.conf.developer_mode, frappe.conf.allow_tests)):
	# Disable mandatory TLS in developer mode and tests
	os.environ["OAUTHLIB_INSECURE_TRANSPORT"] = "1"

os.environ["OAUTHLIB_RELAX_TOKEN_SCOPE"] = "1"

CODE_VERIFIER_TTL = 10 * 60


class ConnectedApp(Document):
	_DOCTYPE_NAME = "Connected App"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.integrations.doctype.oauth_scope.oauth_scope import OAuthScope
		from frappe.integrations.doctype.query_parameters.query_parameters import QueryParameters
		from frappe.types import DF

		authorization_uri: DF.SmallText | None
		client_id: DF.Data | None
		client_secret: DF.Password | None
		introspection_uri: DF.Data | None
		openid_configuration: DF.Data | None
		provider_name: DF.Data
		query_parameters: DF.Table[QueryParameters]
		redirect_uri: DF.Data | None
		revocation_uri: DF.Data | None
		scopes: DF.Table[OAuthScope]
		token_uri: DF.Data | None
		use_pkce: DF.Check
		userinfo_uri: DF.Data | None
	# end: auto-generated types

	"""Connect to a remote oAuth Server. Retrieve and store user's access token
	in a Token Cache.
	"""

	@frappe.whitelist(methods=["GET", "POST"])
	def get_openid_configuration(self):
		self.check_permission("write")
		if not self.openid_configuration:
			frappe.throw(_("Please enter OpenID Configuration URL"))
		return make_get_request(self.openid_configuration)

	def validate(self):
		base_url = frappe.utils.get_url()
		callback_path = (
			"/api/method/frappe.integrations.doctype.connected_app.connected_app.callback/" + self.name
		)
		self.redirect_uri = urljoin(base_url, callback_path)

		if not self.is_new() and not self.client_id:
			frappe.throw(
				_("{0} is required").format(frappe.bold(_(self.meta.get_label("client_id")))),
				frappe.MandatoryError,
			)

	def get_oauth2_session(self, user=None, init=False):
		"""Return an auto-refreshing OAuth2 session which is an extension of a requests.Session()"""
		token = None
		token_updater = None
		auto_refresh_kwargs = None

		if not init:
			user = user or frappe.session.user
			token_cache = self.get_user_token(user)
			token = token_cache.get_json()
			token_updater = token_cache.update_data
			auto_refresh_kwargs = {"client_id": self.client_id}
			client_secret = self.get_password("client_secret")
			if client_secret:
				auto_refresh_kwargs["client_secret"] = client_secret

		return OAuth2Session(
			client_id=self.client_id,
			token=token,
			token_updater=token_updater,
			auto_refresh_url=self.token_uri,
			auto_refresh_kwargs=auto_refresh_kwargs,
			redirect_uri=self.redirect_uri,
			scope=self.get_scopes(),
		)

	@frappe.whitelist(methods=["POST"])
	def initiate_web_application_flow(self, user: str | None = None, success_uri: str | None = None):
		"""Return an authorization URL for the user. Save state in Token Cache."""
		user = user or frappe.session.user
		if user != frappe.session.user:
			self.check_permission("write")
		success_uri = sanitize_redirect(success_uri) if getattr(frappe.local, "request", None) else None

		oauth = self.get_oauth2_session(user, init=True)
		query_params = self.get_query_params()
		if self.use_pkce:
			client = WebApplicationClient(self.client_id)
			code_verifier = client.create_code_verifier(64)
			query_params["code_challenge"] = client.create_code_challenge(code_verifier, "S256")
			query_params["code_challenge_method"] = "S256"

		authorization_url, state = oauth.authorization_url(self.authorization_uri, **query_params)
		if self.use_pkce:
			frappe.cache.set_value(
				f"pkce_verifier:{self.name}:{state}",
				code_verifier,
				user=user,
				expires_in_sec=CODE_VERIFIER_TTL,
			)

		token_cache = self.get_token_cache(user)

		if not token_cache:
			token_cache = frappe.new_doc("Token Cache")
			token_cache.user = user
			token_cache.connected_app = self.name

		token_cache.success_uri = success_uri
		token_cache.state = state
		token_cache.save(ignore_permissions=True)
		frappe.db.commit()

		return authorization_url

	def get_user_token(self, user=None, success_uri=None):
		"""Return an existing user token or initiate a Web Application Flow."""
		user = user or frappe.session.user
		token_cache = self.get_token_cache(user)

		if token_cache:
			return token_cache

		redirect = self.initiate_web_application_flow(user, success_uri)
		frappe.local.response["type"] = "redirect"
		frappe.local.response["location"] = redirect
		return redirect

	def get_token_cache(self, user):
		token_cache = None
		token_cache_name = self.name + "-" + user

		if frappe.db.exists("Token Cache", token_cache_name):
			token_cache = frappe.get_doc("Token Cache", token_cache_name)

		return token_cache

	def get_scopes(self):
		return [row.scope for row in self.scopes]

	def get_query_params(self):
		return {param.key: param.value for param in self.query_parameters}

	def get_active_token(self, user=None, raise_exception=False):
		user = user or frappe.session.user
		token_cache = self.get_token_cache(user)
		if token_cache and token_cache.is_expired():
			try:
				with filelock(f"token_cache_{token_cache.name}"):
					# Another worker may have refreshed while we waited for the lock.
					token_cache.reload()
					if not token_cache.is_expired():
						return token_cache

					if (self.token_uri or "").startswith(FRAPPE_CLOUD_RELAY):
						token = relay_refresh(self, token_cache)
					else:
						oauth_session = self.get_oauth2_session(user)
						token = oauth_session.refresh_token(
							body=f"redirect_uri={self.redirect_uri}",
							token_url=self.token_uri,
						)
					token_cache.update_data(token)
			except Exception as e:
				self.log_error("Token Refresh Error")
				# Central passes on the provider's error code as the message
				code = getattr(e, "error", None) or str(e)
				if code == "invalid_grant":
					# in a job, so neither the caller's rollback nor another worker's row lock gets in the way
					frappe.enqueue(  # not after commit: a rolled-back caller would drop the job  # nosemgrep
						"frappe.integrations.doctype.connected_app.connected_app.delete_token_cache",
						job_id=f"delete_token_cache:{token_cache.name}",
						deduplicate=True,
						name=token_cache.name,
						modified=token_cache.modified,
					)
				if raise_exception:
					unavailable = code in ("temporarily_unavailable", "server_error") or isinstance(
						e, requests.ConnectionError | requests.Timeout
					)
					message = {
						"invalid_grant": _(
							"Your sign-in has expired or was revoked. Please authorize again."
						),
						"invalid_client": _("The Connected App's client ID or client secret is wrong."),
						"unauthorized_client": _("The Connected App is not allowed to refresh sign-ins."),
						"invalid_scope": _(
							"The Connected App asks for a permission the provider does not allow."
						),
					}.get(code)
					frappe.throw(
						_("The sign-in service is temporarily unavailable.")
						if unavailable
						else message or _("Could not refresh the sign-in: {0}").format(code),
						title=_("Sign-in Failed"),
					)
				return None

		return token_cache

	def get_backend_app_token(self, include_client_id=None):
		"""Get an Access Token for the Cloud-Registered Service Principal"""
		# There is no User assigned to the app, so we give it an empty string,
		# otherwise it will assign the logged in user.
		token_cache = self.get_token_cache("")
		if token_cache is None:
			token_cache = frappe.new_doc("Token Cache")
			token_cache.connected_app = self.name
		elif not token_cache.is_expired():
			return token_cache

		# Get a new Access token for the App
		client = BackendApplicationClient(client_id=self.client_id, scope=self.get_scopes())
		oauth_session = OAuth2Session(client=client)

		token = oauth_session.fetch_token(
			self.token_uri,
			client_secret=self.get_password("client_secret"),
			include_client_id=include_client_id,
		)

		token_cache.update_data(token)
		token_cache.save(ignore_permissions=True)
		frappe.db.commit()

		return token_cache


# OAuth providers must be able to return here before authentication; guests are redirected
# to login below, and authenticated callbacks must match the stored OAuth state.
@frappe.whitelist(methods=["GET"], allow_guest=True, rate_limit=None)  # nosemgrep: guest-whitelisted-method
def callback(code: str | None = None, state: str | None = None):
	"""Handle client's code.

	Called during the oauthorization flow by the remote oAuth2 server to
	transmit a code that can be used by the local server to obtain an access
	token.
	"""

	if frappe.session.user == "Guest":
		frappe.local.response["type"] = "redirect"
		frappe.local.response["location"] = "/login?" + urlencode({"redirect-to": frappe.request.url})
		return

	path = frappe.request.path[1:].split("/")
	if len(path) != 4 or not path[3]:
		frappe.throw(_("Invalid Parameters."))

	connected_app = frappe.get_doc("Connected App", path[3])
	token_cache = frappe.get_doc("Token Cache", connected_app.name + "-" + frappe.session.user)

	if not state or state != token_cache.state:
		frappe.throw(_("Invalid token state! Check if the token has been created by the OAuth user."))

	oauth_session = connected_app.get_oauth2_session(init=True)
	query_params = connected_app.get_query_params()
	verifier_key = f"pkce_verifier:{connected_app.name}:{state}"
	if code_verifier := frappe.cache.get_value(verifier_key, user=frappe.session.user):
		frappe.cache.delete_value(verifier_key, user=frappe.session.user)
		query_params["code_verifier"] = code_verifier
	elif connected_app.use_pkce:
		frappe.throw(_("This sign-in has expired. Please connect again."))

	client_secret = connected_app.get_password("client_secret")
	if frappe.db.db_type == "sqlite":
		# The token endpoint can write through another connection. End this read-only
		# snapshot first so saving the returned token starts from the latest database state.
		frappe.db.rollback()
	token = oauth_session.fetch_token(
		connected_app.token_uri,
		code=code,
		client_secret=client_secret,
		include_client_id=True,
		**query_params,
	)
	token_cache.update_data(token)

	frappe.local.response["type"] = "redirect"
	frappe.local.response["location"] = token_cache.get("success_uri") or connected_app.get_url()


def delete_token_cache(name: str, modified: datetime) -> None:
	# a reconnect may have saved a new token under the same name since
	if frappe.db.get_value("Token Cache", {"name": name, "modified": modified}, for_update=True):
		frappe.delete_doc("Token Cache", name, ignore_permissions=True)


@frappe.whitelist(methods=["GET", "POST"])
def has_token(connected_app: str, connected_user: str | None = None):
	connected_user = connected_user or frappe.session.user
	if connected_user != frappe.session.user and not frappe.get_list(
		"Email Account", filters={"connected_app": connected_app, "connected_user": connected_user}, limit=1
	):
		frappe.throw(_("Not permitted"), frappe.PermissionError)
	app = frappe.get_doc("Connected App", connected_app)
	token_cache = app.get_token_cache(connected_user)
	return bool(token_cache and token_cache.get_password("access_token", False))
