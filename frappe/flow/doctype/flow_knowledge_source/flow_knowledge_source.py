# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import frappe
from frappe import _
from frappe.flow.utils.system_generated import block_delete, validate_immutable
from frappe.model.document import Document
from frappe.utils import cint

REQUIRED_INPUT = {
	"Text": "content",
	"File": "file",
	"URL": "url",
	"DocType": "reference_doctype",
}

# what the chunks are extracted from: changing any of these invalidates them
EXTRACTION_INPUTS = ("content", "file", "url", "reference_doctype", "filters", "content_fields")

SYNC_FIELDS = ("status", "chunk_count", "last_synced_at", "error_log")


class FlowKnowledgeSource(Document):
	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		auto_sync: DF.Check
		chunk_count: DF.Int
		chunk_overlap: DF.Int
		chunk_size: DF.Int
		content: DF.LongText | None
		content_fields: DF.SmallText | None
		error_log: DF.LongText | None
		file: DF.Attach | None
		filters: DF.JSON | None
		is_system_generated: DF.Check
		knowledge_base: DF.Link
		last_synced_at: DF.Datetime | None
		reference_doctype: DF.Link | None
		source_type: DF.Literal["Text", "File", "URL", "DocType"]
		status: DF.Literal["Pending", "Processing", "Completed", "Failed"]
		title: DF.Data
		url: DF.Data | None
	# end: auto-generated types

	def validate(self):
		if self.is_new():
			from frappe.flow.doctype.flow_knowledge_settings.flow_knowledge_settings import (
				require_embedding_model,
			)

			require_embedding_model()
		fieldname = REQUIRED_INPUT.get(self.source_type)
		if fieldname and not self.get(fieldname):
			frappe.throw(
				_("{0} is required for a {1} source.").format(
					_(self.meta.get_label(fieldname)), _(self.source_type)
				),
				frappe.MandatoryError,
			)
		if self.source_type == "DocType" and not (self.content_fields or "").strip():
			frappe.throw(
				_("Content Fields is required for a DocType source."),
				frappe.MandatoryError,
			)
		self._validate_chunking()
		validate_immutable(self, ("source_type", "knowledge_base"))
		before = self.get_doc_before_save()
		if before:
			# an open form can have old values
			self.update({field: before.get(field) for field in SYNC_FIELDS})
		# a running ingestion saves its chunks under the old knowledge base
		if before and before.knowledge_base != self.knowledge_base and before.status == "Processing":
			frappe.throw(
				_("{0} is still processing. Move it once it finishes.").format(self.title),
				title=_("Source Processing"),
			)

	def _validate_chunking(self):
		"""0 inherits the global default. Only validate values set on the source itself."""
		if self.chunk_size and self.chunk_overlap and cint(self.chunk_overlap) >= cint(self.chunk_size):
			frappe.throw(_("Chunk Overlap must be smaller than Chunk Size."), title=_("Invalid Chunking"))

	def after_insert(self):
		if self.flags.skip_auto_ingest:
			return
		from frappe.flow.knowledge.ingest import enqueue_ingestion

		enqueue_ingestion(self.name)

	def on_update(self):
		"""The chunks describe the source as it was defined. Redefine it and every chunk
		is stale, and a plain resync would never revisit them: its sweep only visits rows
		modified since the last one."""
		if self.flags.in_insert or self.flags.skip_auto_ingest:
			return
		# chunks are saved under the knowledge base, so they move with the source
		if self.has_value_changed("knowledge_base"):
			from frappe.flow.knowledge import store

			frappe.db.set_value(
				"Flow Knowledge Chunk",
				{"source": self.name},
				"knowledge_base",
				self.knowledge_base,
				update_modified=False,
			)
			store.move_source(self.name, self.knowledge_base)
		if any(self.has_value_changed(field) for field in EXTRACTION_INPUTS):
			self.resync(rebuild=True)
		elif self.has_value_changed("chunk_size") or self.has_value_changed("chunk_overlap"):
			from frappe.flow.lib.model import is_turned_off

			if self.source_type == "DocType" and is_turned_off():
				self._request_rebuild()

	def _request_rebuild(self):
		self.db_set({"status": "Pending", "last_synced_at": None}, update_modified=False)

	def on_trash(self):
		block_delete(self)
		from frappe.flow.knowledge.ingest import purge_source

		purge_source(self.name)

	@frappe.whitelist(methods=["POST"])
	def resync(self, rebuild: bool = False):
		"""rebuild forces a full re-chunk; used when chunk settings change and the
		existing chunks are stale."""
		from frappe.flow.knowledge.ingest import enqueue_ingestion

		frappe.has_permission(self.doctype, "write", self.name, throw=True)
		if rebuild:
			self._request_rebuild()
		else:
			self.db_set("status", "Pending", update_modified=False)
		enqueue_ingestion(self.name, rebuild=bool(rebuild))

	@frappe.whitelist(methods=["POST"])
	def reconcile(self):
		from frappe.flow.knowledge.ingest import enqueue_reconciliation

		frappe.has_permission(self.doctype, "write", self.name, throw=True)
		enqueue_reconciliation(self.name)
