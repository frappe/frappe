import base64
import binascii
import datetime
import hashlib
import hmac
import re
from urllib.parse import unquote_plus, urljoin

from oauthlib.common import Request
from oauthlib.openid import RequestValidator

import frappe
from frappe.auth import validate_sign_in
from frappe.integrations.doctype.oauth_bearer_token.oauth_bearer_token import get_oauth_token_hash
from frappe.integrations.doctype.oauth_client.oauth_client import OAuthClient
from frappe.mcp import access
from frappe.utils.data import add_to_date, cstr, get_system_timezone, get_url, now_datetime

# RFC 6749 §4.1.2 recommends a maximum authorization code lifetime of 10 minutes.
AUTHORIZATION_CODE_EXPIRY_SECONDS = 600


class OAuthWebRequestValidator(RequestValidator):
	# Pre- and post-authorization.
	def validate_client_id(self, client_id, request, *args, **kwargs):
		# Simple validity check, does client exist? Not banned?
		try:
			client = frappe.get_cached_doc("OAuth Client", client_id)
		except frappe.DoesNotExistError:
			frappe.clear_last_message()
			return False

		if client.user_has_allowed_role():
			request.client = client.as_dict()
			return True
		return False

	def is_pkce_required(self, client_id, request):
		return frappe.db.get_value("OAuth Client", client_id, "token_endpoint_auth_method") == "None"

	def validate_redirect_uri(self, client_id, redirect_uri, request, *args, **kwargs):
		# Is the client allowed to use the supplied redirect_uri? i.e. has
		# the client previously registered this EXACT redirect uri.

		redirect_uris = cstr(frappe.get_cached_value("OAuth Client", client_id, "redirect_uris")).split()

		if redirect_uri in redirect_uris:
			return True
		else:
			return False

	def get_default_redirect_uri(self, client_id, request, *args, **kwargs):
		# The redirect used if none has been supplied.
		# Prefer your clients to pre register a redirect uri rather than
		# supplying one on each authorization request.
		return frappe.get_cached_value("OAuth Client", client_id, "default_redirect_uri")

	def validate_scopes(self, client_id, scopes, client, request, *args, **kwargs):
		# Is the client allowed to access the requested scopes?
		allowed_scopes = get_client_scopes(client_id)
		return all(scope in allowed_scopes for scope in scopes)

	def get_default_scopes(self, client_id, request, *args, **kwargs):
		# Scopes a client will authorize for if none are supplied in the
		# authorization request.
		scopes = get_client_scopes(client_id)
		request.scopes = scopes  # Apparently this is possible.
		return scopes

	def validate_response_type(self, client_id, response_type, client, request, *args, **kwargs):
		allowed_response_types = {
			"code": ("code", "code id_token"),
			"token": ("token", "id_token", "id_token token"),
		}

		return response_type in allowed_response_types.get(client.response_type.lower(), ())

	# Post-authorization

	def save_authorization_code(self, client_id, code, request, *args, **kwargs):
		oac = frappe.new_doc("OAuth Authorization Code")
		oac.scopes = get_url_delimiter().join(request.scopes)
		oac.redirect_uri_bound_to_authorization_code = request.redirect_uri
		oac.client = client_id
		oac.user = frappe.session.user
		oac.authorization_code = code["code"]
		oac.expiration_time = add_to_date(
			now_datetime(), seconds=AUTHORIZATION_CODE_EXPIRY_SECONDS, as_datetime=True
		)

		if request.nonce:
			oac.nonce = request.nonce

		if request.code_challenge and request.code_challenge_method:
			oac.code_challenge = request.code_challenge
			oac.code_challenge_method = request.code_challenge_method.lower()

		oac.save(ignore_permissions=True)
		frappe.db.commit()

	def authenticate_client(self, request: Request, *args, **kwargs) -> bool | None:
		try:
			basic_credentials = self.get_basic_auth_credentials(request)
		except ValueError:
			return False
		if basic_credentials and (
			request.client_secret or (request.client_id and basic_credentials[0] != request.client_id)
		):
			return False
		client_name = basic_credentials[0] if basic_credentials else request.client_id
		if not client_name:
			token_field = "refresh_token" if request.refresh_token else "access_token"
			token = request.refresh_token or request.token
			if token:
				client_name = frappe.db.get_value(
					"OAuth Bearer Token",
					{token_field: get_oauth_token_hash(token)},
					"client",
				)
		if not client_name:
			return False

		try:
			client: OAuthClient = frappe.get_cached_doc("OAuth Client", client_name)
		except frappe.DoesNotExistError:
			frappe.clear_last_message()
			return False

		if client.token_endpoint_auth_method == "None":
			if basic_credentials or request.client_secret:
				return False
			request.client_id = client.client_id
			request.client = client.as_dict()
			return True

		if client.token_endpoint_auth_method == "Client Secret Basic":
			if not basic_credentials or basic_credentials[0] != client.client_id:
				return False
			client_secret = basic_credentials[1]
		elif client.token_endpoint_auth_method == "Client Secret Post":
			if basic_credentials or not request.client_id or not request.client_secret:
				return False
			client_secret = request.client_secret
		else:
			return False

		if not client_secret or not hmac.compare_digest(
			client_secret.encode("utf-8"), client.client_secret.encode("utf-8")
		):
			return False

		request.client_id = client.client_id
		request.client = client.as_dict()
		return True

	@staticmethod
	def get_basic_auth_credentials(request: Request) -> tuple[str, str] | None:
		scheme, _, credentials = request.headers.get("Authorization", "").partition(" ")
		if scheme.lower() != "basic":
			return None
		try:
			if not credentials:
				raise ValueError
			client_id, client_secret = base64.b64decode(credentials, validate=True).decode().split(":", 1)
			if any(re.search(r"%(?![0-9a-fA-F]{2})", value) for value in (client_id, client_secret)):
				raise ValueError
			return unquote_plus(client_id, errors="strict"), unquote_plus(client_secret, errors="strict")
		except (binascii.Error, UnicodeDecodeError, ValueError):
			raise ValueError("Malformed Basic credentials") from None

	def authenticate_client_id(self, client_id, request, *args, **kwargs):
		# Unreachable while `client_authentication_required` is oauthlib's default (always True):
		# public clients are authenticated in `authenticate_client` instead. Kept correct because
		# the base class raises NotImplementedError.
		try:
			client = frappe.get_cached_doc("OAuth Client", client_id)
		except frappe.DoesNotExistError:
			frappe.clear_last_message()
			return False

		if not client.is_public_client():
			return False
		request.client = client.as_dict()
		return True

	def get_code_challenge(self, code, request):
		return frappe.db.get_value("OAuth Authorization Code", code, "code_challenge")

	def get_code_challenge_method(self, code, request):
		method = frappe.db.get_value("OAuth Authorization Code", code, "code_challenge_method")
		return "S256" if method == "s256" else method

	def validate_code(self, client_id, code, client, request, *args, **kwargs):
		# Validate the code belongs to the client. Add associated scopes,
		# state and user to request.scopes and request.user.
		# PKCE is validated by oauthlib via get_code_challenge / get_code_challenge_method.

		code_details = frappe.db.get_value(
			"OAuth Authorization Code",
			{"name": code, "client": client_id, "validity": "Valid"},
			("scopes", "user", "expiration_time", "code_challenge"),
			as_dict=True,
		)

		if not code_details:
			return False

		if not code_details.expiration_time or now_datetime() > code_details.expiration_time:
			frappe.db.set_value("OAuth Authorization Code", code, "validity", "Invalid")
			frappe.db.commit()  # nosemgrep: frappe-semgrep-rules.rules.frappe-manual-commit
			return False

		# RFC 9700 §2.1.1: oauthlib ignores code_verifier when no code_challenge was stored.
		if request.code_verifier is not None and not code_details.code_challenge:
			return False

		if not is_sign_in_allowed(code_details.user, client_id):
			return False

		request.scopes = code_details.scopes.split(get_url_delimiter())
		request.user = code_details.user
		return True

	def confirm_redirect_uri(self, client_id, code, redirect_uri, client, *args, **kwargs):
		# The redirect_uri presented at the token endpoint must match the exact
		# redirect_uri the authorization code was issued for (RFC 6749 §4.1.3),
		# not merely be one of the client's registered redirect_uris.
		bound_redirect_uri = frappe.db.get_value(
			"OAuth Authorization Code", code, "redirect_uri_bound_to_authorization_code"
		)
		return bool(bound_redirect_uri) and bound_redirect_uri == redirect_uri

	def validate_grant_type(self, client_id, grant_type, client, request, *args, **kwargs):
		# Clients should only be allowed to use one type of grant.
		# In this case, it must be "authorization_code" or "refresh_token"
		return grant_type in ["authorization_code", "refresh_token"]

	def validate_user(self, username, password, client, request, *args, **kwargs):
		"""Resource Owner Password Credentials Grant is not supported.

		oauthlib's ResourceOwnerPasswordCredentialsGrant handler calls this
		unconditionally regardless of validate_grant_type, so this must
		exist and reject cleanly rather than fall through to the base
		RequestValidator's NotImplementedError.
		"""
		return False

	def save_bearer_token(self, token, request, *args, **kwargs):
		# Remember to associate it with request.scopes, request.user and
		# request.client. The two former will be set when you validate
		# the authorization code. Don't forget to save both the
		# access_token and the refresh_token and set expiration for the
		# access_token to now + expires_in seconds.

		# When this is a refresh_token grant, oauthlib has already issued a fresh
		# access/refresh token pair. Look up the token being rotated so we can both
		# inherit its user and revoke it once the replacement is saved. Other grants
		# (authorization_code, implicit) carry no refresh_token, and their request
		# body may not even be a mapping (e.g. an empty string for implicit).
		try:
			incoming_refresh_token = request.body.get("refresh_token")
		except AttributeError:
			incoming_refresh_token = None

		old_token_name = None
		if incoming_refresh_token:
			old_token_name = frappe.db.get_value(
				"OAuth Bearer Token",
				{
					"refresh_token": get_oauth_token_hash(incoming_refresh_token),
					"client": request.client["name"],
				},
				"name",
			)

		otoken = frappe.new_doc("OAuth Bearer Token")
		otoken.client = request.client["name"]
		if request.user:
			otoken.user = request.user
		elif old_token_name:
			otoken.user = frappe.db.get_value("OAuth Bearer Token", old_token_name, "user")
		else:
			otoken.user = frappe.session.user

		otoken.scopes = get_url_delimiter().join(request.scopes)
		otoken.access_token = token["access_token"]
		otoken.refresh_token = token.get("refresh_token")
		otoken.expires_in = token["expires_in"]
		otoken.save(ignore_permissions=True)

		# Rotate: revoke the token that was refreshed so the old access/refresh
		# pair can no longer be used once a replacement has been issued.
		if old_token_name:
			frappe.db.set_value("OAuth Bearer Token", old_token_name, "status", "Revoked")

		frappe.db.commit()

		return frappe.get_cached_value("OAuth Client", request.client["name"], "default_redirect_uri")

	def invalidate_authorization_code(self, client_id, code, request, *args, **kwargs):
		# Authorization codes are use once, invalidate it when a Bearer token
		# has been acquired.

		frappe.db.set_value("OAuth Authorization Code", code, "validity", "Invalid")
		frappe.db.commit()

	# Protected resource request

	def validate_bearer_token(self, token, scopes, request):
		# Remember to check expiration and scope membership
		otoken = frappe.get_doc("OAuth Bearer Token", {"access_token": get_oauth_token_hash(token)})
		if access.MCP_SCOPE in otoken.scopes.split():
			if frappe.request.path != access.MCP_ENDPOINT:
				return False
			if not frappe.get_cached_doc("OAuth Client", otoken.client).user_has_allowed_role(otoken.user):
				return False
		is_token_valid = (
			now_datetime() < otoken.expiration_time
			and otoken.status != "Revoked"
			and frappe.db.exists("User", {"name": otoken.user, "enabled": 1})
		)
		client_scopes = frappe.get_cached_value("OAuth Client", otoken.client, "scopes").split(
			get_url_delimiter()
		)
		are_scopes_valid = all(scope in client_scopes for scope in scopes)
		if is_token_valid and are_scopes_valid:
			request.user = otoken.user
			request.client_id = otoken.client
			return True
		return False

	# Token refresh request

	def get_original_scopes(self, refresh_token, request, *args, **kwargs):
		# Obtain the token associated with the given refresh_token and
		# return its scopes, these will be passed on to the refreshed
		# access token if the client did not specify a scope during the
		# request.
		obearer_token = frappe.get_doc(
			"OAuth Bearer Token",
			{
				"refresh_token": get_oauth_token_hash(refresh_token),
				"client": request.client["name"],
			},
		)
		return obearer_token.scopes

	def revoke_token(self, token, token_type_hint, request, *args, **kwargs):
		"""Revoke an access or refresh token.

		:param token: The token string.
		:param token_type_hint: access_token or refresh_token.
		:param request: The HTTP Request (oauthlib.common.Request)

		Method is used by:
		- Revocation Endpoint
		"""
		token_fields = ["access_token", "refresh_token"]
		if token_type_hint == "refresh_token":
			token_fields.reverse()

		token_hash = get_oauth_token_hash(token)
		for token_field in token_fields:
			token_name = frappe.db.get_value(
				"OAuth Bearer Token",
				{token_field: token_hash, "client": request.client["name"]},
				"name",
			)
			if token_name:
				frappe.db.set_value("OAuth Bearer Token", token_name, "status", "Revoked")
				break

		frappe.db.commit()

	def validate_refresh_token(self, refresh_token, client, request, *args, **kwargs):
		"""Ensure the Bearer token is valid and authorized access to scopes.

		OBS! The request.user attribute should be set to the resource owner
		associated with this refresh token.

		:param refresh_token: Unicode refresh token
		:param client: Client object set by you, see authenticate_client.
		:param request: The HTTP Request (oauthlib.common.Request)
		:rtype: True or False

		Method is used by:
		- Authorization Code Grant (indirectly by issuing refresh tokens)
		- Resource Owner Password Credentials Grant (also indirectly)
		- Refresh Token Grant
		"""

		if not refresh_token:
			return False

		otoken = frappe.db.get_value(
			"OAuth Bearer Token",
			{"refresh_token": get_oauth_token_hash(refresh_token), "status": "Active"},
			("user", "client"),
			as_dict=True,
		)

		if not otoken or not client or otoken.client != client.client_id:
			return False

		if not is_sign_in_allowed(otoken.user, otoken.client):
			return False

		# Set request.user to the user associated with the refresh token
		request.user = otoken.user
		return True

	# OpenID Connect

	def finalize_id_token(self, id_token, token, token_handler, request):
		import jwt

		# Check whether frappe server URL is set
		id_token_header = {"typ": "jwt", "alg": "HS256"}

		if request.nonce:
			id_token["nonce"] = request.nonce

		userinfo = get_oauth_claims(request.user, request.client.client_id)

		id_token["exp"] = id_token.get("iat") + token.get("expires_in")

		if userinfo.get("iss"):
			id_token["iss"] = userinfo.get("iss")

		if "openid" in request.scopes:
			id_token.update(userinfo)

		id_token_encoded = jwt.encode(
			payload=id_token,
			key=request.client.client_secret,
			algorithm="HS256",
			headers=id_token_header,
		)

		return frappe.safe_decode(id_token_encoded)

	def get_authorization_code_nonce(self, client_id, code, redirect_uri, request):
		if frappe.get_value("OAuth Authorization Code", code, "validity") == "Valid":
			return frappe.get_value("OAuth Authorization Code", code, "nonce")

		return None

	def get_authorization_code_scopes(self, client_id, code, redirect_uri, request):
		scope = frappe.get_value("OAuth Client", client_id, "scopes")
		if not scope:
			scope = []
		else:
			scope = scope.split(get_url_delimiter())

		return scope

	def get_jwt_bearer_token(self, token, token_handler, request):
		now = datetime.datetime.now()

		id_token = dict(
			aud=token.client_id,
			iat=round(now.timestamp()),
			at_hash=calculate_at_hash(token.access_token, hashlib.sha256),
		)
		return self.finalize_id_token(id_token, token, token_handler, request)

	def get_userinfo_claims(self, request):
		return get_oauth_claims(request.user, request.client_id)

	def validate_id_token(self, token, scopes, request):
		status = frappe.db.get_value(
			"OAuth Bearer Token", {"access_token": get_oauth_token_hash(token)}, "status"
		)
		return status == "Active"

	def validate_jwt_bearer_token(self, token, scopes, request):
		status = frappe.db.get_value(
			"OAuth Bearer Token", {"access_token": get_oauth_token_hash(token)}, "status"
		)
		return status == "Active"

	def validate_silent_authorization(self, request):
		"""Ensure the logged in user has authorized silent OpenID authorization.

		Silent OpenID authorization allows access tokens and id tokens to be
		granted to clients without any user prompt or interaction.

		:param request: The HTTP Request (oauthlib.common.Request)
		:rtype: True or False

		Method is used by:
		- OpenIDConnectAuthCode
		- OpenIDConnectImplicit
		- OpenIDConnectHybrid
		"""
		if request.prompt == "login":
			return False
		else:
			return True

	def validate_silent_login(self, request):
		"""Ensure session user has authorized silent OpenID login.

		If no user is logged in or has not authorized silent login, this
		method should return False.

		If the user is logged in but associated with multiple accounts and
		not selected which one to link to the token then this method should
		raise an oauthlib.oauth2.AccountSelectionRequired error.

		:param request: The HTTP Request (oauthlib.common.Request)
		:rtype: True or False

		Method is used by:
		- OpenIDConnectAuthCode
		- OpenIDConnectImplicit
		- OpenIDConnectHybrid
		"""
		if frappe.session.user == "Guest" or request.prompt.lower() == "login":
			return False
		else:
			return True

	def validate_user_match(self, id_token_hint, scopes, claims, request):
		"""Ensure client supplied user id hint matches session user.

		If the sub claim or id_token_hint is supplied then the session
		user must match the given ID.

		:param id_token_hint: User identifier string.
		:param scopes: List of OAuth 2 scopes and OpenID claims (strings).
		:param claims: OpenID Connect claims dict.
		:param request: The HTTP Request (oauthlib.common.Request)
		:rtype: True or False

		Method is used by:
		- OpenIDConnectAuthCode
		- OpenIDConnectImplicit
		- OpenIDConnectHybrid
		"""
		import jwt

		if id_token_hint:
			try:
				payload = jwt.decode(
					id_token_hint,
					algorithms=["HS256"],
					options={
						"verify_signature": False,
						"verify_aud": False,
					},
				)
				client_id, client_secret = frappe.get_value(
					"OAuth Client",
					payload.get("aud"),
					["client_id", "client_secret"],
				)

				if payload.get("sub") and client_id and client_secret:
					verified_payload = jwt.decode(
						id_token_hint,
						key=client_secret,
						audience=client_id,
						algorithms=["HS256"],
						options={
							"verify_exp": False,
						},
					)

					if verified_payload:
						claims = get_oauth_claims(frappe.session.user, client_id)
						return verified_payload.get("sub") == claims.get("sub")

			except frappe.DoesNotExistError:
				frappe.clear_last_message()
				return False
			except Exception:
				return False

		elif frappe.session.user != "Guest":
			return True

		return False


def calculate_at_hash(access_token, hash_alg):
	"""Helper method for calculating an access token
	hash, as described in http://openid.net/specs/openid-connect-core-1_0.html#CodeIDToken
	Its value is the base64url encoding of the left-most half of the hash of the octets
	of the ASCII representation of the access_token value, where the hash algorithm
	used is the hash algorithm used in the alg Header Parameter of the ID Token's JOSE
	Header. For instance, if the alg is RS256, hash the access_token value with SHA-256,
	then take the left-most 128 bits and base64url encode them. The at_hash value is a
	case sensitive string.
	Args:
	access_token (str): An access token string.
	hash_alg (callable): A callable returning a hash object, e.g. hashlib.sha256
	"""
	hash_digest = hash_alg(access_token.encode("utf-8")).digest()
	cut_at = int(len(hash_digest) / 2)
	truncated = hash_digest[:cut_at]
	from jwt.utils import base64url_encode

	at_hash = base64url_encode(truncated)
	return at_hash.decode("utf-8")


def delete_oauth2_data():
	frappe.db.delete("OAuth Authorization Code", {"validity": "Invalid"})
	frappe.db.delete(
		"OAuth Authorization Code", {"validity": "Valid", "expiration_time": ("<", now_datetime())}
	)
	frappe.db.delete("OAuth Bearer Token", {"status": "Revoked"})


def get_client_scopes(client_id):
	scopes_string = frappe.get_cached_value("OAuth Client", client_id, "scopes")
	return scopes_string.split()


def is_sign_in_allowed(user: str, client: str) -> bool:
	"""Whether apps allow `client` to receive a code or token for `user`.

	The reason for a refusal is dropped, so that it does not reach the client.
	"""
	try:
		validate_sign_in(user, client)
	except Exception as error:
		frappe.clear_messages()
		if isinstance(error, frappe.ValidationError | frappe.AuthenticationError | frappe.PermissionError):
			return False
		raise
	return True


def get_oauth_claims(user: str, client: str) -> frappe._dict:
	"""The facts about `user` that the OAuth client `client` receives.

	Each app in the `get_oauth_claims` hook gets the claims so far and returns the ones to send instead.
	The issuer stays the one from this site's discovery document.
	"""
	claims = get_userinfo(frappe.get_doc("User", user))
	issuer = claims.iss
	for method in frappe.get_hooks("get_oauth_claims"):
		claims = frappe.get_attr(method)(user=user, client=client, claims=claims)
	return frappe._dict(claims, iss=issuer)


def get_userinfo(user):
	picture = None
	frappe_server_url = get_server_url()
	valid_url_schemes = ("http", "https", "ftp", "ftps")

	if user.user_image:
		if frappe.utils.validate_url(user.user_image, valid_schemes=valid_url_schemes):
			picture = user.user_image
		else:
			picture = urljoin(frappe_server_url, user.user_image)

	return frappe._dict(
		{
			"sub": frappe.db.get_value(
				"User Social Login",
				{"parent": user.name, "provider": "frappe"},
				"userid",
			),
			"name": " ".join(filter(None, [user.first_name, user.last_name])),
			"given_name": user.first_name,
			"family_name": user.last_name,
			"email": user.email,
			"email_verified": True,
			"picture": picture,
			"roles": frappe.get_roles(user.name),
			"iss": frappe_server_url,
		}
	)


def get_url_delimiter(separator_character=" "):
	return separator_character


def generate_json_error_response(e):
	if not e:
		e = frappe._dict({})

	frappe.local.response = frappe._dict(
		{
			"description": getattr(e, "description", "Internal Server Error"),
			"status_code": getattr(e, "status_code", 500),
			"error": getattr(e, "error", "internal_server_error"),
		}
	)
	frappe.local.response["http_status_code"] = getattr(e, "status_code", 500)
	return


def get_server_url():
	return frappe.get_value("Social Login Key", "frappe", "base_url") or get_url()
