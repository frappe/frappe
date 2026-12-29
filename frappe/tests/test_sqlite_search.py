import os
import sqlite3
import time
from typing import ClassVar
from unittest.mock import patch

import frappe
from frappe.search.sqlite_search import (
	SQLiteSearch,
	SQLiteSearchIndexMissingError,
	_build_lock_name,
	build_index,
	build_index_if_not_exists,
	build_index_in_background,
	delete_doc_index,
	index_docs_in_queue,
	update_doc_index,
)
from frappe.tests import IntegrationTestCase
from frappe.utils import convert_utc_to_system_timezone, get_datetime, get_user_by_email, now_datetime
from frappe.utils.synchronization import filelock


class TestSQLiteSearch(SQLiteSearch):
	"""Test implementation of SQLiteSearch for testing purposes."""

	INDEX_NAME = "test_search.db"

	INDEX_SCHEMA: ClassVar = {
		"text_fields": ["title", "content"],
		"metadata_fields": ["doctype", "name", "owner", "modified"],
		"tokenizer": "unicode61 remove_diacritics 2",
	}

	INDEXABLE_DOCTYPES: ClassVar = {
		"Note": {
			"fields": ["name", "title", "content", "owner", {"modified": "creation"}],
		},
		"ToDo": {
			"fields": ["name", {"title": "description"}, {"content": "description"}, "owner", "modified"],
		},
		"User": {
			"fields": ["name", {"title": "full_name"}, {"content": "email"}, "name", "modified"],
			"filters": {"enabled": 1},
		},
	}

	def get_search_filters(self):
		"""Return permission filters - for testing, allow all documents."""
		if frappe.session.user == "Administrator":
			return {}
		# Simulate user-specific filtering
		return {"owner": frappe.session.user}


class UnindexedSearch(TestSQLiteSearch):
	"""Another app's search whose index is never built."""

	INDEX_NAME = "test_unindexed_search.db"


class BuildWindowSearch(TestSQLiteSearch):
	"""Its own index file: these tests drop and rebuild, and must not touch a shared one."""

	INDEX_NAME = "test_build_window_search.db"
	BUILD_VOCABULARY = False

	INDEXABLE_DOCTYPES: ClassVar = {
		"Note": {
			"fields": ["name", "title", "content", "owner", {"modified": "creation"}],
		},
	}


class TestBuildWindow(IntegrationTestCase):
	"""Writes made while a build was running, which the build itself cannot see."""

	def setUp(self):
		self.search = BuildWindowSearch()
		self.search.drop_index()
		self.addCleanup(self.search.drop_index)

	def test_a_document_edited_during_the_build_is_caught_up(self):
		"""The config maps modified to creation for scoring, which an edit does not move."""
		note = frappe.get_doc(doctype="Note", title="Before Edit", content="body").insert()
		self.addCleanup(frappe.delete_doc, "Note", note.name, force=True)

		started_at = now_datetime()
		self.search.build_index()
		self.assertEqual(self.indexed_title(note.name), "Before Edit")

		note.title = "After Edit"
		note.save()
		self.search.index_documents_changed_during_build(started_at)

		self.assertEqual(self.indexed_title(note.name), "After Edit")

	def test_a_document_deleted_during_the_build_is_removed(self):
		note = frappe.get_doc(doctype="Note", title="Deleted Mid Build", content="body").insert()

		started_at = now_datetime()
		self.search.build_index()
		self.assertEqual(self.indexed_title(note.name), "Deleted Mid Build")

		frappe.delete_doc("Note", note.name)
		self.search.index_documents_changed_during_build(started_at)

		self.assertIsNone(self.indexed_title(note.name))

	def test_a_continuation_starts_from_the_interrupted_build(self):
		"""A fresh build writes its progress into the temp database, not the live one."""
		note = frappe.get_doc(doctype="Note", title="Interrupted Build", content="body").insert()
		self.addCleanup(frappe.delete_doc, "Note", note.name, force=True)

		temp_path = self.search._get_db_path(is_temp=True)
		self.addCleanup(lambda: os.path.exists(temp_path) and os.unlink(temp_path))

		with patch.object(BuildWindowSearch, "_index_documents", side_effect=RuntimeError("killed")):
			with self.assertRaises(RuntimeError):
				self.search.build_index(batch_size=1)

		interrupted = BuildWindowSearch()
		interrupted.db_path = temp_path
		stamps = [
			row["started_at"] for row in interrupted._get_index_progress().values() if row.get("started_at")
		]
		self.assertTrue(stamps, "the interrupted build left no progress rows behind")
		expected = convert_utc_to_system_timezone(get_datetime(min(stamps))).replace(tzinfo=None)

		carried = []
		with patch.object(
			BuildWindowSearch,
			"index_documents_changed_during_build",
			lambda instance, started_at, **kwargs: carried.append(started_at),
		):
			BuildWindowSearch().build_index(is_continuation=True)

		self.assertEqual(carried, [expected])

	def test_a_continuation_redoes_a_fresh_build_that_failed_during_setup(self):
		note = frappe.get_doc(doctype="Note", title="Setup Failed", content="body").insert()
		self.addCleanup(frappe.delete_doc, "Note", note.name, force=True)

		temp_path = self.search._get_db_path(is_temp=True)
		self.addCleanup(lambda: os.path.exists(temp_path) and os.unlink(temp_path))

		failing = BuildWindowSearch()
		failing.schema = {**failing.schema, "tokenizer": "no_such_tokenizer"}
		with self.assertRaises(sqlite3.OperationalError):
			failing.build_index()
		self.assertTrue(os.path.exists(temp_path))

		BuildWindowSearch().build_index(is_continuation=True)

		self.assertFalse(os.path.exists(temp_path))
		self.assertEqual(self.indexed_title(note.name), "Setup Failed")

	def test_the_index_reports_complete_without_the_vocabulary_pass(self):
		"""_is_indexing_complete waits on the vocabulary flag, which the skipped pass never sets."""
		self.search.build_index()

		self.assertFalse(BuildWindowSearch.BUILD_VOCABULARY)
		self.assertTrue(self.search._is_indexing_complete())

	def test_the_vocabulary_pass_runs_only_when_it_is_turned_on(self):
		with (
			patch.object(BuildWindowSearch, "_is_vocabulary_built_needed", return_value=False),
			patch.object(BuildWindowSearch, "_build_vocabulary_incremental") as vocabulary,
		):
			BuildWindowSearch().build_index()
			vocabulary.assert_not_called()

			with patch.object(BuildWindowSearch, "BUILD_VOCABULARY", True):
				BuildWindowSearch().build_index()

			vocabulary.assert_called()

	def indexed_title(self, name):
		connection = self.search._get_connection(read_only=True)
		try:
			row = connection.execute("SELECT * FROM search_fts WHERE name = ?", (name,)).fetchone()
			return row["title"] if row else None
		finally:
			connection.close()


class TestSQLiteSearchAPI(IntegrationTestCase):
	"""Test suite for SQLiteSearch public API functionality."""

	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		frappe.db.delete("Note")
		frappe.db.delete("ToDo")
		cls.search = TestSQLiteSearch()
		# Clean up any existing test database
		cls.search.drop_index()

	@classmethod
	def tearDownClass(cls):
		super().tearDownClass()
		# Clean up test database
		cls.search.drop_index()

	def setUp(self):
		"""Set up test data for each test."""
		super().setUp()
		# Create test documents
		self.test_notes = []
		self.test_todos = []

		# Create test notes with different content
		note_data = [
			{"title": "Python Programming Guide", "content": "Learn Python basics and advanced concepts"},
			{"title": "Project Management Tips", "content": "How to manage software projects effectively"},
			{"title": "Cooking Recipe Collection", "content": "Delicious recipes for home cooking"},
			{
				"title": "Machine Learning Tutorial",
				"content": "Introduction to ML algorithms and Python implementation",
			},
		]

		for data in note_data:
			note = frappe.get_doc({"doctype": "Note", "title": data["title"], "content": data["content"]})
			note.insert()
			self.test_notes.append(note)

		# Create test todos
		todo_data = [
			{"description": "Review Python code for search functionality"},
			{"description": "Update project documentation"},
			{"description": "Plan team meeting agenda"},
		]

		for data in todo_data:
			todo = frappe.get_doc({"doctype": "ToDo", "description": data["description"], "status": "Open"})
			todo.insert()
			self.test_todos.append(todo)

	def tearDown(self):
		"""Clean up test data after each test."""
		# Delete test documents
		for note in self.test_notes:
			try:
				note.delete()
			except Exception:
				pass

		for todo in self.test_todos:
			try:
				todo.delete()
			except Exception:
				pass

		super().tearDown()

	def test_build_index_creates_a_missing_index(self):
		"""build_index_if_not_exists passes force=False, so that path has to build."""
		self.search.drop_index()
		self.addCleanup(self.search.drop_index)

		build_index(TestSQLiteSearch, force=False)

		self.assertTrue(self.search.index_exists())

	def test_scheduled_builder_creates_a_missing_index(self):
		self.search.drop_index()
		self.addCleanup(self.search.drop_index)

		with patch("frappe.search.sqlite_search.get_search_classes", return_value=[TestSQLiteSearch]):
			build_index_if_not_exists()

		self.assertTrue(self.search.index_exists())

	def test_a_second_build_skips_while_one_is_running(self):
		"""A fresh build deletes any temp database it finds, so two would delete each other's work."""
		self.search.drop_index()
		self.addCleanup(self.search.drop_index)

		with filelock(_build_lock_name(TestSQLiteSearch), timeout=0):
			build_index(TestSQLiteSearch, force=True)
			self.assertFalse(self.search.index_exists())

		build_index(TestSQLiteSearch, force=True)
		self.assertTrue(self.search.index_exists())

	def test_a_fresh_build_tracks_progress_for_every_doctype(self):
		self.search.drop_index()
		self.addCleanup(self.search.drop_index)
		self.search._ensure_fts_table()

		self.search._initialize_index_progress()

		rows = self.search.sql("SELECT doctype FROM search_index_progress", read_only=True)
		self.assertCountEqual([row["doctype"] for row in rows], list(self.search.doc_configs))

	def test_index_lifecycle_and_status_methods(self):
		"""Test index building, existence checking, and status validation."""
		# Initially index should not exist
		self.search.drop_index()  # Ensure clean state
		self.assertFalse(self.search.index_exists())

		# Should raise error when trying to search without index
		with self.assertRaises(SQLiteSearchIndexMissingError):
			self.search.raise_if_not_indexed()

		# Build index
		self.search.build_index()

		# Now index should exist
		self.assertTrue(self.search.index_exists())

		# Should not raise error now
		try:
			self.search.raise_if_not_indexed()
		except SQLiteSearchIndexMissingError:
			self.fail("raise_if_not_indexed() raised exception when index exists")

		# Verify database file exists and has correct tables
		self.assertTrue(os.path.exists(self.search.db_path))

		conn = sqlite3.connect(self.search.db_path)
		cursor = conn.cursor()

		# Check if FTS table exists
		cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='search_fts'")
		self.assertTrue(cursor.fetchone())

		# Check if vocabulary tables exist
		cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='search_vocabulary'")
		self.assertTrue(cursor.fetchone())

		cursor.execute("SELECT name FROM sqlite_master WHERE type='table' AND name='search_trigrams'")
		self.assertTrue(cursor.fetchone())

		conn.close()

		# Test drop_index method
		self.search.drop_index()
		self.assertFalse(self.search.index_exists())
		self.assertFalse(os.path.exists(self.search.db_path))

		# Dropping non-existent index should not raise error
		self.search.drop_index()  # Should not raise error

	def test_basic_search_functionality(self):
		"""Test core search functionality with various query types."""
		# Build index first
		self.search.build_index()

		# Test basic text search
		results = self.search.search("Python")
		self.assertGreater(len(results["results"]), 0)
		self.assertIn("Python", results["results"][0]["title"] + results["results"][0]["content"])

		# Verify result structure
		result = results["results"][0]
		required_fields = [
			"id",
			"title",
			"content",
			"doctype",
			"name",
			"score",
			"original_rank",
			"modified_rank",
		]
		for field in required_fields:
			self.assertIn(field, result)

		# Test case-insensitive search
		results_lower = self.search.search("python")
		results_upper = self.search.search("PYTHON")
		self.assertEqual(len(results_lower["results"]), len(results_upper["results"]))

		# Test partial word matching
		results = self.search.search("prog")  # Should match "Programming"
		self.assertGreater(len(results["results"]), 0)

		# Test multi-word search
		results = self.search.search("Python programming")
		self.assertGreater(len(results["results"]), 0)

		# Test empty query
		results = self.search.search("")
		self.assertEqual(len(results["results"]), 0)

		# Test title-only search
		results = self.search.search("Python", title_only=True)
		self.assertGreater(len(results["results"]), 0)
		for result in results["results"]:
			self.assertIn("Python", result["title"])

	def test_search_filtering_and_permissions(self):
		"""Test search filtering and permission-based result filtering."""
		self.search.build_index()

		# Test basic filtering by doctype
		results = self.search.search("", filters={"doctype": "Note"})
		for result in results["results"]:
			self.assertEqual(result["doctype"], "Note")

		# Test filtering with list values
		results = self.search.search("", filters={"doctype": ["Note", "ToDo"]})
		for result in results["results"]:
			self.assertIn(result["doctype"], ["Note", "ToDo"])

		# Test empty filter list (should return no results)
		results = self.search.search("", filters={"doctype": []})
		self.assertEqual(len(results["results"]), 0)

		# Test permission filtering by switching users
		original_user = frappe.session.user
		try:
			# Create a test user and switch to them
			test_user_email = "test_search_user@example.com"
			if not get_user_by_email(test_user_email):
				test_user = frappe.get_doc(
					{
						"doctype": "User",
						"email": test_user_email,
						"first_name": "Test",
						"last_name": "User",
						"enabled": 1,
					}
				)
				test_user.insert()

			frappe.set_user(test_user_email)

			# Search should now filter by owner (based on our test implementation)
			results = self.search.search("Python")
			# Results should be limited based on permission filters
			self.assertIsInstance(results["results"], list)

		finally:
			frappe.set_user(original_user)

	def test_advanced_scoring_and_ranking(self):
		"""Test scoring pipeline, ranking, and result ordering."""
		self.search.build_index()

		# Search for a term that appears in multiple documents
		results = self.search.search("Python")

		# Verify results are sorted by score (descending)
		scores = [result["score"] for result in results["results"]]
		self.assertEqual(scores, sorted(scores, reverse=True))

		# Verify both original and modified rankings are present
		for i, result in enumerate(results["results"]):
			self.assertEqual(result["modified_rank"], i + 1)
			self.assertIsInstance(result["original_rank"], int)
			self.assertGreater(result["original_rank"], 0)

		# Test title boost - documents with search term in title should rank higher
		results = self.search.search("Programming")
		title_match_found = False
		for result in results["results"]:
			if "Programming" in result["title"]:
				title_match_found = True
				# Title matches should have higher scores
				self.assertGreater(result["score"], 1.0)
				break
		self.assertTrue(title_match_found, "No title matches found for scoring test")

		# Test that BM25 score is included
		for result in results["results"]:
			self.assertIn("bm25_score", result)
			self.assertIsInstance(result["bm25_score"], (int, float))

	def test_spelling_correction_and_query_expansion(self):
		"""Test spelling correction and query expansion functionality."""
		self.search.build_index()

		# Test with a misspelled word that should be corrected
		results = self.search.search("Pythom")  # Misspelled "Python"

		# Check if corrections were applied
		summary = results["summary"]
		if summary.get("corrected_words"):
			self.assertIsInstance(summary["corrected_words"], dict)
			self.assertIsInstance(summary["corrected_query"], str)

		# Even with misspelling, we should get some results due to correction
		# (This might not always work depending on vocabulary, so we test gracefully)
		self.assertIsInstance(results["results"], list)

		# Test with a completely made-up word
		results = self.search.search("xyzabc123nonexistent")
		# Should return empty results or minimal results
		self.assertLessEqual(len(results["results"]), 1)

	def test_index_queue(self):
		self.search.build_index()
		new_note = frappe.get_doc(
			{
				"doctype": "Note",
				"title": "Newly Added Document",
				"content": "This document was added after initial indexing",
			}
		)
		new_note.insert()

		try:
			self.search.index_doc("Note", new_note.name)
			doc_id = f"Note:{new_note.name}"
			conn = sqlite3.connect(self.search.db_path)
			cursor = conn.cursor()
			doc_id = f"Note:{new_note.name}"

			# should be present in the queue
			cursor.execute("SELECT COUNT(*) FROM search_index_queue WHERE doc_id = ?", (doc_id,))
			queue_count = cursor.fetchone()[0]
			self.assertEqual(
				queue_count, 1, "Document should be present in the index queue after index_doc call"
			)

			# should not be indexed yet
			cursor.execute("SELECT COUNT(*) FROM search_fts WHERE doc_id = ?", (doc_id,))
			db_count = cursor.fetchone()[0]
			self.assertEqual(
				db_count,
				0,
				"Document should not be indexed immediately after index_doc call, should be in queue instead",
			)

			with patch("frappe.get_hooks") as mock_get_hooks:
				mock_get_hooks.return_value = ["frappe.tests.test_sqlite_search.TestSQLiteSearch"]
				index_docs_in_queue()

			# after processing the queue, it should be indexed and removed from the queue
			cursor.execute("SELECT COUNT(*) FROM search_index_queue WHERE doc_id = ?", (doc_id,))
			queue_count_after = cursor.fetchone()[0]
			self.assertEqual(
				queue_count_after, 0, "Document should be removed from index queue after processing"
			)

			cursor.execute("SELECT COUNT(*) FROM search_fts WHERE doc_id = ?", (doc_id,))
			db_count_after = cursor.fetchone()[0]
			self.assertEqual(db_count_after, 1, "Document should be indexed after processing the queue")
			conn.close()

		finally:
			new_note.delete()

	def test_index_queue_deduplication(self):
		self.search.build_index()
		new_note = frappe.get_doc(
			{
				"doctype": "Note",
				"title": "Newly Added Document",
				"content": "This document was added after initial indexing",
			}
		)
		new_note.insert()

		try:
			self.search.index_doc("Note", new_note.name)
			new_note.reload()
			new_note.content = "Updated content"
			new_note.save()

			doc_id = f"Note:{new_note.name}"
			conn = sqlite3.connect(self.search.db_path)
			cursor = conn.cursor()
			cursor.execute("SELECT COUNT(*) FROM search_index_queue WHERE doc_id = ?", (doc_id,))
			queue_count = cursor.fetchall()
			self.assertEqual(
				len(queue_count),
				1,
				"There should only be one entry in the index queue for the document, even after multiple index_doc calls",
			)
			conn.close()

		finally:
			new_note.delete()

	def test_a_search_without_an_index_does_not_block_the_others(self):
		self.search.build_index()
		note = self.test_notes[0]
		doc_id = f"Note:{note.name}"

		with patch(
			"frappe.search.sqlite_search.get_search_classes",
			return_value=[UnindexedSearch, TestSQLiteSearch],
		):
			update_doc_index(note)
			self.assertEqual(self.count_rows("search_index_queue", doc_id), 1)

			delete_doc_index(note)
			self.assertEqual(self.count_rows("search_index_queue", doc_id), 0)
			self.assertEqual(self.count_rows("search_fts", doc_id), 0)

	def count_rows(self, table, doc_id):
		conn = sqlite3.connect(self.search.db_path)
		try:
			return conn.execute(f"SELECT COUNT(*) FROM {table} WHERE doc_id = ?", (doc_id,)).fetchone()[0]
		finally:
			conn.close()

	def test_document_indexing_operations(self):
		"""Test individual document indexing and removal operations."""
		self.search.build_index()

		# Create a new document after index is built
		new_note = frappe.get_doc(
			{
				"doctype": "Note",
				"title": "Newly Added Document",
				"content": "This document was added after initial indexing",
			}
		)
		new_note.insert()

		try:
			# Initially, the new document shouldn't be in search results
			results = self.search.search("Newly Added Document")
			initial_count = len(results["results"])

			# Index the new document
			self.search.index_doc("Note", new_note.name)
			# Need to process the queue to make it findable in search results
			with patch("frappe.get_hooks") as mock_get_hooks:
				mock_get_hooks.return_value = ["frappe.tests.test_sqlite_search.TestSQLiteSearch"]
				index_docs_in_queue()

			# Now it should be findable
			results = self.search.search("Newly Added Document")
			self.assertGreater(len(results["results"]), initial_count)

			# Verify the document is in results
			found = False
			for result in results["results"]:
				if result["name"] == new_note.name:
					found = True
					break
			self.assertTrue(found, "Newly indexed document not found in search results")

			# Remove the document from index
			self.search.remove_doc("Note", new_note.name)

			# Should not be findable anymore
			results = self.search.search("Newly Added Document")
			found = False
			for result in results["results"]:
				if result["name"] == new_note.name:
					found = True
					break
			self.assertFalse(found, "Removed document still found in search results")

		finally:
			new_note.delete()

	def test_search_result_summary_and_metadata(self):
		"""Test search result summary and metadata information."""
		self.search.build_index()

		results = self.search.search("Python")
		summary = results["summary"]

		# Verify summary structure
		required_summary_fields = [
			"total_matches",
			"filtered_matches",
			"returned_matches",
			"duration",
			"title_only",
			"applied_filters",
		]
		for field in required_summary_fields:
			self.assertIn(field, summary)

		# Verify summary values make sense
		self.assertIsInstance(summary["duration"], (int, float))
		self.assertGreater(summary["duration"], 0)
		self.assertEqual(summary["total_matches"], summary["filtered_matches"])
		self.assertEqual(summary["filtered_matches"], len(results["results"]))
		self.assertFalse(summary["title_only"])
		self.assertEqual(summary["applied_filters"], {})

		# Test with filters applied
		results = self.search.search("Python", filters={"doctype": "Note"})
		summary = results["summary"]
		self.assertEqual(summary["applied_filters"], {"doctype": "Note"})

		# Test title-only search
		results = self.search.search("Python", title_only=True)
		summary = results["summary"]
		self.assertTrue(summary["title_only"])

	def test_configuration_and_schema_validation(self):
		"""Test configuration validation and schema handling."""

		# Test invalid configuration
		class InvalidSearchClass(SQLiteSearch):
			# Missing required INDEX_SCHEMA
			INDEXABLE_DOCTYPES: ClassVar = {"Note": {"fields": ["name", "title"]}}

			def get_search_filters(self):
				return {}

		with self.assertRaises(ValueError):
			InvalidSearchClass()

		# Test invalid doctype configuration
		class InvalidDoctypeConfig(SQLiteSearch):
			INDEX_SCHEMA: ClassVar = {"text_fields": ["title", "content"]}
			INDEXABLE_DOCTYPES: ClassVar = {
				"Note": {
					# Missing 'fields' key
					"title_field": "title"
				}
			}

			def get_search_filters(self):
				return {}

		with self.assertRaises(ValueError):
			InvalidDoctypeConfig()

	def test_content_processing_and_html_handling(self):
		"""Test content processing including HTML tag removal and text normalization."""
		self.search.build_index()

		# Create a note with HTML content
		html_note = frappe.get_doc(
			{
				"doctype": "Note",
				"title": "HTML Content Test",
				"content": "<p>This is <strong>bold</strong> text with <a href='http://example.com'>links</a> and <br> line breaks.</p>",
			}
		)
		html_note.insert()

		try:
			# Index the document
			self.search.index_doc("Note", html_note.name)

			with patch("frappe.get_hooks") as mock_get_hooks:
				mock_get_hooks.return_value = ["frappe.tests.test_sqlite_search.TestSQLiteSearch"]
				index_docs_in_queue()

			# Search should find processed content
			results = self.search.search("bold text links")

			# Should find the document
			found = False
			for result in results["results"]:
				if result["name"] == html_note.name:
					found = True
					# Content should be processed (HTML tags removed)
					self.assertNotIn("<p>", result["content"])
					self.assertNotIn("<strong>", result["content"])
					self.assertIn("bold", result["content"])
					self.assertNotIn(
						"<a href='http://example.com'>", result["content"]
					)  # Links should be replaced
					break

			self.assertTrue(found, "HTML content document not found in search")

		finally:
			html_note.delete()

	def test_search_disabled_state(self):
		"""Test behavior when search is disabled."""

		# Create a search class with search disabled
		class DisabledSearch(TestSQLiteSearch):
			def is_search_enabled(self):
				return False

		disabled_search = DisabledSearch()
		disabled_search.drop_index()  # Ensure clean state

		# Should return empty results when disabled
		results = disabled_search.search("Python")
		self.assertEqual(len(results["results"]), 0)

		# Build index should do nothing when disabled
		disabled_search.build_index()  # Should not raise error but do nothing
		self.assertFalse(disabled_search.index_exists())

	@patch("frappe.enqueue")
	def test_background_operations(self, mock_enqueue):
		"""Test background job integration and module-level functions."""
		from frappe.search.sqlite_search import build_index_in_background, get_search_classes

		# Test getting search classes
		with patch("frappe.get_hooks") as mock_get_hooks:
			mock_get_hooks.return_value = ["frappe.tests.test_sqlite_search.TestSQLiteSearch"]
			classes = get_search_classes()
			self.assertEqual(len(classes), 1)
			self.assertEqual(classes[0], TestSQLiteSearch)

		# Ensure index doesn't exist so build_index_in_background will enqueue a job
		self.search.drop_index()

		# Test background index building
		with patch("frappe.get_hooks") as mock_get_hooks:
			mock_get_hooks.return_value = ["frappe.tests.test_sqlite_search.TestSQLiteSearch"]
			build_index_in_background()

			# Should have enqueued a background job since index doesn't exist
			self.assertTrue(mock_enqueue.called)

	def test_deduplication_on_reindex(self):
		"""Test that re-indexing the same document does not create duplicates."""
		self.search.build_index()

		# Create a test document
		test_note = frappe.get_doc(
			{
				"doctype": "Note",
				"title": "Deduplication Test Document",
				"content": "This document tests deduplication functionality",
			}
		)
		test_note.insert()

		try:
			# Index the document
			self.search.index_doc("Note", test_note.name)

			# search results should be 0 as the document is in the queue and not indexed yet
			results = self.search.search("Deduplication Test")
			initial_count = len([r for r in results["results"] if r["name"] == test_note.name])
			self.assertEqual(
				initial_count, 0, "Document should not be found in search results before processing the queue"
			)

			with patch("frappe.get_hooks") as mock_get_hooks:
				mock_get_hooks.return_value = ["frappe.tests.test_sqlite_search.TestSQLiteSearch"]
				index_docs_in_queue()

			# Search for the document - should find exactly one result
			results = self.search.search("Deduplication Test")
			initial_count = len([r for r in results["results"] if r["name"] == test_note.name])
			self.assertEqual(initial_count, 1, "Should find exactly one instance of the document")

			# Re-index the same document multiple times
			self.search.index_doc("Note", test_note.name)
			self.search.index_doc("Note", test_note.name)
			self.search.index_doc("Note", test_note.name)

			with patch("frappe.get_hooks") as mock_get_hooks:
				mock_get_hooks.return_value = ["frappe.tests.test_sqlite_search.TestSQLiteSearch"]
				index_docs_in_queue()

			# Search again - should still find exactly one result
			results = self.search.search("Deduplication Test")
			final_count = len([r for r in results["results"] if r["name"] == test_note.name])
			self.assertEqual(final_count, 1, "Should still find exactly one instance after re-indexing")

			# Update the document content and re-index
			test_note.content = "Updated content for deduplication testing"
			test_note.save()
			self.search.index_doc("Note", test_note.name)
			with patch("frappe.get_hooks") as mock_get_hooks:
				mock_get_hooks.return_value = ["frappe.tests.test_sqlite_search.TestSQLiteSearch"]
				index_docs_in_queue()

			# Search with updated content - should find exactly one result with new content
			results = self.search.search("Updated content deduplication")
			updated_results = [r for r in results["results"] if r["name"] == test_note.name]
			self.assertEqual(len(updated_results), 1, "Should find exactly one instance with updated content")
			# Content may contain HTML markup from search highlighting, so check for words individually
			self.assertIn("Updated", updated_results[0]["content"])
			self.assertIn("content", updated_results[0]["content"])

			# Rebuild entire index - should not create duplicates
			self.search.build_index()
			with patch("frappe.get_hooks") as mock_get_hooks:
				mock_get_hooks.return_value = ["frappe.tests.test_sqlite_search.TestSQLiteSearch"]
				index_docs_in_queue()

			results = self.search.search("Deduplication Test")
			rebuild_count = len([r for r in results["results"] if r["name"] == test_note.name])
			self.assertEqual(rebuild_count, 1, "Should still find exactly one instance after full rebuild")

			# Verify at database level - check raw count in FTS table
			conn = sqlite3.connect(self.search.db_path)
			cursor = conn.cursor()
			doc_id = f"Note:{test_note.name}"
			cursor.execute("SELECT COUNT(*) FROM search_fts WHERE doc_id = ?", (doc_id,))
			db_count = cursor.fetchone()[0]
			conn.close()
			self.assertEqual(db_count, 1, "Database should contain exactly one entry for the document")

		finally:
			test_note.delete()

	def test_build_index_terminates_when_a_batch_has_no_indexable_documents(self):
		"""build_index must advance its cursor even if nothing in a batch can be indexed.

		prepare_document() may legitimately reject every document in a batch (missing text
		fields, a subclass filtering by its own rules). The cursor used to advance only when
		at least one document survived, so such a batch was re-fetched forever and
		build_index() never returned - it spun at full CPU, opening a fresh SQLite connection
		per iteration, until the process was killed.
		"""
		self.search.drop_index()

		real_get_documents_paginated = self.search.get_documents_paginated
		fetches = []

		def counting_get_documents_paginated(*args, **kwargs):
			fetches.append(kwargs.get("last_indexed_name"))
			# Fail the test instead of hanging the suite if the cursor stops advancing.
			if len(fetches) > 50:
				raise AssertionError(
					"build_index() re-fetched batches without advancing its cursor "
					f"({len(fetches)} fetches for {len(self.search.doc_configs)} doctypes)"
				)
			return real_get_documents_paginated(*args, **kwargs)

		with (
			patch.object(TestSQLiteSearch, "prepare_document", return_value=None),
			patch.object(self.search, "get_documents_paginated", counting_get_documents_paginated),
		):
			self.search.build_index()

		# Every doctype is walked to exhaustion and marked complete, and nothing is indexed.
		self.assertTrue(self.search.index_exists())

		conn = sqlite3.connect(self.search.db_path)
		try:
			indexed_rows = conn.execute("SELECT COUNT(*) FROM search_fts").fetchone()[0]
			incomplete = conn.execute(
				"SELECT COUNT(*) FROM search_index_progress WHERE is_complete = 0"
			).fetchone()[0]
		finally:
			conn.close()

		self.assertEqual(indexed_rows, 0)
		self.assertEqual(incomplete, 0, "every doctype should be marked complete")


class FilterFieldSearch(TestSQLiteSearch):
	INDEX_NAME = "test_filter_field_search.db"


class TestSearchFilterFields(IntegrationTestCase):
	def setUp(self):
		self.search = FilterFieldSearch()
		self.search.drop_index()
		self.search._ensure_fts_table()
		row = {"doctype": "Note", "content": "Deploy steps", "owner": "Administrator", "modified": 0}
		self.search._index_documents(
			[{**row, "name": "a", "title": "Deploy plan"}, {**row, "name": "b", "title": "Deploy notes"}]
		)

	def tearDown(self):
		self.search.drop_index()

	def names(self, filters):
		return sorted(row["name"] for row in self.search.search("deploy", filters=filters)["results"])

	def test_a_filter_on_an_index_column_applies(self):
		self.assertEqual(self.names({"name": "a"}), ["a"])
		self.assertEqual(self.names({"title": "Deploy notes"}), ["b"])

	def test_a_filter_name_that_is_not_a_column_never_reaches_the_sql(self):
		# Filter names are written into the SQL text; only their values are bound.
		with patch.object(self.search, "sql", wraps=self.search.sql) as sql:
			self.assertEqual(self.names({"not_a_column": "Note"}), [])
		self.assertNotIn("not_a_column", " ".join(call.args[0] for call in sql.call_args_list))

	def test_an_empty_filter_is_skipped_whatever_its_name(self):
		self.assertEqual(self.names({"not_a_column": None}), ["a", "b"])


class RowMapSearch(TestSQLiteSearch):
	INDEX_NAME = "test_row_map_search.db"


def note(name, title):
	return {
		"doctype": "Note",
		"name": name,
		"title": title,
		"content": title,
		"owner": "Administrator",
		"modified": 0,
	}


class TestRowMap(IntegrationTestCase):
	def setUp(self):
		self.search = RowMapSearch()
		self.search.drop_index()
		self.search._ensure_fts_table()

	def tearDown(self):
		self.search.drop_index()

	def rows(self):
		return sorted(
			(row["doc_id"], row["title"])
			for row in self.search.sql("SELECT doc_id, title FROM search_fts", read_only=True)
		)

	def rowid(self, doc_id):
		return self.search.sql("SELECT rowid FROM search_fts WHERE doc_id = ?", (doc_id,), read_only=True)[0][
			0
		]

	def scans(self, action):
		"""Statements of `action` that read the whole index to find a document's rows."""
		statements = []
		connect = self.search._get_connection

		def traced(*args, **kwargs):
			connection = connect(*args, **kwargs)
			connection.set_trace_callback(statements.append)
			return connection

		with patch.object(self.search, "_get_connection", traced):
			action()
		return [sql for sql in statements if "DELETE FROM search_fts WHERE doc_id" in sql]

	def test_reindexing_replaces_a_row_without_scanning_the_index(self):
		self.search._index_documents([note("a", "Deploy plan"), note("b", "Deploy notes")])
		scans = self.scans(lambda: self.search._index_documents([note("a", "Release plan")]))
		self.assertEqual(self.rows(), [("Note:a", "Release plan"), ("Note:b", "Deploy notes")])
		self.assertEqual(scans, [])

	def test_removing_a_document_deletes_only_its_row(self):
		self.search._index_documents([note("a", "Deploy plan"), note("b", "Deploy notes")])
		scans = self.scans(lambda: self.search.remove_doc("Note", "a"))
		self.assertEqual(self.rows(), [("Note:b", "Deploy notes")])
		self.assertEqual(scans, [])

	def test_a_stale_entry_never_deletes_another_documents_row(self):
		# An app deleting rows with its own SQL leaves their entries; a later insert can reuse the rowid.
		self.search._index_documents([note("a", "Deploy plan")])
		old = self.rowid("Note:a")
		self.search.sql("DELETE FROM search_fts WHERE doc_id = 'Note:a'", commit=True)
		self.search._index_documents([note("b", "Deploy notes")])
		self.assertEqual(self.rowid("Note:b"), old)

		self.search._index_documents([note("a", "Release plan")])
		self.assertEqual(self.rows(), [("Note:a", "Release plan"), ("Note:b", "Deploy notes")])

	def test_an_index_built_before_the_map_keeps_working_until_migrate_maps_it(self):
		self.search._index_documents([note("a", "Deploy plan"), note("b", "Deploy notes")])
		# Frappe v15 adds a second row each time it re-indexes a document.
		self.search.sql(
			"INSERT INTO search_fts (doc_id, title, content) VALUES ('Note:b', 'Deploy notes', '')",
			commit=True,
		)
		self.search.sql("DROP TABLE search_fts_rows", commit=True)
		self.search._index_documents([note("a", "Release plan")])
		self.assertEqual(
			self.rows(), [("Note:a", "Release plan"), ("Note:b", "Deploy notes"), ("Note:b", "Deploy notes")]
		)

		with patch("frappe.search.sqlite_search.get_search_classes", return_value=[RowMapSearch]):
			build_index_in_background()
		scans = self.scans(lambda: self.search._index_documents([note("b", "Release notes")]))
		self.assertEqual(self.rows(), [("Note:a", "Release plan"), ("Note:b", "Release notes")])
		self.assertEqual(scans, [])

	def test_an_index_that_cannot_be_opened_does_not_fail_migrate(self):
		failed = SQLiteSearchIndexMissingError("Search database connection failed: disk I/O error")
		with (
			patch("frappe.search.sqlite_search.get_search_classes", return_value=[RowMapSearch]),
			patch.object(RowMapSearch, "refresh_row_map", side_effect=failed),
		):
			build_index_in_background()

	def test_migrate_maps_rows_an_app_rewrote_with_its_own_sql(self):
		self.search._index_documents([note("a", "Deploy plan")])
		self.search.sql("UPDATE search_fts SET doc_id = 'Note:renamed' WHERE doc_id = 'Note:a'", commit=True)

		with patch("frappe.search.sqlite_search.get_search_classes", return_value=[RowMapSearch]):
			build_index_in_background()
		self.search._index_documents([note("renamed", "Release plan")])
		self.assertEqual(self.rows(), [("Note:renamed", "Release plan")])


class QueueBatchSearch(TestSQLiteSearch):
	INDEX_NAME = "test_queue_batch_search.db"
	INDEX_QUEUE_BATCH_SIZE = 2


class TestIndexQueueBatch(IntegrationTestCase):
	def setUp(self):
		self.search = QueueBatchSearch()
		self.search.drop_index()
		self.search._ensure_fts_table()

	def tearDown(self):
		self.search.drop_index()

	def run_queue(self):
		with patch("frappe.search.sqlite_search.get_search_classes", return_value=[QueueBatchSearch]):
			index_docs_in_queue()

	def column(self, sql):
		return [row[0] for row in self.search.sql(sql, read_only=True)]

	def test_a_run_takes_the_index_batch_size_from_the_queue(self):
		for name in ("a", "b", "c", "d", "e"):
			self.search.add_to_queue(f"Note:missing-{name}")
		self.run_queue()
		self.assertEqual(len(self.column("SELECT doc_id FROM search_index_queue")), 3)

	def test_a_document_queued_again_during_a_run_stays_queued(self):
		# Saved again after the run read it: the run indexed the older version.
		def saved_again(doc):
			self.search.add_to_queue(f"User:{doc.name}")

		self.search.add_to_queue("User:Administrator")
		with patch.object(QueueBatchSearch, "prepare_document", side_effect=saved_again):
			self.run_queue()
		self.assertEqual(self.column("SELECT doc_id FROM search_index_queue"), ["User:Administrator"])

	def test_a_queued_document_that_no_longer_indexes_loses_its_row(self):
		# Say it now falls outside the index's filters: prepare_document returns None.
		row = {"doctype": "User", "title": "Administrator", "content": "admin", "owner": "Administrator"}
		self.search._index_documents([{**row, "name": "Administrator", "modified": 0}])
		self.search.add_to_queue("User:Administrator")
		with patch.object(QueueBatchSearch, "prepare_document", return_value=None):
			self.run_queue()
		self.assertEqual(self.column("SELECT doc_id FROM search_fts"), [])

	def test_a_queued_document_deleted_without_its_hooks_loses_its_row(self):
		row = {"doctype": "Note", "title": "Gone", "content": "gone", "owner": "Administrator"}
		self.search._index_documents([{**row, "name": "missing-a", "modified": 0}])
		self.search.add_to_queue("Note:missing-a")
		self.run_queue()
		self.assertEqual(self.column("SELECT doc_id FROM search_fts"), [])


class SearchThatFailsWhenBuilt(TestSQLiteSearch):
	def __init__(self, db_name=None):
		raise AssertionError("built for a doctype it does not index")


class TestIndexHooks(IntegrationTestCase):
	def test_index_hooks_build_no_search_that_does_not_index_the_doctype(self):
		role = frappe.get_doc({"doctype": "Role", "role_name": "Unindexed Role"})
		with patch("frappe.search.sqlite_search.get_search_classes", return_value=[SearchThatFailsWhenBuilt]):
			update_doc_index(role)
			delete_doc_index(role)


class TestStripSurrogates(IntegrationTestCase):
	"""Unit tests for the strip_surrogates helper.

	Regression test for the poison-pill bug where a Communication with mis-encoded
	UTF-16 surrogates (e.g., from Outlook/Exchange emojis) caused
	cursor.executemany() to fail with UnicodeEncodeError, aborting the entire
	indexing batch and blocking the source save (email pull, doc save, etc.).
	"""

	def test_clean_text_returns_unchanged(self):
		from frappe.search.sqlite_search import strip_surrogates

		self.assertEqual(strip_surrogates("Hello, world"), "Hello, world")
		self.assertEqual(strip_surrogates("Hello, 世界 🎉"), "Hello, 世界 🎉")
		self.assertEqual(strip_surrogates(""), "")

	def test_paired_surrogates_recover_to_real_codepoint(self):
		"""Outlook/Exchange emojis arriving as surrogate pairs get recombined."""
		from frappe.search.sqlite_search import strip_surrogates

		# 🎉 is the UTF-16 surrogate pair for U+1F389 (🎉)
		poisoned = chr(0xD83C) + chr(0xDF89) + " Congrats"
		self.assertEqual(strip_surrogates(poisoned), "🎉 Congrats")

	def test_orphan_surrogates_are_dropped(self):
		from frappe.search.sqlite_search import strip_surrogates

		self.assertEqual(strip_surrogates("before" + chr(0xD83C) + "after"), "beforeafter")
		self.assertEqual(strip_surrogates("before" + chr(0xDF89) + "after"), "beforeafter")

	def test_non_string_values_pass_through(self):
		from frappe.search.sqlite_search import strip_surrogates

		self.assertIsNone(strip_surrogates(None))
		self.assertEqual(strip_surrogates(42), 42)
		self.assertEqual(strip_surrogates(""), "")

	def test_output_is_always_utf8_encodable(self):
		"""The sanitized string must be safe for sqlite3 parameter binding."""
		from frappe.search.sqlite_search import strip_surrogates

		# Every combination that previously caused UnicodeEncodeError
		poisoned_inputs = [
			chr(0xD83C) + chr(0xDF89) + " Congrats",  # paired
			"before" + chr(0xD83C) + "after",  # orphan high
			"before" + chr(0xDF89) + "after",  # orphan low
			chr(0xD83C) + "X" + chr(0xDF89),  # invalid pairing
		]
		for value in poisoned_inputs:
			with self.assertRaises(UnicodeEncodeError):
				value.encode("utf-8")
			strip_surrogates(value).encode("utf-8")  # must not raise
