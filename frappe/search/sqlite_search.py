# Copyright (c) 2025, Frappe Technologies Pvt. Ltd. and Contributors
# MIT License. See license.txt

import datetime
import inspect
import json
import os
import re
import sqlite3
import time
from abc import ABC, abstractmethod
from collections import defaultdict
from dataclasses import dataclass
from enum import Enum
from typing import Any

import frappe
from frappe.database.sqlite import DEFAULT_BUSY_TIMEOUT_SECONDS
from frappe.model.document import Document
from frappe.utils import convert_utc_to_system_timezone, get_datetime, now_datetime, update_progress_bar
from frappe.utils.file_lock import LockTimeoutError
from frappe.utils.synchronization import filelock

SURROGATE_RE = re.compile(r"[\ud800-\udfff]")


def strip_surrogates(value):
	"""Repair or drop Unicode surrogate code points so a value can be encoded as UTF-8.

	Inbound data (for example e-mail bodies that were mis-decoded from UTF-16) can
	carry paired or lone surrogate code points inside Python ``str`` objects.
	SQLite encodes bound parameters as strict UTF-8, which raises
	``UnicodeEncodeError: ... surrogates not allowed`` for any surrogate code
	point and aborts the whole ``cursor.executemany()`` call during indexing.

	A round-trip through UTF-16 (with ``surrogatepass``) re-pairs valid surrogate
	pairs into their real astral character (so a mis-encoded emoji survives), and
	the following UTF-8 ``ignore`` pass drops any remaining lone surrogate.
	Non-``str`` and surrogate-free values are returned unchanged.
	"""
	if not isinstance(value, str) or not SURROGATE_RE.search(value):
		return value
	return (
		value.encode("utf-16-le", "surrogatepass")
		.decode("utf-16-le", "surrogatepass")
		.encode("utf-8", "ignore")
		.decode("utf-8")
	)


class WarningType(Enum):
	"""Warning types for search indexing."""

	INVALID_DOCUMENT = "invalid_document"
	MISSING_TEXT_FIELDS = "missing_text_fields"
	MISSING_CONTENT_FIELD = "missing_content_field"
	MISSING_TITLE_FIELD = "missing_title_field"
	MISSING_DOCTYPE = "missing_doctype"
	MISSING_NAME = "missing_name"
	OTHER = "other"


@dataclass
class IndexWarning:
	"""Structured warning for search indexing."""

	type: WarningType
	message: str
	doctype: str | None = None
	docname: str | None = None
	field: str | None = None
	missing_fields: list | None = None

	def __str__(self):
		return self.message


class SQLiteSearchIndexMissingError(Exception):
	pass


# Search Configuration Constants
MAX_SEARCH_RESULTS = 100
MAX_RERANK_CANDIDATES = 500
SNIPPET_LENGTH = 64
MIN_WORD_LENGTH = 4
MAX_EDIT_DISTANCE = 3
MIN_SIMILARITY_THRESHOLD = 0.6
MAX_SPELLING_SUGGESTIONS = 3
SIMILARITY_TRIGRAM_WEIGHT = 0.7
SIMILARITY_SEQUENCE_WEIGHT = 0.3
FREQUENCY_BOOST_FACTOR = 1000
MAX_FREQUENCY_BOOST = 1.2
RECENCY_DECAY_RATE = 0.005  # Linear decay per day beyond 90 days
MIN_RECENCY_BOOST = 0.5
TITLE_EXACT_MATCH_BOOST = 5.0
TITLE_PARTIAL_MATCH_BOOST = 2.0
DISCUSSION_BOOST = 1.2
COMMENT_BOOST = 1.0

# Time-based recency categories for aggressive boosting
RECENT_HOURS_BOOST = 1.8  # Documents from last 24 hours
RECENT_WEEK_BOOST = 1.5  # Documents from last 7 days
RECENT_MONTH_BOOST = 1.2  # Documents from last 30 days
RECENT_QUARTER_BOOST = 1.1  # Documents from last 90 days


# Each document's rows in search_fts. doc_id has no index of its own in an FTS5 table, so finding
# a document's rows by it reads the whole index; this map finds them by rowid instead.
ROW_MAP_DDL = """
	CREATE TABLE IF NOT EXISTS search_fts_rows (
		doc_id TEXT NOT NULL,
		row INTEGER NOT NULL,
		PRIMARY KEY (doc_id, row)
	) WITHOUT ROWID
"""


class SQLiteSearch(ABC):
	"""
	Abstract base class for SQLite FTS5-based full-text search for Frappe.

	Provides full-text search with advanced features:
	- Spelling correction using trigram similarity
	- Time-based recency boost with categorical scoring
	- Custom scoring with title matching and document type boosts
	- Ranking tracking (original BM25 vs modified scores)
	- Filtering by user-defined criteria
	- Permission-aware search results via query-level filtering
	"""

	BUILD_VOCABULARY = True
	"""Whether to build the vocabulary behind spelling correction in search().

	A second pass over everything indexed. Turn it off where search() is never called.
	"""

	INDEX_QUEUE_BATCH_SIZE = 30
	"""Queued documents indexed per run of index_docs_in_queue, which runs every 5 minutes."""

	@staticmethod
	def scoring_function(func):
		"""
		Decorator to mark methods as scoring functions that should be automatically
		included in the scoring pipeline.

		Usage:
		    @SQLiteSearch.scoring_function
		    def custom_boost(self, row, query, query_words):
		        return 1.5
		"""
		func._is_scoring_function = True
		return func

	def __init__(self, db_name=None):
		# Use class-level INDEX_NAME if db_name not provided
		if db_name is None:
			db_name = getattr(self, "INDEX_NAME", "search.db")

		self.db_name = db_name
		self.db_path = self._get_db_path()

		# Validate required class attributes early
		if not hasattr(self, "INDEX_SCHEMA"):
			raise ValueError("INDEX_SCHEMA must be defined as a class-level variable")
		if not hasattr(self, "INDEXABLE_DOCTYPES"):
			raise ValueError("INDEXABLE_DOCTYPES must be defined as a class-level variable")

		self.doc_configs = self._build_doc_configs()
		self.warnings: list[IndexWarning] = []  # Collect warnings during indexing
		self.schema = self._get_schema()
		self._validate_config()

	# Helper Methods for New API

	def _parse_doctype_fields(self, doctype, config):
		"""Parse field definitions for a doctype to extract field names and mappings."""
		if "fields" not in config:
			raise ValueError(f"Missing 'fields' in configuration for doctype '{doctype}'")

		parsed_fields = []
		field_mappings = {}

		for field_def in config["fields"]:
			if isinstance(field_def, str):
				parsed_fields.append(field_def)
			elif isinstance(field_def, dict):
				for schema_field, doctype_field in field_def.items():
					parsed_fields.append(doctype_field)
					field_mappings[schema_field] = doctype_field
			else:
				raise ValueError(f"Invalid field definition: {field_def}")

		return parsed_fields, field_mappings

	def _build_doc_configs(self):
		"""Build document configurations from class-level INDEXABLE_DOCTYPES."""
		doc_configs = {}
		for doctype, config in self.INDEXABLE_DOCTYPES.items():
			parsed_fields, field_mappings = self._parse_doctype_fields(doctype, config)

			# Determine content field
			content_field = field_mappings.get("content")
			if not content_field:
				if "content" in parsed_fields:
					content_field = "content"
				else:
					raise ValueError(
						f"Content field must be present in fields list or explicitly mapped for '{doctype}'"
					)

			# Determine title field
			title_field = field_mappings.get("title")
			if not title_field and "title" in parsed_fields:
				title_field = "title"

			doc_configs[doctype] = {
				"fields": parsed_fields,
				"field_mappings": field_mappings,
				"content_field": content_field,
				"title_field": title_field,
				"modified_field": field_mappings.get("modified", "modified"),
				"filters": config.get("filters", {}),
			}

		return doc_configs

	def _get_schema(self):
		"""Get the search index schema with automatic defaults."""
		if not hasattr(self, "INDEX_SCHEMA"):
			raise ValueError("INDEX_SCHEMA must be defined as a class-level variable")

		schema = self.INDEX_SCHEMA.copy()

		# Default text fields to title and content
		schema.setdefault("text_fields", ["title", "content"])

		# Default tokenizer
		schema.setdefault("tokenizer", "unicode61 remove_diacritics 2")

		# Automatically add required metadata fields
		metadata_fields = schema.setdefault("metadata_fields", [])
		required_fields = ["doctype", "name"]

		for field in required_fields:
			if field not in metadata_fields:
				metadata_fields.append(field)

		# Add 'modified' to metadata if it's used in the schema or any doctype config
		is_modified_in_schema = "modified" in self.INDEX_SCHEMA.get("metadata_fields", [])
		is_modified_in_doctypes = any(
			"modified" in config.get("field_mappings", {}) or "modified" in config.get("fields", [])
			for config in self.doc_configs.values()
		)

		if (is_modified_in_schema or is_modified_in_doctypes) and "modified" not in metadata_fields:
			metadata_fields.append("modified")

		schema["metadata_fields"] = metadata_fields

		return schema

	# Abstract Method - Must be implemented by subclasses

	@abstractmethod
	def get_search_filters(self):
		"""
		Return filters to apply to search results.

		Returns:
		    dict: Permission filters in format:
		        {
		            "field_name": value,  # Single value: field = value
		            "field_name": [val1, val2]  # List: field IN (val1, val2)
		        }
		"""
		pass

	# Public API Methods

	def search(self, query, title_only=False, filters=None):
		"""
		Main search method with advanced filtering support.

		Args:
		    query (str): Search query text
		    title_only (bool): Whether to search only in titles
		    filters (dict): Optional filters by field names

		Returns:
		    dict: Search results with summary statistics
		"""
		if not self.is_search_enabled():
			return self._empty_search_result(title_only, filters)

		self.raise_if_not_indexed()

		if not query:
			return self._empty_search_result(title_only, filters)

		start_time = time.time()

		# Prepare filters if provided
		filters = filters or {}

		# Get permission filters from subclass
		permission_filters = self.get_search_filters()

		# Combine user filters with permission filters
		all_filters = {**filters, **permission_filters}

		# Prepare FTS5 query with spelling correction
		expanded_query, corrections = self._expand_query_with_corrections(query)
		fts_query = self._prepare_fts_query(expanded_query)

		try:
			raw_results = self._execute_search_query(fts_query, title_only, all_filters)
			total_matches = len(raw_results)
		except sqlite3.Error as e:
			frappe.log_error(f"Search query failed: {e}")
			raw_results = []
			total_matches = 0

		# Process results
		processed_results = self._process_search_results(raw_results, query)

		duration = time.time() - start_time

		return {
			"results": processed_results,
			"summary": {
				"duration": round(duration, 3),
				"total_matches": total_matches,
				"returned_matches": total_matches,
				"corrected_words": corrections,
				"corrected_query": expanded_query if corrections else None,
				"title_only": title_only,
				"filtered_matches": len(processed_results),
				"applied_filters": filters,
			},
		}

	def build_index(self, batch_size=1000, is_continuation=False):
		"""Build the search index incrementally with progress tracking.

		The job runs until completion or until killed by the queue timeout.
		Progress is tracked in the database so builds can resume from where they left off.
		"""
		if not self.is_search_enabled():
			return

		# Use temporary database path for atomic replacement (only for new index builds)
		temp_db_path = None
		original_db_path = self.db_path

		# Check if this is a completely fresh build or a continuation
		if not is_continuation and not self.index_exists():
			# Fresh build - use temporary database for atomic replacement
			temp_db_path = self._get_db_path(is_temp=True)

			# Remove temp file if it exists
			if os.path.exists(temp_db_path):
				os.unlink(temp_db_path)

			# Switch to temp database for building
			self.db_path = temp_db_path
		elif is_continuation:
			# Check if we're continuing a fresh build (temp db exists)
			potential_temp_path = self._get_db_path(is_temp=True)
			if os.path.exists(potential_temp_path):
				# Continue with temporary database from fresh build
				temp_db_path = potential_temp_path
				self.db_path = temp_db_path
				print(f"Continuation: Using temporary database {temp_db_path}")
			else:
				print(f"Continuation: Using regular database {self.db_path}")
			# If no temp db exists, we're continuing with regular database (already set)

		if temp_db_path:
			print(f"Working with temporary database: {self.db_path}")
		else:
			print(f"Working with regular database: {self.db_path}")

		try:
			# Setup tables if needed (for fresh builds or when temp DB was just created)
			if not is_continuation or (temp_db_path and not self._get_index_progress()):
				self._update_progress("Setting up search tables", 0, 100, absolute=True)
				self._ensure_fts_table()

				# Clear existing index data for fresh build
				if temp_db_path and not is_continuation:
					self._with_connection(self._clear_rows)

				self._initialize_index_progress()

			# Get current progress
			progress = self._get_index_progress()
			started_at = self._build_started_at(is_continuation, progress)

			# Check if indexing is already complete
			if self._is_indexing_complete():
				self._update_progress("Search index already complete", 100, 100, absolute=True)
				return

			# Process each doctype incrementally
			total_doctypes = len(self.doc_configs)
			processed_doctypes = 0

			for doctype in self.doc_configs.keys():
				doctype_progress = progress.get(doctype, {})

				# Skip if doctype is already complete
				if doctype_progress.get("is_complete"):
					processed_doctypes += 1
					continue

				self._update_progress(
					f"Indexing {doctype}",
					20 + (processed_doctypes * 60 // total_doctypes),
					100,
					absolute=True,
				)

				# Process this doctype in batches
				last_indexed_modified = doctype_progress.get("last_indexed_modified")
				last_indexed_name = doctype_progress.get("last_indexed_name")
				progress_field = "creation"
				batch_count = 0

				while True:
					# Get batch of documents
					docs = self.get_documents_paginated(
						doctype,
						limit=batch_size,
						last_indexed_modified=last_indexed_modified,
						last_indexed_name=last_indexed_name,
					)

					if not docs:
						# No more documents for this doctype
						self._mark_doctype_complete(doctype)
						break

					# Prepare and index documents
					documents = []
					for doc in docs:
						document = self.prepare_document(doc)
						if document:
							documents.append(document)

					if documents:
						self._index_documents(documents)

					# Advance the cursor even when nothing in this batch was indexable: these
					# rows have been consumed either way. Advancing only when `documents` was
					# non-empty meant a batch whose documents all failed prepare_document()
					# was fetched again forever, so build_index() never returned.
					last_doc_modified = docs[-1].get(progress_field) or docs[-1].get("modified")
					last_doc_name = docs[-1]["name"]
					self._update_index_progress(doctype, last_doc_name, last_doc_modified, len(documents))
					last_indexed_modified = last_doc_modified
					last_indexed_name = last_doc_name

					batch_count += 1

					# Show progress based on total document counts across all doctypes
					indexed_docs, total_docs = self._get_indexing_progress()
					if total_docs > 0:
						progress_percent = 20 + (indexed_docs * 60) // total_docs
						self._update_progress(
							f"Indexing {doctype} {indexed_docs}/{total_docs}",
							progress_percent,
							100,
							absolute=True,
						)

				processed_doctypes += 1

			# Check if all doctypes are indexed before building vocabulary
			if not self._is_vocabulary_built_needed():
				if self.BUILD_VOCABULARY:
					self._update_progress(
						"All documents indexed, building vocabulary", 80, 100, absolute=True
					)
					self._build_vocabulary_incremental()

				self._mark_vocabulary_built()

			# Final atomic replacement if this was a fresh build
			if temp_db_path and os.path.exists(temp_db_path):
				if os.path.exists(original_db_path):
					os.unlink(original_db_path)
				os.rename(temp_db_path, original_db_path)

			self._update_progress("Search index build complete", 100, 100, absolute=True)

			# Print warning summary
			self._print_warning_summary()

		except Exception as e:
			# Log the error
			frappe.log_error(
				title="Search Index Build Error",
				message=f"Error during search index build: {e}",
			)
			raise
		finally:
			# Restore original database path
			if temp_db_path:
				self.db_path = original_db_path

		self.index_documents_changed_during_build(started_at)

	def _build_started_at(self, is_continuation: bool, progress: dict):
		"""When this build began, carried across a resumed one.

		A continuation skips what the earlier run indexed, so a fresh timestamp would miss every
		edit between the two runs. Takes the caller's progress, in UTC: a fresh build writes those
		rows into the temporary database.
		"""
		if is_continuation:
			stamps = [row["started_at"] for row in progress.values() if row.get("started_at")]
			if stamps:
				return convert_utc_to_system_timezone(get_datetime(min(stamps))).replace(tzinfo=None)

		return now_datetime()

	def index_documents_changed_during_build(self, started_at, batch_size=1000):
		"""Index documents saved while the build was running.

		update_doc_index is inert for the whole of a build, so a document saved after its row was
		read carries stale text. Indexed here rather than queued, which drains thirty rows every
		five minutes. Filters on the real `modified`: the config's mapped field may be immutable.
		"""
		if not self.index_exists():
			return

		for doctype, config in self.doc_configs.items():
			filters = dict(config.get("filters") or {})
			filters["modified"] = (">=", started_at)
			names = frappe.get_all(doctype, filters=filters, pluck="name")

			for start in range(0, len(names), batch_size):
				self.index_documents_by_name(doctype, names[start : start + batch_size])

			self.remove_documents_deleted_during_build(doctype, started_at)

	def index_documents_by_name(self, doctype, names: list[str]):
		"""Read and index one batch of named documents, the way a build batch is read."""
		if not names:
			return

		config = self.doc_configs[doctype]
		fields = list(config["fields"])
		for required in ("name", "modified"):
			if required not in fields:
				fields.append(required)

		docs = frappe.qb.get_query(doctype, fields=fields, filters={"name": ("in", names)}).run(as_dict=True)

		documents = []
		for doc in docs:
			doc.doctype = doctype
			if config["modified_field"] != "modified":
				doc.modified = getattr(doc, config["modified_field"], None) or doc.modified

			document = self.prepare_document(doc)
			if document:
				documents.append(document)

		if documents:
			self._index_documents(documents)

	def remove_documents_deleted_during_build(self, doctype, started_at):
		"""Drop documents deleted while the build was running.

		delete_doc_index is inert during a build, so the index can hold rows for documents already
		gone. Reads Deleted Document; a delete_permanently=True deletion writes no such row, so its
		indexed record can remain until the next full build.
		"""
		deleted = frappe.get_all(
			"Deleted Document",
			filters={"deleted_doctype": doctype, "creation": (">=", started_at)},
			pluck="deleted_name",
		)

		for name in deleted:
			self.remove_doc(doctype, name)

	def _get_incomplete_count(self, where_clause):
		"""Get count of incomplete records from search_index_progress table.

		Args:
		    where_clause: SQL WHERE clause condition (without 'WHERE' keyword)

		Returns:
		    int: Count of matching records, or -1 on error
		"""
		try:
			result = self.sql(
				f"""
				SELECT COUNT(*) as incomplete_count
				FROM search_index_progress
				WHERE {where_clause}
			""",
				read_only=True,
			)
			return result[0]["incomplete_count"]
		except sqlite3.Error:
			return -1

	def _is_vocabulary_built_needed(self):
		"""Check if vocabulary still needs to be built."""
		count = self._get_incomplete_count("is_complete = 0")
		return count > 0 if count >= 0 else True

	def _build_vocabulary_incremental(self):
		"""Build vocabulary incrementally from indexed documents."""
		import re

		word_freq = defaultdict(int)
		word_regex = re.compile(r"\w+")

		# Get all indexed documents in batches to avoid memory issues
		batch_size = 1000
		offset = 0

		while True:
			try:
				# Get batch of documents from FTS table
				documents = self.sql(
					f"""
					SELECT title, content
					FROM search_fts
					LIMIT {batch_size} OFFSET {offset}
				""",
					read_only=True,
				)

				if not documents:
					break

				# Process this batch
				for i, doc in enumerate(documents):
					# Show progress for large document sets
					if (offset + i) % 1000 == 0:
						self._update_progress(
							f"Processing vocabulary ({offset + i} docs)", 85, 100, absolute=True
						)

					# Process title and content together
					combined_text = " ".join([(doc["title"] or "").lower(), (doc["content"] or "").lower()])

					# Extract all words at once
					words = word_regex.findall(combined_text)

					for word in words:
						if len(word) > MIN_WORD_LENGTH - 1 and word.isalpha():
							word_freq[word] += 1

				offset += batch_size

			except sqlite3.Error:
				break

		# Build vocabulary tables as before
		if word_freq:
			# Clear existing data
			def clear_vocabulary(cursor):
				cursor.execute("DELETE FROM search_vocabulary")
				cursor.execute("DELETE FROM search_trigrams")

			self._with_connection(clear_vocabulary)

			# Prepare batch data
			vocab_data = []
			trigram_data = []
			trigram_set = set()

			for word, freq in word_freq.items():
				vocab_data.append((word, freq, len(word)))

				trigrams = self._generate_trigrams(word)
				for trigram in trigrams:
					trigram_key = (trigram, word)
					if trigram_key not in trigram_set:
						trigram_set.add(trigram_key)
						trigram_data.append(trigram_key)

			# Batch insert
			def insert_vocabulary(cursor):
				cursor.executemany(
					"INSERT INTO search_vocabulary (word, frequency, length) VALUES (?, ?, ?)", vocab_data
				)
				cursor.executemany("INSERT INTO search_trigrams (trigram, word) VALUES (?, ?)", trigram_data)

			self._with_connection(insert_vocabulary)

	# Status and Validation Methods

	def _table_exists(self, table_name):
		"""Check if a table exists in the database."""
		try:
			result = self.sql(
				f"SELECT name FROM sqlite_master WHERE type='table' AND name='{table_name}'", read_only=True
			)
			return bool(result)
		except sqlite3.Error:
			return False

	def index_exists(self):
		"""Check if FTS index exists."""
		if not os.path.exists(self.db_path):
			return False

		return self._table_exists("search_fts")

	def drop_index(self):
		"""Drop the search index by removing the database file."""
		if os.path.exists(self.db_path):
			try:
				os.unlink(self.db_path)
			except OSError as e:
				frappe.log_error(f"Failed to remove search index file {self.db_path}: {e}")
				raise

	def is_search_enabled(self):
		"""Override this to enable/disable search"""
		return True

	def raise_if_not_indexed(self):
		"""Raise exception if search index doesn't exist."""
		if not self.index_exists():
			raise SQLiteSearchIndexMissingError("Search index does not exist. Please build the index first.")

	def get_documents(self):
		"""Get all records to be indexed."""
		records = []
		for doctype, config in self.doc_configs.items():
			docs = frappe.qb.get_query(
				doctype, fields=config["fields"], filters=config.get("filters", {})
			).run(as_dict=True)

			for doc in docs:
				doc.doctype = doctype
				if config["modified_field"] != "modified":
					doc.modified = getattr(doc, config["modified_field"], None) or doc.modified
				records.append(doc)

		return records

	def get_documents_paginated(
		self, doctype, limit=1000, last_indexed_modified=None, last_indexed_name=None
	):
		"""Get records for a specific doctype with pagination support."""
		config = self.doc_configs.get(doctype)
		if not config:
			return []

		filters = config.get("filters", {}).copy()
		sort_field = "creation"

		# Ensure cursor fields are included for progress tracking
		fields = config["fields"].copy()
		if sort_field not in fields:
			fields.append(sort_field)
		if "modified" not in fields:
			fields.append("modified")
		if "name" not in fields:
			fields.append("name")

		# Build query with proper ordering and pagination
		# Order by cursor field with name as tie-breaker for stable pagination
		query = frappe.qb.get_query(
			doctype,
			fields=fields,
			filters=filters,
			order_by=f"{sort_field} ASC, name ASC",
			limit=limit,
		)

		# If resuming from a checkpoint, continue from cursor position.
		# Include name tie-breaker to avoid skipping docs with same timestamp.
		if last_indexed_modified:
			Table = frappe.qb.DocType(doctype)
			sort_column = getattr(Table, sort_field)
			if last_indexed_name:
				query = query.where(
					(sort_column > last_indexed_modified)
					| ((sort_column == last_indexed_modified) & (Table.name > last_indexed_name))
				)
			else:
				query = query.where(sort_column > last_indexed_modified)

		docs = query.run(as_dict=True)

		for doc in docs:
			doc.doctype = doctype

		return docs

	def _get_index_progress(self):
		"""Get current indexing progress for all doctypes."""
		try:
			result = self.sql(
				"""
				SELECT doctype, last_indexed_name, last_indexed_modified,
					   total_docs, indexed_docs, batch_size, is_complete,
					   started_at, updated_at, vocabulary_built
				FROM search_index_progress
			""",
				read_only=True,
			)

			progress = {}
			for row in result:
				progress[row["doctype"]] = dict(row)

			return progress
		except sqlite3.Error:
			return {}

	def _initialize_index_progress(self):
		"""Initialize progress tracking for all doctypes."""

		def init_progress(cursor):
			# Clear existing progress
			cursor.execute("DELETE FROM search_index_progress")

			# Initialize progress for each doctype
			for doctype in self.doc_configs.keys():
				# Get total count for this doctype
				config = self.doc_configs[doctype]
				total_count = frappe.qb.get_query(
					doctype, filters=config.get("filters", {}), fields=[{"COUNT": "name", "as": "count"}]
				).run(as_dict=True)[0]["count"]

				cursor.execute(
					"""
					INSERT INTO search_index_progress
					(doctype, total_docs, indexed_docs, batch_size, is_complete, started_at, updated_at, vocabulary_built, last_indexed_modified)
					VALUES (?, ?, 0, 1000, 0, datetime('now'), datetime('now'), 0, ?)
				""",
					(doctype, total_count, "1970-01-01 00:00:00"),
				)

		self._with_connection(init_progress)

	def _update_index_progress(self, doctype, last_indexed_name, last_indexed_modified, indexed_count):
		"""Update progress for a specific doctype."""

		def update_progress(cursor):
			cursor.execute(
				"""
				UPDATE search_index_progress
				SET last_indexed_name = ?,
					last_indexed_modified = ?,
					indexed_docs = indexed_docs + ?,
					updated_at = datetime('now')
				WHERE doctype = ?
			""",
				(last_indexed_name, last_indexed_modified, indexed_count, doctype),
			)

		self._with_connection(update_progress)

	def _mark_doctype_complete(self, doctype):
		"""Mark a doctype as completely indexed."""

		def mark_complete(cursor):
			cursor.execute(
				"""
				UPDATE search_index_progress
				SET is_complete = 1, updated_at = datetime('now')
				WHERE doctype = ?
			""",
				(doctype,),
			)

		self._with_connection(mark_complete)

	def _mark_vocabulary_built(self):
		"""Mark vocabulary as built."""

		def mark_built(cursor):
			cursor.execute("""
				UPDATE search_index_progress
				SET vocabulary_built = 1, updated_at = datetime('now')
			""")

		self._with_connection(mark_built)

	def _is_indexing_complete(self):
		"""Check if all doctypes are completely indexed and vocabulary is built."""
		count = self._get_incomplete_count("is_complete = 0 OR vocabulary_built = 0")
		return count == 0 if count >= 0 else False

	def _get_indexing_progress(self):
		"""Get overall indexing progress across all doctypes."""
		try:
			result = self.sql(
				"""
				SELECT SUM(total_docs) as total_docs, SUM(indexed_docs) as indexed_docs
				FROM search_index_progress
			""",
				read_only=True,
			)

			if result and result[0]:
				total_docs = result[0]["total_docs"] or 0
				indexed_docs = result[0]["indexed_docs"] or 0
				return indexed_docs, total_docs
			return 0, 0
		except sqlite3.Error:
			return 0, 0

	# Private Implementation Methods

	def _execute_search_query(self, fts_query, title_only, filters):
		"""Execute the FTS search query with optional filters."""
		# Build filter conditions
		filter_conditions = []
		filter_params = []

		if filters:
			# Filter names are written into the SQL text, so only index columns may be used.
			columns = {"doc_id", *self.schema["text_fields"], *self.schema["metadata_fields"]}

			# Build filter conditions dynamically
			for field, values in filters.items():
				if not values and isinstance(values, list):
					# If filter is an empty list, it should not match any documents.
					filter_conditions.append("1=0")
					continue

				if not values:  # Skip empty filters
					continue

				if field not in columns:
					# Match nothing rather than drop it: dropping a filter widens the results.
					filter_conditions.append("1=0")
					continue

				# Check if this is a LIKE filter (list with 'LIKE' operator)
				if isinstance(values, list) and len(values) == 2 and values[0] == "LIKE":
					# Handle LIKE filters in format ['LIKE', tag_filters]
					like_values = values[1]
					if isinstance(like_values, list):
						# Multiple LIKE conditions (OR them together)
						like_conditions = []
						for like_val in like_values:
							like_conditions.append(f"{field} LIKE ?")
							filter_params.append(f"%{like_val}%")
						filter_conditions.append(f"({' OR '.join(like_conditions)})")
					else:
						# Single LIKE condition
						filter_conditions.append(f"{field} LIKE ?")
						filter_params.append(f"%{like_values}%")
				elif isinstance(values, list):
					if len(values) == 1:
						filter_conditions.append(f"{field} = ?")
						filter_params.append(values[0])
					else:
						filter_conditions.append(f"{field} IN (SELECT value FROM json_each(?))")
						filter_params.append(json.dumps(values, default=str))
				else:
					filter_conditions.append(f"{field} = ?")
					filter_params.append(values)

		# Combine filter conditions with AND
		filter_clause = ""
		if filter_conditions:
			filter_clause = "AND " + " AND ".join(filter_conditions)

		# Get schema to build dynamic SELECT fields
		text_fields = self.schema["text_fields"]
		metadata_fields = self.schema["metadata_fields"]

		# Build SELECT clause with all fields
		select_fields = []

		# Add title highlighting
		title_field = "title" if "title" in text_fields else text_fields[0] if text_fields else "doc_id"
		title_column_index = self._get_text_field_column_index(title_field)
		if title_column_index is not None:
			select_fields.append(f"highlight(search_fts, {title_column_index}, '<mark>', '</mark>') as title")
		else:
			select_fields.append(f"{title_field} as title")

		# Add content snippet or highlighting
		if not title_only and "content" in text_fields:
			content_index = self._get_text_field_column_index("content")
			select_fields.append(
				f"snippet(search_fts, {content_index}, '<mark>', '</mark>', '...', ?) as content"
			)
		elif "content" in text_fields:
			select_fields.append("content")

		# Add all other fields
		for field in metadata_fields:
			if field != "doc_id":  # Already handled above
				select_fields.append(field)

		# Add scoring fields
		select_fields.extend(["bm25(search_fts) as bm25_score", f"{title_field} as original_title"])

		select_clause = ",\n                    ".join(select_fields)

		candidate_limit = max(MAX_SEARCH_RESULTS, MAX_RERANK_CANDIDATES)

		if title_only:
			sql = f"""
                SELECT
                    doc_id,
                    {select_clause}
                FROM search_fts
                WHERE search_fts MATCH ?
                AND {title_field} MATCH ?
                {filter_clause}
                ORDER BY bm25_score
                LIMIT ?
            """
			return self.sql(sql, (fts_query, fts_query, *filter_params, candidate_limit), read_only=True)
		else:
			params = []
			if "content" in text_fields:
				params.append(SNIPPET_LENGTH)
			params.extend([fts_query, *filter_params, candidate_limit])

			sql = f"""
                SELECT
                    doc_id,
                    {select_clause}
                FROM search_fts
                WHERE search_fts MATCH ?
                {filter_clause}
                ORDER BY bm25_score
                LIMIT ?
            """
			return self.sql(sql, params, read_only=True)

	def _process_search_results(self, raw_results, query):
		"""Process search results with scoring."""
		processed_results = []
		query_words = query.split()

		# Get schema configuration
		text_fields = self.schema["text_fields"]
		metadata_fields = self.schema["metadata_fields"]

		# 1-based ranking
		for original_rank, row in enumerate(raw_results, 1):
			# Apply advanced heuristics scoring
			score = self._calculate_advanced_score(row, query, query_words)

			# Build result dynamically based on schema
			result = {
				"id": row["doc_id"],
				"score": score,
				"original_rank": original_rank,
				"bm25_score": row["bm25_score"],
			}

			# Add text fields
			for field in text_fields:
				result[field] = row[field] if field in row.keys() else ""

			# Add metadata fields
			for field in metadata_fields:
				if field == "owner":
					# Map owner to author for backward compatibility
					result["author"] = row["owner"] if "owner" in row.keys() else ""
				else:
					result[field] = row[field] if field in row.keys() else None

			processed_results.append(result)

		# Sort by custom score (descending - higher is better)
		processed_results.sort(
			key=lambda x: (
				-x["score"],
				x["bm25_score"] if x["bm25_score"] is not None else float("inf"),
				x["original_rank"],
			)
		)

		# Add modified ranking after custom scoring
		for i, result in enumerate(processed_results):
			result["modified_rank"] = i + 1

		return processed_results[:MAX_SEARCH_RESULTS]

	def get_scoring_pipeline(self):
		"""
		Return the scoring pipeline, a list of methods to calculate the final score.
		Each method in the list should accept either (row, query) or (row, query, query_words)
		and return a float. The final score is the product of all values returned by the pipeline methods.
		Subclasses can override this to customize the scoring logic.
		"""
		pipeline = [
			self._get_base_score,
			self._get_title_boost,
		]

		# Only add recency boost if modified is available in the schema
		if "modified" in self.schema["metadata_fields"]:
			pipeline.append(self._get_recency_boost)

		# Automatically discover and add decorated scoring functions
		for attr_name in dir(self):
			attr = getattr(self, attr_name)
			if callable(attr) and hasattr(attr, "_is_scoring_function"):
				pipeline.append(attr)

		return pipeline

	def _calculate_advanced_score(self, row, query, query_words):
		"""
		Calculate the final score by executing the scoring pipeline.
		The final score is the product of all scores returned by the pipeline methods.
		"""
		pipeline = self.get_scoring_pipeline()
		final_score = 1.0

		for scoring_method in pipeline:
			# Check method signature to determine how to call it
			sig = inspect.signature(scoring_method)
			params = list(sig.parameters.keys())

			# Skip 'self' parameter
			if params and params[0] == "self":
				params = params[1:]

			# Call method based on its signature
			if len(params) >= 3 or "query_words" in params:
				# Method accepts query_words parameter
				final_score *= scoring_method(row, query, query_words)
			else:
				# Method only accepts row and query
				final_score *= scoring_method(row, query)

		return final_score

	def _get_base_score(self, row, query):
		"""Calculate the base score from BM25."""
		bm25_score = row["bm25_score"]
		if bm25_score is None:
			return 0.5

		# FTS5 BM25 is better when smaller, so don't normalize with abs().
		# Clamp non-positive scores to a strong base to avoid unstable boosts.
		if bm25_score <= 0:
			return 1.0

		return 1.0 / (1.0 + bm25_score)

	def _get_title_boost(self, row, query, query_words):
		"""Calculate the title matching boost based on percentage of words matched."""
		original_title = (row["original_title"] or "").lower()
		query_lower = query.lower()
		title_tokens = set(re.findall(r"\w+", original_title))

		# Check for exact phrase match first (highest boost)
		if query_lower in original_title:
			return TITLE_EXACT_MATCH_BOOST

		# Calculate percentage of query words that match in title
		if not query_words:
			return 1.0

		matched_words = 0
		for word in query_words:
			if word.lower() in title_tokens:
				matched_words += 1

		if matched_words == 0:
			return 1.0

		# Calculate match percentage
		match_percentage = matched_words / len(query_words)

		# Scale the boost between TITLE_PARTIAL_MATCH_BOOST (2.0) and TITLE_EXACT_MATCH_BOOST (5.0)
		# based on the percentage of words matched
		min_boost = TITLE_PARTIAL_MATCH_BOOST  # 2.0
		max_boost = TITLE_EXACT_MATCH_BOOST  # 5.0

		# Linear interpolation: boost = min_boost + (max_boost - min_boost) * match_percentage
		boost = min_boost + (max_boost - min_boost) * match_percentage

		return boost

	def _get_recency_boost(self, row, query):
		"""Calculate the time-based recency boost."""
		# Return neutral boost if modified is not available
		if "modified" not in row or row["modified"] is None:
			return 1.0

		current_time = time.time()
		doc_timestamp = row["modified"]
		hours_old = (current_time - doc_timestamp) / 3600
		days_old = hours_old / 24

		if hours_old <= 24:
			return RECENT_HOURS_BOOST
		if days_old <= 7:
			return RECENT_WEEK_BOOST
		if days_old <= 30:
			return RECENT_MONTH_BOOST
		if days_old <= 90:
			return RECENT_QUARTER_BOOST

		# Older documents get linear decay
		days_beyond_90 = days_old - 90
		return max(MIN_RECENCY_BOOST, RECENT_QUARTER_BOOST - (days_beyond_90 * RECENCY_DECAY_RATE))

	def _get_text_field_column_index(self, field_name):
		"""Get the 1-based column index of a text field in the FTS table."""
		try:
			# FTS table columns are doc_id, then text_fields...
			# So index is 1 (for doc_id) + index in text_fields list
			return 1 + self.schema["text_fields"].index(field_name)
		except ValueError:
			return None

	# Spelling Correction Methods

	def _expand_query_with_corrections(self, query):
		"""Expand query with spelling corrections."""
		words = query.strip().split()
		expanded_terms = []
		corrections = {}

		for word in words:
			similar_words = self._find_similar_words(word)
			if similar_words and similar_words[0] != word:
				# Replace the misspelled word with the corrected word
				corrected_word = similar_words[0]
				expanded_terms.append(corrected_word)
				corrections[word] = corrected_word
			else:
				expanded_terms.append(word)

		expanded_query = " ".join(expanded_terms)
		return expanded_query, corrections if corrections else None

	def _find_similar_words(
		self, word, max_suggestions=MAX_SPELLING_SUGGESTIONS, min_similarity=MIN_SIMILARITY_THRESHOLD
	):
		"""Find similar words using indexed trigram similarity - much faster!"""
		import difflib

		word = word.lower()
		if len(word) < MIN_WORD_LENGTH:
			return []

		word_trigrams = self._generate_trigrams(word)
		word_length = len(word)

		try:
			# Find candidate words that share trigrams (MUCH faster than checking all words)
			placeholders = ",".join("?" * len(word_trigrams))
			candidates = self.sql(
				f"""
                SELECT t.word, v.frequency, v.length, COUNT(*) as shared_trigrams
                FROM search_trigrams t
                JOIN search_vocabulary v ON t.word = v.word
                WHERE t.trigram IN ({placeholders})
                    AND ABS(v.length - ?) <= ?  -- Length filter for efficiency
                GROUP BY t.word, v.frequency, v.length
                HAVING shared_trigrams >= 1  -- Must share at least 1 trigram
                ORDER BY shared_trigrams DESC, v.frequency DESC
            """,
				(*word_trigrams, word_length, MAX_EDIT_DISTANCE),
				read_only=True,
			)
		except sqlite3.Error:
			return []

		similarities = []
		word_trigram_set = set(word_trigrams)

		for candidate_word, freq, candidate_length, _ in candidates:
			# Quick length-based filter
			if abs(candidate_length - word_length) > MAX_EDIT_DISTANCE:
				continue

			candidate_trigrams = set(self._generate_trigrams(candidate_word))

			# Jaccard similarity for trigrams
			intersection = len(word_trigram_set & candidate_trigrams)
			union = len(word_trigram_set | candidate_trigrams)
			trigram_similarity = intersection / union if union > 0 else 0

			# Skip if trigram similarity is too low
			if trigram_similarity < 0.3:
				continue

			# Sequence similarity for additional accuracy (only for promising candidates)
			seq_similarity = difflib.SequenceMatcher(None, word, candidate_word).ratio()

			# Combined similarity with frequency boost
			combined_similarity = (
				trigram_similarity * SIMILARITY_TRIGRAM_WEIGHT + seq_similarity * SIMILARITY_SEQUENCE_WEIGHT
			)
			frequency_boost = min(
				MAX_FREQUENCY_BOOST, 1.0 + (freq / FREQUENCY_BOOST_FACTOR)
			)  # Slight boost for common words
			final_score = combined_similarity * frequency_boost

			if final_score >= min_similarity:
				similarities.append((candidate_word, final_score))

		# Sort by similarity and return top suggestions
		similarities.sort(key=lambda x: x[1], reverse=True)
		return [word for word, score in similarities[:max_suggestions]]

	# Database and Infrastructure Methods

	def _get_connection(self, read_only=False):
		"""Get SQLite connection with FTS5 support and performance optimizations."""
		try:
			conn = sqlite3.connect(self.db_path)
			conn.row_factory = sqlite3.Row

			# Apply performance optimizations
			cursor = conn.cursor()
			self._set_pragmas(cursor, read_only)

			# Test the connection
			cursor.execute("SELECT 1")
			return conn
		except sqlite3.Error as e:
			frappe.log_error(f"Failed to connect to search database: {e}")
			raise SQLiteSearchIndexMissingError(f"Search database connection failed: {e}") from e

	def _set_pragmas(self, cursor, is_read=False):
		"""Set SQLite performance pragmas."""
		cursor.execute(f"PRAGMA busy_timeout = {DEFAULT_BUSY_TIMEOUT_SECONDS * 1000};")
		cursor.execute("PRAGMA journal_mode = WAL;")  # Write-Ahead Logging for concurrency
		cursor.execute("PRAGMA synchronous = NORMAL;")  # Better performance vs FULL
		cursor.execute("PRAGMA cache_size = -8192;")  # 8MB cache
		cursor.execute("PRAGMA temp_store = MEMORY;")  # Memory temp storage
		if is_read:
			cursor.execute("PRAGMA query_only = 1;")  # Read-only optimization

	def _with_connection(self, callback, read_only=False):
		"""Execute a callback with a managed database connection.

		Args:
		    callback: Function that takes (cursor) and performs database operations
		    read_only: Whether the connection is read-only

		Returns:
		    The return value of the callback, if any
		"""
		conn = self._get_connection(read_only=read_only)
		try:
			cursor = conn.cursor()
			result = callback(cursor)
			if not read_only:
				conn.commit()
			return result
		finally:
			conn.close()

	def _ensure_fts_table(self):
		"""Create FTS table and related tables if they don't exist."""
		# Get schema from subclass
		text_fields = self.schema["text_fields"]
		metadata_fields = self.schema["metadata_fields"]
		tokenizer = self.schema["tokenizer"]

		def create_tables(cursor):
			fresh = not cursor.execute(
				"SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'search_fts'"
			).fetchone()

			# Create the FTS table with dynamic columns
			cursor.execute(f"""
                CREATE VIRTUAL TABLE IF NOT EXISTS search_fts USING fts5(
                    doc_id UNINDEXED,
                    {", ".join([f"{field}" for field in text_fields])},
                    {", ".join([f"{field} UNINDEXED" for field in metadata_fields])},
                    tokenize="{tokenizer}"
                )
            """)

			# An empty map would miss an existing index's rows; refresh_row_map maps those after migrate.
			if fresh:
				cursor.execute(ROW_MAP_DDL)

			# Create the vocabulary and trigram tables
			cursor.execute("""
                CREATE TABLE IF NOT EXISTS search_vocabulary (
                    word TEXT PRIMARY KEY,
                    frequency INTEGER DEFAULT 1,
                    length INTEGER
                )
            """)

			cursor.execute("""
                CREATE TABLE IF NOT EXISTS search_trigrams (
                    trigram TEXT,
                    word TEXT,
                    PRIMARY KEY (trigram, word)
                )
            """)

			# Create the index progress tracking table
			cursor.execute("""
                CREATE TABLE IF NOT EXISTS search_index_progress (
                    id INTEGER PRIMARY KEY,
                    doctype TEXT,
                    last_indexed_name TEXT,
                    last_indexed_modified TEXT,
                    total_docs INTEGER DEFAULT 0,
                    indexed_docs INTEGER DEFAULT 0,
                    batch_size INTEGER DEFAULT 1000,
                    is_complete BOOLEAN DEFAULT 0,
                    started_at DATETIME,
                    updated_at DATETIME,
                    vocabulary_built BOOLEAN DEFAULT 0
                )
            """)

			# Index for fast trigram lookups
			cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_trigram_lookup ON search_trigrams(trigram)
            """)

			# Index for progress tracking lookups
			cursor.execute("""
                CREATE INDEX IF NOT EXISTS idx_progress_doctype ON search_index_progress(doctype)
            """)

			# Queue table for indexing docs later
			cursor.execute("""
				CREATE TABLE IF NOT EXISTS search_index_queue (
					doc_id TEXT PRIMARY KEY
				)
			""")

		self._with_connection(create_tables)

	def _index_documents(self, documents):
		"""Bulk index documents into SQLite FTS."""
		if not documents:
			return

		# Get schema configuration to build dynamic insert SQL
		text_fields = self.schema["text_fields"]
		metadata_fields = self.schema["metadata_fields"]

		# Always add doc_id as first field (required for FTS)
		all_fields = ["doc_id", *text_fields, *metadata_fields]
		placeholders = ",".join(["?" for _ in all_fields])
		field_names = ",".join(all_fields)

		insert_sql = f"""
            INSERT INTO search_fts ({field_names})
            VALUES ({placeholders})
        """

		# Process documents in chunks to prevent memory issues with large datasets
		chunk_size = 1000

		def index_chunks(cursor):
			for i in range(0, len(documents), chunk_size):
				chunk = documents[i : i + chunk_size]
				doc_ids_to_delete = []
				values_to_insert = []

				for doc in chunk:
					# Validate document has required fields
					if not doc.get("doctype") or not doc.get("name"):
						self._warn_invalid_document(doc, "missing doctype/name")
						continue

					# Validate text fields are present
					missing_text_fields = []
					for field in text_fields:
						if field not in doc or doc[field] is None:
							missing_text_fields.append(field)

					if missing_text_fields:
						self._warn_missing_text_fields(
							doc.get("doctype", ""), doc.get("name", ""), missing_text_fields
						)
						continue

					# Build values tuple dynamically based on schema
					values = []
					doc_id = None
					for field in all_fields:
						# Build doc_id automatically from doctype:name
						if field == "doc_id":
							doc_id = doc.get("id") or f"{doc.get('doctype', '')}:{doc.get('name', '')}"
							values.append(doc_id)
						else:
							values.append(strip_surrogates(doc.get(field, "")))

					doc_ids_to_delete.append(doc_id)

					values_to_insert.append(tuple(values))

				# Delete existing rows for these doc_ids first
				if doc_ids_to_delete:
					self._delete_rows(cursor, doc_ids_to_delete)

				# Insert the chunk
				if values_to_insert:
					self._insert_rows(cursor, insert_sql, values_to_insert)

		self._with_connection(index_chunks)

	def _clear_rows(self, cursor):
		cursor.execute("DELETE FROM search_fts")
		if self._tracks_rows(cursor):
			cursor.execute("DELETE FROM search_fts_rows")

	def refresh_row_map(self):
		"""Rebuild the row map from the index, creating it for an index built without one.

		Runs after every migrate, so rows an app patch rewrote with its own SQL are mapped again.
		"""

		def refresh(cursor):
			# One write transaction from the start: indexing must never see the map empty.
			cursor.execute("BEGIN IMMEDIATE")
			cursor.execute(ROW_MAP_DDL)
			cursor.execute("DELETE FROM search_fts_rows")
			cursor.execute("INSERT INTO search_fts_rows SELECT doc_id, rowid FROM search_fts")

		self._with_connection(refresh)

	def _tracks_rows(self, cursor):
		return bool(
			cursor.execute(
				"SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'search_fts_rows'"
			).fetchone()
		)

	def _delete_rows(self, cursor, doc_ids):
		"""Delete the index rows of these documents.

		Ids are bound as one JSON value: a batch can outnumber SQLite's limit on bound variables.
		"""
		doc_ids_json = json.dumps(doc_ids)
		if not self._tracks_rows(cursor):
			cursor.execute(
				"DELETE FROM search_fts WHERE doc_id IN (SELECT value FROM json_each(?))", (doc_ids_json,)
			)
			return

		# Rows an app deletes or rewrites with its own SQL leave stale entries whose rowid can be
		# reused, so doc_id is checked too.
		cursor.execute(
			"""DELETE FROM search_fts
			WHERE rowid IN (
				SELECT row FROM search_fts_rows WHERE doc_id IN (SELECT value FROM json_each(?))
			)
			AND doc_id IN (SELECT value FROM json_each(?))""",
			(doc_ids_json, doc_ids_json),
		)
		cursor.execute(
			"DELETE FROM search_fts_rows WHERE doc_id IN (SELECT value FROM json_each(?))", (doc_ids_json,)
		)

	def _insert_rows(self, cursor, insert_sql, values):
		"""Insert index rows, and map each to its document."""
		if not self._tracks_rows(cursor):
			cursor.executemany(insert_sql, values)
			return

		# New rows get rowids above the current highest, so that range is exactly this insert.
		last = cursor.execute("SELECT max(rowid) FROM search_fts").fetchone()[0] or 0
		cursor.executemany(insert_sql, values)
		cursor.execute(
			"INSERT INTO search_fts_rows SELECT doc_id, rowid FROM search_fts WHERE rowid > ?", (last,)
		)

	def index_doc(self, doctype, docname):
		"""Index a single document."""
		self.raise_if_not_indexed()
		# add the document in the queue table, handled later by a background job "index_docs_in_queue"
		if frappe.db.exists(doctype, docname):
			self._ensure_fts_table()
			self.add_to_queue(f"{doctype}:{docname}")

	def add_to_queue(self, doc_id):
		"""Add a doc_id to the indexing queue."""
		# One entry per doc_id, given a new rowid even when already queued: a run deletes only the
		# rowids it read, so a document saved again mid-run stays queued for the next run.
		self.sql(
			"""INSERT OR REPLACE INTO search_index_queue (rowid, doc_id)
			VALUES ((SELECT ifnull(max(rowid), 0) + 1 FROM search_index_queue), ?)""",
			(doc_id,),
			commit=True,
		)

	def remove_doc(self, doctype, docname):
		"""Remove a single document from the index."""
		self.raise_if_not_indexed()
		doc_id = f"{doctype}:{docname}"
		self._with_connection(lambda cursor: self._delete_rows(cursor, [doc_id]))
		self.sql("DELETE FROM search_index_queue WHERE doc_id = ?", (doc_id,), commit=True)

	# Utility Methods

	def _update_progress(self, message, progress, total=100, absolute=True):
		"""Update progress bar only if not running in a web request context or tests."""
		if not hasattr(frappe.local, "request") and not frappe.flags.in_test:
			update_progress_bar(message, progress, total, absolute=absolute)

	def _validate_config(self):
		"""Validate document configuration at startup."""
		metadata_fields = self.schema["metadata_fields"]

		for doctype, config in self.doc_configs.items():
			# Validate that all specified fields are present in the 'fields' list
			fields_to_check = ["content_field", "title_field"]
			if "modified" in metadata_fields:
				fields_to_check.append("modified_field")

			for field_key in fields_to_check:
				field_value = config.get(field_key)
				if field_value and field_value not in config["fields"]:
					raise ValueError(
						f"{field_key.replace('_', ' ').title()} '{field_value}' not found in 'fields' list for Doctype '{doctype}'"
					)

	def _empty_search_result(self, title_only=False, filters=None):
		"""Return empty search result structure."""
		return {
			"results": [],
			"summary": {
				"total_matches": 0,
				"filtered_matches": 0,
				"duration": 0,
				"returned_matches": 0,
				"corrected_words": None,
				"corrected_query": None,
				"title_only": title_only,
				"applied_filters": filters or {},
			},
		}

	def _get_db_path(self, is_temp=False):
		"""Get the path for the SQLite FTS database."""
		site_path = frappe.get_site_path()
		db_path = os.path.join(site_path, self.db_name)
		if is_temp:
			return db_path.replace(".db", ".temp.db")
		return db_path

	def _prepare_fts_query(self, query):
		"""Prepare query for FTS5 with proper escaping and operators."""
		query = query.strip()
		if not query:
			return ""

		# Simple query - split into terms and add wildcards for partial matching
		terms = query.split()
		fts_terms = []

		for term in terms:
			# Escape special FTS5 characters
			term = term.replace('"', '""')
			# Add wildcard for prefix matching
			if len(term) > MIN_WORD_LENGTH - 1:
				fts_terms.append(f'"{term}"*')
			else:
				fts_terms.append(f'"{term}"')

		return " ".join(fts_terms)

	def sql(self, query, params=None, read_only=False, commit=False):
		"""Execute a SQL query on the search database."""
		conn = self._get_connection(read_only=read_only)
		try:
			cursor = conn.cursor()
			cursor.execute(query, params or [])

			if read_only:
				return cursor.fetchall()

			if commit:
				conn.commit()

			# For write operations, we might not need to return anything,
			# but returning the cursor could be useful for getting rowcount, etc.
			return cursor
		finally:
			conn.close()

	def prepare_document(self, doc):
		"""Prepare a document for indexing by validating and transforming it."""
		is_valid, config = self._validate_document_for_indexing(doc)
		if not is_valid:
			return None

		document = {
			"id": f"{doc.doctype}:{doc.name}",
			"doctype": doc.doctype,
			"name": doc.name,
		}

		self._add_text_fields_to_document(document, doc, config)
		self._add_metadata_fields_to_document(document, doc, config)

		return document

	def _validate_document_for_indexing(self, doc):
		"""Run all validation checks for a document before indexing."""
		if not hasattr(doc, "doctype") or not doc.doctype:
			self._warn_missing_doctype(doc)
			return False, None

		if not hasattr(doc, "name") or not doc.name:
			self._warn_missing_name(doc.doctype)
			return False, None

		config = self.doc_configs.get(doc.doctype)
		if not config:
			return False, None

		text_fields = self.schema["text_fields"]

		# Validate title field
		if "title" in text_fields:
			title_field = config.get("title_field")
			if title_field and (not hasattr(doc, title_field) or getattr(doc, title_field, None) is None):
				self._warn_missing_title_field(doc.doctype, doc.name, title_field)
				return False, None

		# Validate content field
		if "content" in text_fields:
			content_field = config["content_field"]
			if not hasattr(doc, content_field) or getattr(doc, content_field, None) is None:
				self._warn_missing_content_field(doc.doctype, doc.name, content_field)
				return False, None

		return True, config

	def _add_text_fields_to_document(self, document, doc, config):
		"""Populate text fields in the document for indexing."""
		text_fields = self.schema["text_fields"]
		title_field = config.get("title_field")
		content_field = config["content_field"]

		for field in text_fields:
			if field == "title":
				if title_field:
					raw_title = getattr(doc, title_field, "") or ""
					document["title"] = self._process_content(raw_title)
				else:
					document["title"] = ""  # No title field configured
			elif field == "content":
				raw_content = getattr(doc, content_field, "") or ""
				document["content"] = self._process_content(raw_content)
			else:
				# Handle other custom text fields
				raw_text = getattr(doc, field, "")
				document[field] = self._process_content(raw_text)

	def _add_metadata_fields_to_document(self, document, doc, config):
		"""Populate metadata fields in the document for indexing."""
		metadata_fields = self.schema["metadata_fields"]

		for field in metadata_fields:
			if field in document:  # Skip already populated fields (id, doctype, name)
				continue

			if field == "modified":
				modified_field = config["modified_field"]
				modified_value = getattr(doc, modified_field, None)
				if modified_value:
					if not isinstance(modified_value, datetime.datetime):
						modified_value = frappe.utils.get_datetime(modified_value)
					document["modified"] = modified_value.timestamp()
				continue

			# Handle other metadata fields with potential mapping
			field_mappings = config.get("field_mappings", {})
			actual_field = field_mappings.get(field, field)
			value = getattr(doc, actual_field, None)

			# Convert Mock objects to strings to avoid database errors
			if value is not None and hasattr(value, "_mock_name"):
				value = str(value)

			document[field] = value

	def _process_content(self, content):
		"""Process content to remove HTML tags, links, and images for better indexing quality."""
		if not content:
			return ""

		from bs4 import BeautifulSoup

		# Convert to string in case it's a Mock object or other type
		content = str(content)

		soup = BeautifulSoup(content, "html.parser")

		# Extract text content from links before removing HTML tags
		for link in soup.find_all("a"):
			link_text = link.get_text().strip()
			if link_text:
				link.replace_with(link_text)
			else:
				link.replace_with("[link]")

		text = soup.get_text(separator=" ").strip()  # remove tags
		text = re.sub(r"https?://[^\s]+", "[link]", text)  # replace standalone links
		text = re.sub(r"\s+", " ", text).strip()  # normalize whitespace
		text = strip_surrogates(text)  # drop/repair UTF-16 surrogate code points
		return text

	def _generate_trigrams(self, word):
		"""Generate trigrams for a word for fuzzy matching."""
		word = f"  {word.lower()}  "  # Add padding
		return [word[i : i + 3] for i in range(len(word) - 2)]

	def _print_warning_summary(self):
		"""Print a summary of warnings collected during indexing."""
		if not self.warnings:
			return

		print("\n" + "=" * 60)
		print("SEARCH INDEX BUILD WARNINGS")
		print("=" * 60)

		# Group warnings by type
		warning_groups: dict[WarningType, list[IndexWarning]] = {}
		for warning in self.warnings:
			warning_groups.setdefault(warning.type, []).append(warning)

		# Define display names for warning types
		type_display_names = {
			WarningType.INVALID_DOCUMENT: "Invalid Documents",
			WarningType.MISSING_TEXT_FIELDS: "Missing Text Fields",
			WarningType.MISSING_CONTENT_FIELD: "Missing Content Field",
			WarningType.MISSING_TITLE_FIELD: "Missing Title Field",
			WarningType.MISSING_DOCTYPE: "Missing Document Type",
			WarningType.MISSING_NAME: "Missing Document Name",
			WarningType.OTHER: "Other Issues",
		}

		# Print grouped warnings
		for warning_type, warnings in warning_groups.items():
			display_name = type_display_names.get(warning_type, warning_type.value.title())
			print(f"\n{display_name} ({len(warnings)} warnings):")
			print("-" * 50)

			for warning in warnings[:5]:  # Show first 5 warnings of each type
				print(f"  • {warning.message}")

			if len(warnings) > 5:
				print(f"  ... and {len(warnings) - 5} more")

		print(f"\nTotal warnings: {len(self.warnings)}")
		print("=" * 60)

	# Warning helper methods (utility functions)

	def _add_warning(self, warning_type: WarningType, message: str, **kwargs):
		"""Add a structured warning to the warnings list."""
		warning = IndexWarning(type=warning_type, message=message, **kwargs)
		self.warnings.append(warning)

	def _warn_invalid_document(self, doc: dict, reason: str):
		"""Add warning for invalid document."""
		self._add_warning(
			WarningType.INVALID_DOCUMENT,
			f"Skipping document with {reason}: {doc}",
			doctype=doc.get("doctype"),
			docname=doc.get("name"),
		)

	def _warn_missing_text_fields(self, doctype: str, docname: str, missing_fields: list):
		"""Add warning for missing text fields."""
		self._add_warning(
			WarningType.MISSING_TEXT_FIELDS,
			f"Document {doctype}:{docname} missing text fields: {missing_fields}",
			doctype=doctype,
			docname=docname,
			missing_fields=missing_fields,
		)

	def _warn_missing_content_field(self, doctype: str, docname: str, field: str):
		"""Add warning for missing content field."""
		self._add_warning(
			WarningType.MISSING_CONTENT_FIELD,
			f"Document {doctype}:{docname} missing content field '{field}'",
			doctype=doctype,
			docname=docname,
			field=field,
		)

	def _warn_missing_title_field(self, doctype: str, docname: str, field: str):
		"""Add warning for missing title field."""
		self._add_warning(
			WarningType.MISSING_TITLE_FIELD,
			f"Document {doctype}:{docname} missing title field '{field}'",
			doctype=doctype,
			docname=docname,
			field=field,
		)

	def _warn_missing_doctype(self, doc: Any):
		"""Add warning for missing doctype."""
		self._add_warning(
			WarningType.MISSING_DOCTYPE,
			f"Document missing doctype: {doc}",
			docname=getattr(doc, "name", None),
		)

	def _warn_missing_name(self, doctype: str):
		"""Add warning for missing name."""
		self._add_warning(WarningType.MISSING_NAME, f"Document missing name: {doctype}", doctype=doctype)

	def get_warning_statistics(self) -> dict[str, Any]:
		"""Get warning statistics for programmatic use."""
		if not self.warnings:
			return {"total": 0, "by_type": {}}

		stats = {"total": len(self.warnings), "by_type": {}}

		for warning in self.warnings:
			warning_type = warning.type.value
			if warning_type not in stats["by_type"]:
				stats["by_type"][warning_type] = {"count": 0, "examples": []}

			stats["by_type"][warning_type]["count"] += 1

			# Keep a few examples
			if len(stats["by_type"][warning_type]["examples"]) < 3:
				stats["by_type"][warning_type]["examples"].append(
					{
						"message": warning.message,
						"doctype": warning.doctype,
						"docname": warning.docname,
						"field": warning.field,
						"missing_fields": warning.missing_fields,
					}
				)

		return stats


# Module-level Functions for background tasks


def build_index_if_not_exists():
	"""Build index if it doesn't exist or continue if temp DB exists.

	Called by scheduler every 3 hours to continue incomplete builds.
	"""
	search_classes = get_search_classes()

	for SearchClass in search_classes:
		search = SearchClass()
		if not search.is_search_enabled():
			continue

		# Check if a temp DB exists (incomplete build from previous run)
		temp_db_path = search._get_db_path(is_temp=True)
		if os.path.exists(temp_db_path):
			# Continue the incomplete build
			print(f"{SearchClass.__name__}: Found temp DB, continuing build...")
			build_index(SearchClass, force=True, is_continuation=True)
		elif not search.index_exists():
			# No index exists, start fresh build
			print(f"{SearchClass.__name__}: No index exists, starting fresh build...")
			build_index(SearchClass, force=False)


def build_index(
	SearchClass: type[SQLiteSearch] | None = None,
	search_class_path: str | None = None,
	force: bool = False,
	is_continuation: bool = False,
):
	"""Build search index for SearchClass"""
	if not SearchClass and not search_class_path:
		raise ValueError("Either SearchClass or search_class_path must be provided")

	if search_class_path:
		SearchClass = frappe.get_attr(search_class_path)

	search = SearchClass()
	if not search.is_search_enabled():
		return

	if search.index_exists() and not force:
		return

	if is_continuation:
		print(f"{SearchClass.__name__}: Continuing incremental index build...")
	else:
		print(f"{SearchClass.__name__}: Index does not exist or force=True, building...")

	try:
		with filelock(_build_lock_name(SearchClass), timeout=0):
			search.build_index(is_continuation=is_continuation)
	except LockTimeoutError:
		print(f"{SearchClass.__name__}: another build is already running, skipping.")


def _build_lock_name(SearchClass: type[SQLiteSearch]) -> str:
	"""One lock per search class. A fresh build deletes any temporary database it finds, so two
	of them on one class would delete each other's work."""
	return f"search_index_{SearchClass.__module__}.{SearchClass.__name__}"


def _enqueue_index_job(search_class_path: str, is_continuation: bool = False):
	"""Enqueue a search index build job.

	Args:
	    search_class_path: Full path to the search class (e.g., 'module.ClassName')
	    is_continuation: Whether this is a continuation of an incomplete build
	"""
	job_id = f"{search_class_path}_continuation" if is_continuation else search_class_path
	job_type = "continuation" if is_continuation else "fresh build"
	print(f"Enqueuing {job_type} for {search_class_path}.build_index")

	# timeout for 2 hour 10 minutes to account for job queue delays
	timeout = 2 * 60 * 60 + 10 * 60

	enqueue_kwargs = {
		"queue": "long",
		"job_id": job_id,
		"deduplicate": True,
		"search_class_path": search_class_path,
		"force": True,
		"is_continuation": is_continuation,
		"timeout": timeout,
	}

	frappe.enqueue("frappe.search.sqlite_search.build_index", **enqueue_kwargs)


def build_index_in_background():
	"""Enqueue index building in background.

	Called after migrate to start/continue index building.
	"""
	search_classes = get_search_classes()
	for SearchClass in search_classes:
		search = SearchClass()
		if not search.is_search_enabled():
			continue

		search_class_path = f"{SearchClass.__module__}.{SearchClass.__name__}"

		# Check if a temp DB exists (incomplete build from previous run)
		temp_db_path = search._get_db_path(is_temp=True)
		if os.path.exists(temp_db_path):
			# Continue the incomplete build
			_enqueue_index_job(search_class_path, is_continuation=True)
		elif not search.index_exists():
			# No index exists, start fresh build
			_enqueue_index_job(search_class_path, is_continuation=False)
		else:
			print(f"Index for {search_class_path} already exists")
			try:
				search.refresh_row_map()
			except (sqlite3.Error, SQLiteSearchIndexMissingError):
				# An index problem must not fail migrate; re-indexing keeps reading the whole index.
				frappe.log_error(title=f"Could not map the rows of {search_class_path}")


def update_doc_index(doc: Document, method=None):
	search_classes = get_search_classes()

	for SearchClass in search_classes:
		if not _may_index(SearchClass, doc.doctype):
			continue

		search = SearchClass()

		if doc.doctype not in search.doc_configs:
			continue

		if not (search.is_search_enabled() and search.index_exists()):
			continue

		for doctype, config in search.doc_configs.items():
			if doc.doctype == doctype:
				fields = config.get("fields", [])
				if not fields:
					continue

				any_field_changed = any(doc.has_value_changed(field) for field in fields)
				if any_field_changed:
					try:
						search.index_doc(doctype, doc.name)
					except Exception:
						frappe.log_error(
							title="SQLite Search Index Update Error",
							message=f"Failed to update index for {doctype}:{doc.name} in {search.__class__.__name__}",
						)


def delete_doc_index(doc: Document, method=None):
	search_classes = get_search_classes()

	for SearchClass in search_classes:
		if not _may_index(SearchClass, doc.doctype):
			continue

		search = SearchClass()

		if doc.doctype not in search.doc_configs:
			continue

		if not (search.is_search_enabled() and search.index_exists()):
			continue

		for doctype, config in search.doc_configs.items():
			if doc.doctype == doctype:
				fields = config.get("fields", [])
				if not fields:
					continue

				try:
					# Remove the document from the index
					search.remove_doc(doctype, doc.name)
				except Exception:
					frappe.log_error(
						title="SQLite Search Index Delete Error",
						message=f"Failed to remove index for {doctype}:{doc.name} in {search.__class__.__name__}",
					)


def get_search_classes() -> list[type[SQLiteSearch]]:
	module_paths = frappe.get_hooks("sqlite_search")
	search_classes = [frappe.get_attr(path) for path in module_paths]

	for search_class in search_classes:
		# validate if search classes extend from SQLiteSearch
		if not issubclass(search_class, SQLiteSearch):
			raise TypeError(f"Search class {search_class.__name__} must extend SQLiteSearch")

	return search_classes


def _may_index(search_class: type[SQLiteSearch], doctype: str) -> bool:
	"""False if the class-level doctypes exclude `doctype`.

	Building the class may read tables migrate has not synced."""
	indexable = getattr(search_class, "INDEXABLE_DOCTYPES", None)
	return not isinstance(indexable, dict) or not indexable or doctype in indexable


# Called by scheduler every 5 minutes to process indexing queue
def index_docs_in_queue():
	"""Process documents in the indexing queue."""
	search_classes = get_search_classes()

	for SearchClass in search_classes:
		search = SearchClass()
		if not (search.is_search_enabled() and search.index_exists()):
			continue

		def process_queue(cursor):
			rows = cursor.execute(
				"SELECT rowid, doc_id FROM search_index_queue LIMIT ?", (search.INDEX_QUEUE_BATCH_SIZE,)
			).fetchall()
			doc_ids = [row["doc_id"] for row in rows]
			documents = []
			failed_doc_ids = []
			# Deleted, or no longer indexable (say, outside the index's filters): their rows go.
			gone_doc_ids = []

			for doc_id in doc_ids:
				try:
					doctype, name = doc_id.split(":", 1)
					doc = frappe.get_doc(doctype, name)
					document = search.prepare_document(doc)
					if document:
						documents.append(document)
					else:
						gone_doc_ids.append(doc_id)
				except frappe.DoesNotExistError:
					gone_doc_ids.append(doc_id)
				except Exception:
					failed_doc_ids.append(doc_id)

			if documents:
				search._index_documents(documents)

			if gone_doc_ids:
				search._delete_rows(cursor, gone_doc_ids)

			if failed_doc_ids:
				frappe.log_error(
					title="SQLite Search Index Queue Error",
					message=f"Failed to index documents {failed_doc_ids} from queue in {search.__class__.__name__}",
				)

			# Cleanup processed doc_ids from the queue
			if rows:
				# By rowid: an entry queued again during this run has a new one and stays. One bound
				# value, so a large batch stays under SQLite's limit on bound variables.
				cursor.execute(
					"DELETE FROM search_index_queue WHERE rowid IN (SELECT value FROM json_each(?))",
					(json.dumps([row["rowid"] for row in rows]),),
				)

		search._with_connection(process_queue)
