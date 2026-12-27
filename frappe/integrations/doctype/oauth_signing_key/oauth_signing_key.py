# Copyright (c) 2026, Frappe Technologies and contributors
# For license information, please see license.txt

import hashlib
import json

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

import frappe
from frappe.model.document import Document
from frappe.utils.password import decrypt, encrypt

ALGORITHM = "ES256"
# The private keys. They are not in a Password field, because backups leave this table out.
PRIVATE_KEY_TABLE = "__OAuthSigningKey"


class OAuthSigningKey(Document):
	_DOCTYPE_NAME = "OAuth Signing Key"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		algorithm: DF.Data | None
		public_key: DF.Code | None
	# end: auto-generated types

	def before_insert(self):
		"""Always generate the key pair here, so that nobody can publish a key of their own."""
		private_key = ec.generate_private_key(ec.SECP256R1())
		public_key = get_jwk(private_key.public_key())
		self.algorithm = ALGORITHM
		self.public_key = frappe.as_json(public_key)
		save_private_key(public_key["kid"], private_key)

	def autoname(self):
		self.name = json.loads(self.public_key)["kid"]

	def on_trash(self):
		frappe.db.delete(PRIVATE_KEY_TABLE, {"name": self.name})


def get_jwk(public_key: ec.EllipticCurvePublicKey) -> dict[str, str]:
	from jwt.algorithms import ECAlgorithm
	from jwt.utils import base64url_encode

	jwk = ECAlgorithm.to_jwk(public_key, as_dict=True)
	# RFC 7638: the thumbprint covers only the required members, sorted and without whitespace
	required = json.dumps({key: jwk[key] for key in ("crv", "kty", "x", "y")}, separators=(",", ":"))
	kid = base64url_encode(hashlib.sha256(required.encode()).digest()).decode()
	return {**jwk, "kid": kid, "use": "sig", "alg": ALGORITHM}


def save_private_key(kid: str, private_key: ec.EllipticCurvePrivateKey) -> None:
	pem = private_key.private_bytes(
		serialization.Encoding.PEM,
		serialization.PrivateFormat.PKCS8,
		serialization.NoEncryption(),
	)
	# Only the newest key signs. Deleting by name keeps two first sign-ins from deadlocking.
	if older_keys := frappe.qb.from_(PRIVATE_KEY_TABLE).select("name").run(pluck=True):
		frappe.db.delete(PRIVATE_KEY_TABLE, {"name": ("in", older_keys)})
	frappe.qb.into(PRIVATE_KEY_TABLE).columns("name", "private_key").insert(kid, encrypt(pem.decode())).run()


def get_private_key(kid: str) -> str | None:
	"""Return the private key as PEM, or None if this site does not have it or cannot decrypt it."""
	encrypted = frappe.db.get_value(PRIVATE_KEY_TABLE, {"name": kid}, "private_key", order_by=None)
	if not encrypted:
		return None
	try:
		return decrypt(encrypted)
	except frappe.ValidationError:
		frappe.clear_last_message()
		return None


def get_or_create_signing_key() -> tuple[str, str]:
	"""Return the ID and the private key that sign ID tokens.

	Makes a new key when the site has none it can use, such as after a restore.
	"""
	kid = frappe.db.get_value("OAuth Signing Key", {}, "name", order_by="creation desc, name desc")
	private_key = kid and get_private_key(kid)
	if not private_key:
		kid = frappe.new_doc("OAuth Signing Key").insert(ignore_permissions=True).name
		private_key = get_private_key(kid)
	return kid, private_key


def sign(payload: dict, headers: dict[str, str]) -> str:
	import jwt

	kid, private_key = get_or_create_signing_key()
	return jwt.encode(payload, private_key, algorithm=ALGORITHM, headers={**headers, "kid": kid})


def get_public_keys() -> list[dict[str, str]]:
	keys = frappe.get_all("OAuth Signing Key", pluck="public_key", order_by="creation desc, name desc")
	return [json.loads(key) for key in keys]


def get_public_key(kid: str):
	from jwt import PyJWK

	return PyJWK.from_json(frappe.db.get_value("OAuth Signing Key", kid, "public_key"))
