# Copyright (c) 2019, Frappe Technologies and contributors
# License: MIT. See LICENSE

import frappe
from frappe import _, get_installed_apps
from frappe.model.document import Document
from frappe.query_builder import DocType
from frappe.query_builder.functions import Lower
from frappe.utils import unique


class Tag(Document):
	_DOCTYPE_NAME = "Tag"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.desk.doctype.tag_app.tag_app import TagApp
		from frappe.types import DF

		apps: DF.Table[TagApp]
		color: DF.Literal[
			"",
			"Gray",
			"Black",
			"Blue",
			"Green",
			"Red",
			"Pink",
			"Orange",
			"Amber",
			"Yellow",
			"Cyan",
			"Teal",
			"Violet",
			"Purple",
		]
		description: DF.SmallText | None
	# end: auto-generated types

	def validate(self):
		apps = [row.app_name for row in self.apps]
		if len(apps) != len(set(apps)):
			frappe.throw(_("Each app can be added only once"), title=_("Duplicate App"))
		# Only new rows: rows of an uninstalled app stay, and must not block later saves.
		if missing := {row.app_name for row in self.apps if row.is_new()} - set(get_installed_apps()):
			frappe.throw(
				_("These apps are not installed: {0}").format(", ".join(sorted(missing))),
				title=_("App Not Installed"),
			)
		if not self.is_new():
			# apps insert their rows directly, so a form loaded before that does not hold them
			held = {row.app_name for row in self.apps}
			for app_name in frappe.get_all(
				"Tag App", filters={"parenttype": "Tag", "parent": self.name}, pluck="app_name"
			):
				if app_name not in held:
					self.append("apps", {"app_name": app_name})


def check_user_tags(dt):
	"if the user does not have a tags column, then it creates one"
	try:
		doctype = DocType(dt)
		frappe.qb.from_(doctype).select(doctype._user_tags).limit(1).run()
	except Exception as e:
		if frappe.db.is_missing_column(e):
			DocTags(dt).setup()


@frappe.whitelist(methods=["POST"])
def add_tag(tag: str, dt: str, dn: str, color: str | None = None):
	"""Add a tag to a record and create the Tag master; return the stored tag name."""
	return DocTags(dt).add(dn, tag, color=color)


@frappe.whitelist(methods=["POST"])
def add_tags(tags: str | list[str], dt: str, docs: str | list[str], color: str | None = None):
	"adds a new tag to a record, and creates the Tag master"

	if not frappe.get_cached_value("User", frappe.session.user, "bulk_actions"):
		frappe.throw(_("You are not allowed to perform bulk actions"), frappe.PermissionError)

	tags = frappe.parse_json(tags)
	docs = frappe.parse_json(docs)
	for doc in docs:
		for tag in tags:
			DocTags(dt).add(doc, tag, color=color)


def desk_tag_color(tag: str) -> str:
	"""The colour Desk drew the tag in before tags had colours, so new Desk tags keep that look.
	Keep in step with `frappe.tags.theme` in frappe/public/js/frappe/ui/tags.js."""
	tag_hash = 0
	for char in tag:
		tag_hash = (tag_hash * 31 + ord(char)) % 997
	return ("Blue", "Green", "Amber", "Red", "Violet")[tag_hash % 5]


@frappe.whitelist(methods=["POST"])
def remove_tag(tag: str, dt: str, dn: str):
	"removes tag from the record"
	DocTags(dt).remove(dn, tag)


@frappe.whitelist(methods=["GET", "POST"])
def get_tagged_docs(doctype: str, tag: str):
	frappe.has_permission(doctype, throw=True)
	doctype = DocType(doctype)
	return (frappe.qb.from_(doctype).where(doctype._user_tags.like(tag)).select(doctype.name)).run()


@frappe.whitelist(methods=["GET", "POST"])
def get_tags(doctype: str, txt: str):
	tag = frappe.get_list("Tag", filters=[["name", "like", f"%{txt}%"]])
	tags = [t.name for t in tag]

	return sorted(filter(lambda t: t and txt.casefold() in t.casefold(), list(set(tags))))


@frappe.whitelist(methods=["GET"])
def get_tags_for_app(app: str, txt: str = "", limit: int = 0) -> list[dict]:
	"""Tags of `app` whose name contains `txt`, at most `limit` of them (all when 0)."""
	validate_app(app)
	return frappe.get_list(
		"Tag",
		filters=[["Tag App", "app_name", "=", app], ["name", "like", f"%{txt}%"]],
		fields=["name", "color"],
		order_by="name asc",
		limit=limit,
	)


@frappe.whitelist(methods=["GET"])
def get_tag_colors(tags: list[str] | None = None) -> dict[str, str]:
	"""Colour of every Tag that has one, or of `tags` only, for Desk's tag pills."""
	filters = {"color": ["is", "set"]}
	if tags is not None:
		filters["name"] = ["in", tags]
	return dict(frappe.get_list("Tag", filters=filters, fields=["name", "color"], limit=0, as_list=True))


@frappe.whitelist(methods=["POST"])
def update_document_tags(
	doctype: str,
	docname: str,
	app: str,
	added: list[dict] | None = None,
	removed: list[str] | None = None,
) -> str:
	"""Add and remove tags on one document for `app`. Returns the new `_user_tags`."""
	validate_app(app)
	doc = frappe.get_doc(doctype, docname)
	doc.check_permission("write")

	added = [{"name": (tag.get("name") or "").strip(), "color": tag.get("color")} for tag in added or []]
	if any(not tag["name"] or "," in tag["name"] for tag in added):
		frappe.throw(_("A tag needs a name and cannot contain a comma"), title=_("Invalid Tag"))

	doc_tags = DocTags(doctype)
	current = doc_tags.get_tags(docname).split(",")
	added_names = [doc_tags.ensure_tag(tag["name"], app=app, color=tag["color"]) for tag in added]
	# Removed names join `seen` so they drop out; names compare case-insensitively.
	tl, seen = [], {tag.strip().lower() for tag in removed or []}
	for tag in current + added_names:
		if tag and tag.lower() not in seen:
			seen.add(tag.lower())
			tl.append(tag)
	if tl != [tag for tag in current if tag]:
		# One update for all tags: it still logs one comment per added or removed tag.
		doc_tags.update(docname, tl, old_tags={t for t in current if t})
		# doc_update lets other open TagPickers reload their chips
		doc.notify_update()
	return ",".join(tl)


def validate_app(app: str) -> None:
	if app not in get_installed_apps():
		frappe.throw(_("App {0} is not installed").format(app), title=_("App Not Installed"))


class DocTags:
	"""Tags for a particular doctype"""

	def __init__(self, dt):
		self.dt = dt

	def get_tag_fields(self):
		"""Return `tag_fields` property."""
		return frappe.db.get_value("DocType", self.dt, "tag_fields")

	def get_tags(self, dn):
		"""Return tag for a particular item."""
		return (frappe.db.get_value(self.dt, dn, "_user_tags", ignore=1) or "").strip()

	def add(self, dn, tag, app: str | None = None, color: str | None = None) -> str:
		"""Add a user tag and log a Tag comment; return the stored tag name.
		A new Tag gets `color`, else the colour Desk hashes from its name."""
		tag = self.ensure_tag(tag, app=app, color=color or desk_tag_color(tag))
		old = self.get_tags(dn).split(",")
		if tag.lower() not in {t.lower() for t in old}:
			self.update(dn, [*old, tag], old_tags={t for t in old if t})
		return tag

	def ensure_tag(self, tag, app: str | None = None, color: str | None = None) -> str:
		"""Create the Tag master or give it `app`; return the stored name.
		A new Tag gets `color` (default Gray); an existing Tag keeps its colour."""
		if app:
			validate_app(app)
		if existing := stored_tag_name(tag):
			# Tag names match case-insensitively; reuse the stored spelling.
			tag = existing
		else:
			# validate_name keeps "New Tag..." names for unsaved documents
			if tag.startswith("New Tag"):
				frappe.throw(
					_("A tag name cannot start with {0}").format(frappe.bold("New Tag")),
					title=_("Invalid Tag Name"),
				)
			# MariaDB 11.6+ (snapshot isolation) still rolls back a request that loses this race with 1020.
			frappe.get_doc({"doctype": "Tag", "name": tag, "color": color or "Gray"}).insert(
				ignore_permissions=True, ignore_if_duplicate=True
			)
		if app and not frappe.db.exists("Tag App", {"parenttype": "Tag", "parent": tag, "app_name": app}):
			# A row insert, not a Tag save, so parallel requests do not conflict on the Tag row.
			# The unique (parent, app_name) index drops a parallel duplicate.
			row = frappe.get_doc(
				{
					"doctype": "Tag App",
					"parenttype": "Tag",
					"parentfield": "apps",
					"parent": tag,
					"app_name": app,
					"idx": frappe.db.count("Tag App", {"parent": tag}) + 1,
				}
			)
			row.db_insert(ignore_if_duplicate=True)
		return tag

	def remove(self, dn, tag):
		"""Remove a user tag."""
		tl = self.get_tags(dn).split(",")
		self.update(dn, [x for x in tl if x.lower() != tag.lower()], old_tags={t for t in tl if t})

	def remove_all(self, dn):
		"""Remove all user tags (call before delete)."""
		self.update(dn, [])

	def update(self, dn, tl, old_tags: set[str] | None = None):
		"""Update the `_user_tag` column in the table. Pass `old_tags` when already read."""

		if not tl:
			tags = ""
		else:
			tl = unique(filter(lambda x: x, tl))
			tags = ",".join(tl)
		if old_tags is None:
			old_tags = {t for t in self.get_tags(dn).split(",") if t}
		try:
			frappe.db.set_value(self.dt, dn, "_user_tags", tags, update_modified=False)
			doc = frappe.get_lazy_doc(self.dt, dn)
			update_tags(doc, tags)
			log_tag_changes(doc, old_tags, {t for t in tags.split(",") if t})
		except Exception as e:
			if frappe.db.is_missing_column(e):
				if not tags:
					# no tags, nothing to do
					return

				self.setup()
				self.update(dn, tl, old_tags)
			else:
				raise

	def setup(self):
		"""Add the `_user_tags` column if not exists."""
		from frappe.database.schema import add_column

		add_column(self.dt, "_user_tags", "Data")


def log_tag_changes(doc, old_tags: set[str], new_tags: set[str]) -> None:
	for tag in sorted(new_tags - old_tags):
		doc.add_comment("Tag", tag)
	for tag in sorted(old_tags - new_tags):
		doc.add_comment("Tag Removed", tag)


def delete_tags_for_document(doc):
	"""Delete the Tag Link entry of a document that has been deleted.

	:param doc: Deleted document
	"""
	if not frappe.db.table_exists("Tag Link"):
		return

	frappe.db.delete("Tag Link", {"document_type": doc.doctype, "document_name": doc.name})


def update_tags(doc, tags):
	"""Add tags for documents.

	:param doc: Document to be added to global tags
	"""
	doc.check_permission("write")
	new_tags = {tag.strip() for tag in tags.split(",") if tag}
	existing_tags = [
		tag.tag
		for tag in frappe.get_all(
			"Tag Link", filters={"document_type": doc.doctype, "document_name": doc.name}, fields=["tag"]
		)
	]

	added_tags = set(new_tags) - set(existing_tags)
	for tag in added_tags:
		frappe.get_doc(
			{
				"doctype": "Tag Link",
				"document_type": doc.doctype,
				"document_name": doc.name,
				"title": doc.get_title() or "",
				"tag": tag,
			}
		).insert(ignore_permissions=True)

	deleted_tags = list(set(existing_tags) - set(new_tags))
	for tag in deleted_tags:
		frappe.db.delete("Tag Link", {"document_type": doc.doctype, "document_name": doc.name, "tag": tag})


@frappe.whitelist(methods=["GET", "POST"])
def get_documents_for_tag(tag: str):
	"""Search for given text in Tag Link.

	:param tag: tag to be searched
	"""
	# remove hastag `#` from tag
	tag = tag[1:]
	filters = [["tag", "=", tag]]

	if frappe.session.user != "Administrator":
		from frappe.desk.doctype.tag_link.tag_link import get_read_condition

		doctypes = frappe.get_all("Tag Link", filters=filters, pluck="document_type", distinct=True)
		read_condition = get_read_condition(doctypes, frappe.session.user)
		if read_condition is None:
			return []
		filters.append(read_condition)

	result = frappe.get_all(
		"Tag Link", filters=filters, fields=["document_type", "document_name", "title", "tag"]
	)

	return [
		{
			"doctype": res.document_type,
			"name": res.document_name,
			"content": res.title,
		}
		for res in result
	]


@frappe.whitelist(methods=["GET", "POST"])
def get_tags_list_for_awesomebar():
	return frappe.get_list("Tag", pluck="name", order_by=None)


def stored_tag_name(tag: str) -> str | None:
	"""Name of the Tag that matches `tag` in any case. Postgres and SQLite compare names by case."""
	if existing := frappe.db.exists("Tag", tag):
		return existing
	Tag = DocType("Tag")
	query = frappe.qb.from_(Tag).select(Tag.name).where(Lower(Tag.name) == tag.lower()).limit(1)
	return next(iter(query.run(pluck=True)), None)
