# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

"""Ingestion pipeline: turn a knowledge source into MariaDB chunks + vector store rows.

MariaDB (Flow Knowledge Chunk) is the source of truth; the vector store is a
derived index keyed by chunk name.

- Text / File / URL are single documents: each run rebuilds them from scratch.
- DocType sources are incremental. A watermark (last_synced_at) bounds each run
  to rows modified since the last sweep; a per-row content hash skips re-embedding
  unchanged rows; deletions and filter-exits are pulled from Deleted Document and
  the changed set, so nothing is enqueued per row.
"""

from __future__ import annotations

import hashlib

import frappe
from frappe.utils import cint, make_filter_tuple, now_datetime

CHUNK_DOCTYPE = "Flow Knowledge Chunk"
BATCH = 500


def enqueue_ingestion(
	source: str, rebuild: bool = False, deduplicate: bool = False, only_if_pending: bool = False
) -> None:
	frappe.enqueue(
		"frappe.flow.knowledge.ingest.ingest_source",
		queue="long",
		enqueue_after_commit=True,
		job_id=f"flow-knowledge-ingest-{source}" if deduplicate else None,
		deduplicate=deduplicate,
		source=source,
		rebuild=rebuild,
		only_if_pending=only_if_pending,
	)


def sync_due_sources() -> None:
	"""Daily scheduler: rebuild sources that are Pending or missing from the vector store and
	enqueue an incremental sweep for every other auto-sync DocType source."""
	from frappe.flow.knowledge import store

	# their job hasn't run yet, or was skipped while Flow was off
	pending = set(frappe.get_all("Flow Knowledge Source", filters={"status": "Pending"}, pluck="name"))
	# backups leave out the vector store, so a restored site has chunks but no table
	if not store.table_exists() and frappe.db.exists(CHUNK_DOCTYPE, {}):
		for source in frappe.get_all("Flow Knowledge Source", pluck="name"):
			enqueue_ingestion(source, rebuild=True, only_if_pending=source in pending)
		return

	missing = set()
	# a rebuild purges chunks before a store of another width rejects the new ones
	if store.table_dimension() == cint(frappe.get_cached_doc("Flow Knowledge Settings").embedding_dimension):
		completed = frappe.get_all(
			"Flow Knowledge Source", filters={"status": "Completed", "chunk_count": [">", 0]}, pluck="name"
		)
		missing = set(completed) - store.indexed_sources()
	for source in pending:
		enqueue_ingestion(source, rebuild=True, deduplicate=True, only_if_pending=True)
	for source in missing:
		enqueue_ingestion(source, rebuild=True, deduplicate=True)
	sources = frappe.get_all(
		"Flow Knowledge Source",
		filters={"source_type": "DocType", "auto_sync": 1},
		pluck="name",
	)
	for source in set(sources) - pending - missing:
		enqueue_ingestion(source)


def reembed_all() -> None:
	"""Vectors only match the model that made them: drop them and rebuild every source."""
	from frappe.flow.knowledge import store

	sources = frappe.get_all("Flow Knowledge Source", pluck="name")
	if not sources:
		return
	# the vector store has no rollback, so it goes once the new model is saved, before the jobs
	frappe.db.after_commit.add(store.drop_table)
	frappe.db.set_value(
		"Flow Knowledge Source", {"name": ("in", sources)}, "status", "Pending", update_modified=False
	)
	for source in sources:
		enqueue_ingestion(source, rebuild=True)


def enqueue_reconciliation(source: str) -> None:
	frappe.enqueue(
		"frappe.flow.knowledge.ingest.reconcile_source",
		queue="long",
		enqueue_after_commit=True,
		source=source,
	)


def ingest_source(source: str, rebuild: bool = False, only_if_pending: bool = False) -> None:
	"""Worker: bring a source's chunks in both stores up to date.

	rebuild forces a full re-chunk of a DocType source (purge + reset watermark) so
	new chunk settings apply to rows whose content is otherwise unchanged. Single-doc
	sources rebuild on every run regardless.
	only_if_pending skips a source that another job has synced meanwhile."""
	from frappe.flow.lib.model import is_turned_off
	from frappe.utils.background_jobs import get_queues_timeout
	from frappe.utils.synchronization import filelock

	if is_turned_off():
		return
	# one job per source at a time, else chunks get duplicated
	with filelock(f"flow_knowledge_source_{source}", timeout=get_queues_timeout()["long"]):
		if only_if_pending:
			# for_update reads the latest status
			status = frappe.db.get_value("Flow Knowledge Source", source, "status", for_update=True)
			if status != "Pending":
				return
		_ingest_source(source, rebuild)


def _ingest_source(source: str, rebuild: bool) -> None:
	from frappe.flow.knowledge import store

	doc = frappe.get_doc("Flow Knowledge Source", source, for_update=True)
	# an earlier rebuild was skipped
	if doc.status == "Pending" and doc.chunk_count and not doc.last_synced_at:
		rebuild = True
	doc.db_set("status", "Processing", update_modified=False)
	frappe.db.commit()  # the status shows while the job runs; nosemgrep: frappe-manual-commit

	try:
		settings = frappe.get_cached_doc("Flow Knowledge Settings")
		if doc.source_type == "DocType":
			if rebuild or (
				not store.has_source(doc.name) and frappe.db.exists(CHUNK_DOCTYPE, {"source": doc.name})
			):
				purge_source(doc.name)
				doc.db_set({"last_synced_at": None, "chunk_count": 0}, update_modified=False)
				frappe.db.commit()  # the vector store has no rollback; nosemgrep: frappe-manual-commit
			_sync_doctype(doc, settings)
		else:
			_rebuild_single(doc, settings)
	except _ModelChanged:
		frappe.db.rollback()
		return
	except Exception:
		frappe.db.rollback()
		_mark_failed(source)
		raise

	count = frappe.db.count(CHUNK_DOCTYPE, {"source": doc.name})
	frappe.db.commit()  # a save right now can't fail the job; nosemgrep: frappe-manual-commit
	# Pending if edited or resynced meanwhile
	if frappe.db.get_value(doc.doctype, source, "status", for_update=True) == "Processing":
		doc.db_set(
			{
				"status": "Completed",
				"chunk_count": count,
				"error_log": None,
				"last_synced_at": doc.last_synced_at,
			},
			update_modified=False,
		)
	frappe.db.commit()  # the status shows while the job runs; nosemgrep: frappe-manual-commit


class _ModelChanged(Exception):
	"""The embedding model changed during the run; the rebuild queued with the change redoes the source."""


def _ensure_model_unchanged(settings) -> None:
	# locked until the commit, so the model can't change before these vectors are written
	model = frappe.db.get_single_value("Flow Knowledge Settings", "embedding_model", for_update=True)
	if model != settings.embedding_model:
		raise _ModelChanged


def purge_source(source: str) -> None:
	"""Remove a source's chunks from both stores. Safe to call repeatedly."""
	from frappe.flow.knowledge import store

	store.delete(source=source)
	frappe.db.delete(CHUNK_DOCTYPE, {"source": source})


# --- single-document sources (Text / File / URL) -----------------------------


def _rebuild_single(doc, settings) -> None:
	"""Re-extract, chunk, embed, and replace all chunks for a single-doc source."""
	from frappe.flow.knowledge import store
	from frappe.flow.knowledge.chunker import chunk_text
	from frappe.flow.knowledge.embedder import embed_texts
	from frappe.flow.knowledge.extract import extract

	size, overlap = _chunk_params(doc, settings)
	pieces = []
	for extracted in extract(doc):
		pieces.extend(chunk_text(extracted.text, chunk_size=size, overlap=overlap))

	vectors = embed_texts(pieces)  # before the purge: a failed call keeps the old chunks searchable
	purge_source(doc.name)
	frappe.db.commit()  # the vector store has no rollback; nosemgrep: frappe-manual-commit
	if not pieces:
		return

	_ensure_model_unchanged(settings)
	store.ensure_table_for_dimension(cint(settings.embedding_dimension))

	rows = []
	for index, (piece, vector) in enumerate(zip(pieces, vectors, strict=True)):
		chunk_doc = frappe.get_doc(
			{
				"doctype": CHUNK_DOCTYPE,
				"knowledge_base": doc.knowledge_base,
				"source": doc.name,
				"chunk_index": index,
				"content": piece,
			}
		).insert(ignore_permissions=True)
		rows.append(
			{
				"id": int(chunk_doc.name),
				"kb": doc.knowledge_base,
				"source": doc.name,
				"content": piece,
				"vector": vector,
			}
		)

	store.add(rows)


# --- DocType sources (incremental) -------------------------------------------


def _sync_doctype(doc, settings) -> None:
	"""Watermark sweep: upsert changed rows (hash-gated), then remove rows that
	were deleted or fell out of the filter since the last sweep."""
	from frappe.flow.knowledge.extract import _parse_filters, resolve_content_fields

	ref = doc.reference_doctype
	meta = frappe.get_meta(ref)
	fields = resolve_content_fields(meta, doc.content_fields)
	user_filters = _parse_filters(doc.filters)
	watermark = doc.last_synced_at
	sweep_start = now_datetime()
	first_run = not watermark
	# a failed first run, retried, finds the chunks it committed
	retried_first_run = first_run and bool(frappe.db.exists(CHUNK_DOCTYPE, {"source": doc.name}))

	filters = [make_filter_tuple(ref, key, value) for key, value in user_filters.items()]
	if not first_run:
		filters.append([ref, "modified", ">", watermark])
	matched_refs: set[str] = set()
	last = None
	while True:
		# page by name: a row edited mid-sweep can't shift the pages after a commit
		after = [[ref, "name", ">", last]] if last is not None else []
		page = frappe.get_all(
			ref,
			filters=filters + after,
			fields=["name", *fields],
			order_by="name asc",
			limit_page_length=BATCH,
		)
		if not page:
			break
		_upsert_page(
			doc, settings, meta, fields, page, matched_refs, track_exits=not first_run or retried_first_run
		)
		frappe.db.commit()  # the vector store has no rollback; nosemgrep: frappe-manual-commit
		last = page[-1]["name"]
		if len(page) < BATCH:
			break

	if retried_first_run:
		# drop rows that left the filter since that attempt
		matched = {str(name) for name in matched_refs}
		indexed = frappe.get_all(CHUNK_DOCTYPE, {"source": doc.name}, pluck="reference_name", distinct=True)
		_purge_refs(doc.name, [name for name in indexed if name not in matched])
	elif not first_run:
		_remove_stale(doc, ref, watermark, matched_refs)

	doc.last_synced_at = sweep_start


def _upsert_page(doc, settings, meta, fields, page, matched_refs, *, track_exits) -> None:
	from frappe.flow.knowledge.extract import _row_to_text

	to_embed = []  # (reference_name, content_hash, [pieces])
	stale = []  # reference_names whose chunks must go (content changed or now empty)
	for row in page:
		name = row["name"]
		if track_exits:
			matched_refs.add(name)
		existing = _existing_chunk_state(doc.name, name)
		text = _row_to_text(row, fields, meta)
		if not text:
			if existing["ids"]:
				stale.append(name)
			continue
		new_hash = _content_hash(text)
		if existing["hash"] == new_hash:
			continue
		if existing["ids"]:
			stale.append(name)
		pieces = _chunk(text, doc, settings)
		if pieces:
			to_embed.append((name, new_hash, pieces))

	if stale:
		_purge_refs(doc.name, stale)
	if to_embed:
		_embed_and_insert(doc, settings, to_embed)


def _embed_and_insert(doc, settings, to_embed) -> None:
	from frappe.flow.knowledge import store
	from frappe.flow.knowledge.embedder import embed_texts

	all_pieces = []
	for _, _, pieces in to_embed:
		all_pieces.extend(pieces)
	vectors = embed_texts(all_pieces)
	_ensure_model_unchanged(settings)
	store.ensure_table_for_dimension(cint(settings.embedding_dimension))

	rows = []
	cursor = 0
	for reference_name, content_hash, pieces in to_embed:
		for index, piece in enumerate(pieces):
			vector = vectors[cursor]
			cursor += 1
			chunk_doc = frappe.get_doc(
				{
					"doctype": CHUNK_DOCTYPE,
					"knowledge_base": doc.knowledge_base,
					"source": doc.name,
					"chunk_index": index,
					"content": piece,
					"content_hash": content_hash,
					"reference_doctype": doc.reference_doctype,
					"reference_name": reference_name,
				}
			).insert(ignore_permissions=True)
			rows.append(
				{
					"id": int(chunk_doc.name),
					"kb": doc.knowledge_base,
					"source": doc.name,
					"content": piece,
					"vector": vector,
				}
			)

	store.add(rows)


def _remove_stale(doc, ref, watermark, matched_refs) -> None:
	touched = {
		row["name"] for row in frappe.get_all(ref, filters={"modified": [">", watermark]}, fields=["name"])
	}
	exits = touched - matched_refs
	deleted = set(
		frappe.get_all(
			"Deleted Document",
			filters={"deleted_doctype": ref, "creation": [">", watermark]},
			pluck="deleted_name",
		)
	)
	to_remove = exits | deleted
	if to_remove:
		_purge_refs(doc.name, list(to_remove))


def _existing_chunk_state(source, reference_name) -> dict:
	rows = frappe.get_all(
		CHUNK_DOCTYPE,
		filters={"source": source, "reference_name": reference_name},
		fields=["name", "content_hash"],
	)
	return {
		"ids": [int(r["name"]) for r in rows],
		"hash": rows[0]["content_hash"] if rows else None,
	}


def _purge_refs(source, reference_names) -> None:
	from frappe.flow.knowledge import store

	for start in range(0, len(reference_names), BATCH):
		criterion = {"source": source, "reference_name": ["in", reference_names[start : start + BATCH]]}
		ids = [int(name) for name in frappe.get_all(CHUNK_DOCTYPE, filters=criterion, pluck="name")]
		if ids:
			store.delete(ids=ids)
			frappe.db.delete(CHUNK_DOCTYPE, criterion)


# --- reconciliation (manual, full scan) --------------------------------------


def reconcile_source(source: str) -> None:
	"""Purge chunks whose reference row no longer exists. Full scan — cleans up after
	hard deletes that left no tombstone (delete_permanently, raw SQL). Expensive, so it
	is triggered manually, never on the sweep."""
	doc = frappe.get_doc("Flow Knowledge Source", source)
	if doc.source_type != "DocType":
		return

	indexed = set(
		frappe.get_all(CHUNK_DOCTYPE, filters={"source": source}, pluck="reference_name", distinct=True)
	)
	indexed.discard(None)
	if not indexed:
		return

	orphaned = list(indexed - _existing_names(doc.reference_doctype, indexed))
	if orphaned:
		_purge_refs(source, orphaned)
		count = frappe.db.count(CHUNK_DOCTYPE, {"source": source})
		doc.db_set("chunk_count", count, update_modified=False)


def _existing_names(doctype: str, names: set[str]) -> set[str]:
	"""Names from `names` that still exist as rows, fetched in bounded batches so a
	huge indexed set never builds one oversized IN clause."""
	found: set[str] = set()
	ordered = list(names)
	for start in range(0, len(ordered), BATCH):
		batch = ordered[start : start + BATCH]
		found.update(frappe.get_all(doctype, filters={"name": ["in", batch]}, pluck="name"))
	return found


def _chunk(text, doc, settings) -> list[str]:
	from frappe.flow.knowledge.chunker import chunk_text

	size, overlap = _chunk_params(doc, settings)
	return chunk_text(text, chunk_size=size, overlap=overlap)


def _chunk_params(doc, settings) -> tuple[int, int]:
	"""Per-source chunk size/overlap, each falling back to the global default when 0."""
	size = cint(doc.chunk_size) or cint(settings.chunk_size)
	overlap = cint(doc.chunk_overlap) or cint(settings.chunk_overlap)
	return size, overlap


def _content_hash(text: str) -> str:
	return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _mark_failed(source: str) -> None:
	error = frappe.get_traceback(with_context=True)
	frappe.db.set_value(
		"Flow Knowledge Source",
		{"name": source, "status": "Processing"},
		{"status": "Failed", "error_log": error},
		update_modified=False,
	)
	frappe.db.commit()  # outlives the failed job's rollback; nosemgrep: frappe-manual-commit
