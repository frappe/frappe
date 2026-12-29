import frappe
from frappe.model.naming import make_autoname
from frappe.utils import is_sha256_hash, sha256_hash

BATCH_SIZE = 1000


def hash_token(token: str | None) -> str | None:
	if not token:
		return None
	if is_sha256_hash(token):
		return token
	return sha256_hash(token)


def execute():
	frappe.db.auto_commit_on_many_writes = True
	try:
		hash_existing_tokens()
		delete_duplicate_refresh_tokens()
	finally:
		frappe.db.auto_commit_on_many_writes = False


def hash_existing_tokens():
	token_table = frappe.qb.DocType("OAuth Bearer Token")
	# Renaming changes the sort order, so paginating by offset could skip rows
	names = frappe.get_all("OAuth Bearer Token", pluck="name")
	is_refresh_token_unique = frappe.get_meta("OAuth Bearer Token").get_field("refresh_token").unique
	for start in range(0, len(names), BATCH_SIZE):
		tokens = frappe.get_all(
			"OAuth Bearer Token",
			filters={"name": ("in", names[start : start + BATCH_SIZE])},
			fields=["name", "access_token", "refresh_token"],
		)
		for token in tokens:
			refresh_token = hash_token(token.refresh_token)
			if is_refresh_token_unique and refresh_token and refresh_token != token.refresh_token:
				older_duplicates = get_older_duplicates(token.refresh_token, refresh_token)
				if older_duplicates:
					frappe.db.delete("OAuth Bearer Token", {"name": ("in", older_duplicates)})
				if token.name in older_duplicates:
					continue

			new_name = token.name
			if token.name == token.access_token or sha256_hash(token.name) == token.access_token:
				new_name = make_autoname("hash", "OAuth Bearer Token")
				while frappe.db.exists("OAuth Bearer Token", new_name):
					new_name = make_autoname("hash", "OAuth Bearer Token")

			(
				frappe.qb.update(token_table)
				.set(token_table.name, new_name)
				.set(token_table.access_token, hash_token(token.access_token))
				.set(token_table.refresh_token, refresh_token)
				.where(token_table.name == token.name)
			).run()


def get_older_duplicates(refresh_token: str, refresh_token_hash: str) -> list[str]:
	return frappe.get_all(
		"OAuth Bearer Token",
		filters={"refresh_token": ("in", (refresh_token, refresh_token_hash))},
		order_by="creation desc, name desc",
		pluck="name",
	)[1:]


def delete_duplicate_refresh_tokens():
	frappe.db.multisql(
		{
			"sqlite": """
				DELETE FROM "tabOAuth Bearer Token"
				WHERE name IN (
					SELECT name FROM (
						SELECT name, ROW_NUMBER() OVER (
							PARTITION BY refresh_token ORDER BY creation DESC, name DESC
						) AS row_num
						FROM "tabOAuth Bearer Token"
						WHERE refresh_token IS NOT NULL
					) AS duplicate_tokens
					WHERE row_num > 1
				)
			""",
			"mariadb": """
				DELETE FROM `tabOAuth Bearer Token`
				WHERE name IN (
					SELECT name FROM (
						SELECT name, ROW_NUMBER() OVER (
							PARTITION BY refresh_token ORDER BY creation DESC, name DESC
						) AS row_num
						FROM `tabOAuth Bearer Token`
						WHERE refresh_token IS NOT NULL
					) duplicate_tokens
					WHERE row_num > 1
				)
			""",
			"postgres": """
				DELETE FROM "tabOAuth Bearer Token"
				WHERE name IN (
					SELECT name FROM (
						SELECT name, ROW_NUMBER() OVER (
							PARTITION BY refresh_token ORDER BY creation DESC, name DESC
						) AS row_num
						FROM "tabOAuth Bearer Token"
						WHERE refresh_token IS NOT NULL
					) AS duplicate_tokens
					WHERE row_num > 1
				)
			""",
		}
	)
