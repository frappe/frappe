# Copyright (c) 2015, Frappe Technologies and contributors
# License: MIT. See LICENSE

import frappe
from frappe.model.document import Document
<<<<<<< HEAD
=======
from frappe.query_builder import Interval
from frappe.query_builder.functions import Now
from frappe.utils.data import add_to_date, sha256_hash


def get_oauth_token_hash(token: str | bytes | None) -> str | None:
	if token is None:
		return None
	return sha256_hash(token)
>>>>>>> ca7d104 (fix(oauth): hash bearer tokens at rest)


class OAuthBearerToken(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		access_token: DF.Data | None
		client: DF.Link | None
		expiration_time: DF.Datetime | None
		expires_in: DF.Int
		refresh_token: DF.Data | None
		scopes: DF.Text | None
		status: DF.Literal["Active", "Revoked"]
		user: DF.Link | None

<<<<<<< HEAD
	# end: auto-generated types
=======
	def before_insert(self):
		if self.access_token:
			self.access_token = get_oauth_token_hash(self.access_token)
		if self.refresh_token:
			self.refresh_token = get_oauth_token_hash(self.refresh_token)

>>>>>>> ca7d104 (fix(oauth): hash bearer tokens at rest)
	def validate(self):
		if not self.expiration_time:
			self.expiration_time = frappe.utils.datetime.datetime.strptime(
				self.creation, "%Y-%m-%d %H:%M:%S.%f"
			) + frappe.utils.datetime.timedelta(seconds=self.expires_in)
