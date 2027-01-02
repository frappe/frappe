# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

import json
import os
import tempfile
from types import SimpleNamespace
from unittest.mock import patch

import responses
from flow_harness.model import ProviderError

import frappe
from frappe.flow import ToolContext
from frappe.flow.knowledge import Knowledge, attachment_store, store
from frappe.flow.knowledge.chunker import chunk_text
from frappe.flow.knowledge.embedder import embed_texts, probe_dimension
from frappe.flow.knowledge.extract import (
	_extract_by_extension,
	_extract_docx,
	_extract_html,
	_extract_pdf,
	_extract_pdf_page,
	_extract_xlsx,
	_render_page_png,
	_render_rich_text,
	_validate_public_url,
	extract,
)
from frappe.flow.knowledge.ingest import ingest_source, reconcile_source, sync_due_sources
from frappe.flow.knowledge.retriever import retrieve, retrieve_attachments
from frappe.tests import IntegrationTestCase
from frappe.utils import add_to_date, get_files_path

DIM = 4
CTX = ToolContext(session_id="test", agent="Test Agent", user="Administrator")


def _store_ids() -> set[int]:
	if not store.table_exists():
		return set()
	with store._connect() as db:
		return {row[0] for row in db.execute("select id from chunks")}


def _rows():
	return [
		{
			"id": 1,
			"kb": "Helpdesk",
			"source": "SRC-a",
			"content": "wifi not connecting on macbook",
			"vector": [1.0, 0.0, 0.0, 0.0],
		},
		{
			"id": 2,
			"kb": "Helpdesk",
			"source": "SRC-a",
			"content": "printer not detected on windows",
			"vector": [0.0, 1.0, 0.0, 0.0],
		},
		{
			"id": 3,
			"kb": "Onboarding",
			"source": "SRC-b",
			"content": "how to set up your laptop",
			"vector": [0.9, 0.1, 0.0, 0.0],
		},
	]


class TestKnowledgeStore(IntegrationTestCase):
	def setUp(self):
		store.drop_table()

	def tearDown(self):
		store.drop_table()

	def _seed(self):
		store.ensure_table_for_dimension(DIM)
		store.add(_rows())

	def test_the_store_is_outside_the_files_folder(self):
		# any user can add a File row for a file there and download it
		with patch.dict(frappe.flags, {"in_test": False}):
			path = os.path.realpath(store.db_path())
		files = os.path.realpath(get_files_path(is_private=1))
		self.assertNotEqual(os.path.commonpath([files, path]), files)

	def test_the_move_keeps_the_old_store_over_a_new_empty_one(self):
		from frappe.patches.v17_0 import move_flow_lancedb_out_of_files as move

		with tempfile.TemporaryDirectory() as site:
			old = os.path.join(site, "private", "files", "lancedb")
			new = os.path.join(site, "private", "lancedb")
			os.makedirs(old)
			os.makedirs(new)
			open(os.path.join(old, "chunks"), "w").close()
			with patch("frappe.get_site_path", side_effect=lambda *parts: os.path.join(site, *parts)):
				move.execute()
			self.assertEqual(os.listdir(new), ["chunks"])
			self.assertFalse(os.path.exists(old))

	def test_the_old_store_is_dropped_and_every_source_queued_again(self):
		from frappe.patches.v17_0 import drop_flow_lancedb as drop

		with tempfile.TemporaryDirectory() as site:
			old = os.path.join(site, "private", "lancedb")
			os.makedirs(os.path.join(old, "chunks.lance"))
			with (
				patch("frappe.get_site_path", side_effect=lambda *parts: os.path.join(site, *parts)),
				patch("frappe.get_all", return_value=["SRC-a", "SRC-b"]),
				patch.object(drop, "enqueue_ingestion") as enqueue,
			):
				drop.execute()
			self.assertFalse(os.path.exists(old))
		self.assertEqual(
			[(call.args, call.kwargs) for call in enqueue.call_args_list],
			[(("SRC-a",), {"rebuild": True}), (("SRC-b",), {"rebuild": True})],
		)

	def test_nothing_is_queued_when_there_is_no_old_store(self):
		from frappe.patches.v17_0 import drop_flow_lancedb as drop

		with (
			tempfile.TemporaryDirectory() as site,
			patch("frappe.get_site_path", side_effect=lambda *parts: os.path.join(site, *parts)),
			patch("frappe.get_all", return_value=["SRC-a"]),
			patch.object(drop, "enqueue_ingestion") as enqueue,
		):
			drop.execute()
		enqueue.assert_not_called()

	def test_a_queue_that_is_down_does_not_fail_the_patch(self):
		from frappe.patches.v17_0 import drop_flow_lancedb as drop

		with tempfile.TemporaryDirectory() as site:
			old = os.path.join(site, "private", "lancedb")
			os.makedirs(old)
			with (
				patch("frappe.get_site_path", side_effect=lambda *parts: os.path.join(site, *parts)),
				patch("frappe.get_all", return_value=["SRC-a"]),
				patch.object(drop, "enqueue_ingestion", side_effect=ConnectionError("queue down")),
				patch("frappe.log_error") as log_error,
			):
				drop.execute()
			self.assertFalse(os.path.exists(old))
		log_error.assert_called_once()

	def test_the_table_is_created_once_for_one_dimension(self):
		self.assertEqual(store.search([1.0, 0.0, 0.0, 0.0]), [])
		with self.assertRaisesRegex(frappe.ValidationError, "not initialized"):
			store.add(_rows())
		with self.assertRaises(ValueError):
			store.ensure_table_for_dimension(0)

		store.ensure_table_for_dimension(DIM)
		store.ensure_table_for_dimension(DIM)
		self.assertTrue(store.table_exists())
		self.assertEqual(store.table_dimension(), DIM)
		self.assertEqual(store.search([1.0, 0.0, 0.0, 0.0]), [])

		# an empty table takes a new width, one with rows does not
		store.ensure_table_for_dimension(DIM + 1)
		self.assertEqual(store.table_dimension(), DIM + 1)
		store.ensure_table_for_dimension(DIM)
		store.add(_rows())
		with self.assertRaisesRegex(frappe.ValidationError, "Rebuild"):
			store.ensure_table_for_dimension(DIM + 1)
		self.assertEqual(_store_ids(), {1, 2, 3})

	def test_search_ranks_scopes_and_matches_keywords(self):
		self._seed()
		hits = store.search([1.0, 0.0, 0.0, 0.0], limit=2)
		self.assertEqual([h["id"] for h in hits], [1, 3])
		self.assertGreater(hits[0]["score"], hits[1]["score"])

		hits = store.search([1.0, 0.0, 0.0, 0.0], kbs=["Onboarding"], limit=5)
		self.assertEqual([h["kb"] for h in hits], ["Onboarding"])
		# a quote in a filter value cannot break out of the predicate
		self.assertEqual(store.search([1.0, 0.0, 0.0, 0.0], kbs=["x'; DROP TABLE chunks; --"], limit=5), [])
		self.assertTrue(store.table_exists())

		hits = store.search([0.0, 0.0, 1.0, 0.0], text="printer", limit=3)
		self.assertIn(2, [h["id"] for h in hits])
		# rows added after the full-text index was built are searched too
		store.add(
			[
				{
					"id": 4,
					"kb": "Helpdesk",
					"source": "SRC-c",
					"content": "vpn conflict after update",
					"vector": [0.0, 0.0, 1.0, 0.0],
				}
			]
		)
		hits = store.search([0.0, 0.0, 1.0, 0.0], text="vpn", limit=3)
		self.assertEqual(hits[0]["id"], 4)
		# re-adding an id replaces its row
		store.add([{**_rows()[1], "content": "scanner offline"}])
		self.assertEqual(sorted(_store_ids()), [1, 2, 3, 4])
		with store._connect() as db:
			self.assertEqual(store._keyword_search(db, "chunks", "1", [], "printer", 5), [])
			self.assertEqual(store._keyword_search(db, "chunks", "1", [], "scanner", 5), [2])
		# punctuation and common words are ignored
		hits = store.search([0.0, 0.0, 1.0, 0.0], text='Is the "VPN" (still) in conflict?* -or NOT', limit=1)
		self.assertEqual(hits[0]["id"], 4)
		hits = store.search([1.0, 0.0, 0.0, 0.0], text="is it on or not?", limit=1)
		self.assertEqual(hits[0]["id"], 1)

	def test_delete_by_source_or_ids(self):
		with self.assertRaises(ValueError):
			store.delete()
		for criteria, remaining in (
			({"source": "SRC-a"}, [3]),
			({"ids": [1, 3]}, [2]),
			({"ids": []}, [1, 2, 3]),
			({"ids": list(range(2, 50_000))}, [1]),
			({"source": "SRC-a", "ids": [1, 3]}, [2, 3]),
		):
			with self.subTest(criteria=criteria):
				store.drop_table()
				self._seed()
				store.delete(**criteria)
				hits = store.search([1.0, 0.0, 0.0, 0.0], limit=5)
				self.assertEqual(sorted(h["id"] for h in hits), remaining)


# the flow server's embedding client
EMBED = "flow_harness.model.embeddings.embed"
INVALID_KEY = {
	"kind": "auth",
	"retryable": False,
	"status_code": 401,
	"provider": "openai",
	"detail": "invalid api key",
}


def _make_model(title="Embed Model", model_id="openai/text-embedding-3-small"):
	if frappe.db.exists("Flow Model", title):
		return frappe.get_doc("Flow Model", title)
	return frappe.get_doc(
		{"doctype": "Flow Model", "title": title, "model_id": model_id, "api_key": "sk-test", "enabled": 1}
	).insert()


def _set_settings(**values):
	for fieldname, value in values.items():
		frappe.db.set_single_value("Flow Knowledge Settings", fieldname, value)
	frappe.clear_document_cache("Flow Knowledge Settings", "Flow Knowledge Settings")


class TestEmbedder(IntegrationTestCase):
	def setUp(self):
		self.model = _make_model()
		_set_settings(embedding_model=self.model.name)

	def tearDown(self):
		frappe.db.rollback()

	def test_texts_are_embedded_in_order_with_the_models_config(self):
		self.model.db_set("extra_params", '{"provider": {"zdr": true}}')
		with patch(EMBED, return_value=[[1.0, 2.0], [3.0, 4.0]]) as mocked:
			vectors = embed_texts(["a", "b"])
		self.assertEqual(vectors, [[1.0, 2.0], [3.0, 4.0]])
		kwargs = mocked.call_args.kwargs
		self.assertEqual(kwargs["name"], "openai/text-embedding-3-small")
		self.assertEqual(kwargs["api_key"], "sk-test")
		self.assertEqual(kwargs["texts"], ["a", "b"])
		self.assertEqual(kwargs["params"], {"provider": {"zdr": True}})

		def fake_embedding(texts, **kwargs):
			return [[0.0]] * len(texts)

		with patch(EMBED, side_effect=fake_embedding) as mocked:
			self.assertEqual(len(embed_texts([f"t{i}" for i in range(100)])), 100)
		self.assertEqual([len(call.kwargs["texts"]) for call in mocked.call_args_list], [96, 4])

		with patch(EMBED) as mocked:
			self.assertEqual(embed_texts([]), [])
		mocked.assert_not_called()

		with patch(EMBED, return_value=[[0.0] * 1536]):
			self.assertEqual(probe_dimension(self.model.name), 1536)

	def test_a_model_on_a_server_of_ones_own_embeds_with_the_servers_key_and_address(self):
		frappe.db.delete("Flow Provider", {"name": ("in", ["custom_openai", "openai"])})
		server = ("sk-server", "http://models.example.com/v1")
		frappe.get_doc(
			{
				"doctype": "Flow Provider",
				"provider": "custom_openai",
				"enabled": 1,
				"api_key": server[0],
				"base_url": server[1],
			}
		).insert()
		frappe.get_doc(
			{"doctype": "Flow Provider", "provider": "openai", "enabled": 1, "api_key": "sk-openai"}
		).insert()
		model = frappe.get_doc(
			{
				"doctype": "Flow Model",
				"title": "Server Embed",
				"provider": "custom_openai",
				"model_id": "emb-small",
				"enabled": 1,
				"embedding": 1,
			}
		).insert()

		with patch(EMBED, return_value=[[1.0, 2.0]]) as mocked:
			self.assertEqual(probe_dimension(model.name), 2)
		kwargs = mocked.call_args.kwargs
		self.assertEqual(
			(kwargs["name"], kwargs["api_key"], kwargs["api_base"]), ("custom_openai/emb-small", *server)
		)

	def test_embedding_failures_surface_as_validation_errors(self):
		with (
			self.subTest("count mismatch"),
			patch(EMBED, return_value=[[1.0]]),
			self.assertRaisesRegex(frappe.ValidationError, "2 inputs"),
		):
			embed_texts(["a", "b"])
		with (
			self.subTest("provider error"),
			patch(EMBED, side_effect=ProviderError(**INVALID_KEY)),
			self.assertRaisesRegex(frappe.ValidationError, "invalid api key"),
		):
			embed_texts(["a"])

		self.model.db_set("model_id", "bedrock/cohere.embed-v4")
		with (
			self.subTest("a provider Flow dropped"),
			self.assertRaisesRegex(frappe.ValidationError, "doesn't know the provider 'bedrock'"),
		):
			embed_texts(["a"])
		self.model.db_set("model_id", "openai/text-embedding-3-small")

		self.model.enabled = 0
		self.model.save()
		with self.subTest("disabled model"), self.assertRaisesRegex(frappe.ValidationError, "disabled"):
			embed_texts(["a"])

		_set_settings(embedding_model="")
		with self.subTest("no model"), self.assertRaisesRegex(frappe.ValidationError, "Knowledge Settings"):
			embed_texts(["a"])


class TestKnowledgeSettings(IntegrationTestCase):
	def setUp(self):
		self.model = _make_model()
		self.alt_model = _make_model(title="Embed Model Alt", model_id="openai/text-embedding-3-large")
		_set_settings(embedding_model="", embedding_dimension=0)

	def tearDown(self):
		frappe.db.rollback()

	def _save_settings(self, **values):
		settings = frappe.get_doc("Flow Knowledge Settings")
		settings.update(values)
		settings.save()
		return settings

	def _make_chunk(self):
		kb = frappe.get_doc({"doctype": "Flow Knowledge Base", "title": "Settings KB"}).insert()
		source = frappe.get_doc(
			{
				"doctype": "Flow Knowledge Source",
				"knowledge_base": kb.name,
				"source_type": "Text",
				"title": "Settings Source",
				"content": "hello",
			}
		).insert()
		return frappe.get_doc(
			{
				"doctype": "Flow Knowledge Chunk",
				"knowledge_base": kb.name,
				"source": source.name,
				"chunk_index": 0,
				"content": "hello",
			}
		).insert()

	def test_saving_probes_the_dimension_when_the_model_changes(self):
		with patch("frappe.flow.knowledge.embedder.probe_dimension", return_value=1536) as probe:
			settings = self._save_settings(embedding_model=self.model.name)
		self.assertEqual(settings.embedding_dimension, 1536)
		probe.assert_called_once_with(self.model.name)

		with patch("frappe.flow.knowledge.embedder.probe_dimension") as probe:
			self._save_settings(chunk_size=500)
		probe.assert_not_called()

		with patch("frappe.flow.knowledge.embedder.probe_dimension", return_value=3072):
			settings = self._save_settings(embedding_model=self.alt_model.name)
		self.assertEqual(settings.embedding_dimension, 3072)

		self.assertEqual(self._save_settings(embedding_model="").embedding_dimension, 0)

	def test_a_new_model_embeds_every_source_again(self):
		with patch("frappe.flow.knowledge.embedder.probe_dimension", return_value=1536):
			self._save_settings(embedding_model=self.model.name)
		chunk = self._make_chunk()
		with self.assertRaisesRegex(frappe.ValidationError, "Delete all knowledge sources"):
			self._save_settings(embedding_model="")

		# a rename keeps the model and its dimension
		with (
			patch("frappe.flow.knowledge.embedder.probe_dimension") as probe,
			patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as enqueue,
		):
			# Frappe trims the name
			frappe.rename_doc("Flow Model", self.model.name, " Embed Model Renamed ", rebuild_search=False)
		probe.assert_not_called()
		enqueue.assert_not_called()
		settings = frappe.get_doc("Flow Knowledge Settings")
		self.assertEqual(
			(settings.embedding_model, settings.embedding_dimension), ("Embed Model Renamed", 1536)
		)

		# merging it into another model is a change
		with (
			patch("frappe.flow.knowledge.embedder.probe_dimension", return_value=3072),
			patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as enqueue,
		):
			frappe.rename_doc("Flow Model", "Embed Model Renamed", self.alt_model.name, merge=True)
		enqueue.assert_called_once_with(chunk.source, rebuild=True)
		self.assertEqual(frappe.db.get_value("Flow Knowledge Source", chunk.source, "status"), "Pending")
		self.assertIn(store.drop_table, frappe.db.after_commit._functions)
		self.assertIn(attachment_store.drop_table, frappe.db.after_commit._functions)
		settings = frappe.get_doc("Flow Knowledge Settings")
		self.assertEqual(
			(settings.embedding_model, settings.embedding_dimension), (self.alt_model.name, 3072)
		)

	def test_a_new_model_rebuilds_the_memory_index_in_the_background(self):
		frappe.get_doc(
			{
				"doctype": "Flow Agent Memory",
				"name": "settings-test-memory",
				"agent": "Any Agent",
				"scope": "Agent",
				"content": "hello",
				"status": "Active",
			}
		).db_insert()
		with (
			patch("frappe.flow.knowledge.embedder.probe_dimension", return_value=1536),
			patch("frappe.enqueue") as enqueue,
		):
			self._save_settings(embedding_model=self.model.name)
		enqueue.assert_called_once_with(
			"frappe.flow.memory.store.ensure_table", queue="long", enqueue_after_commit=True
		)

	def test_chunk_size_and_overlap_are_validated(self):
		for values, error in (
			({"chunk_size": 100, "chunk_overlap": 100}, "Chunk Overlap"),
			({"chunk_size": 0}, "Chunk Size"),
		):
			with self.subTest(values=values), self.assertRaisesRegex(frappe.ValidationError, error):
				self._save_settings(**values)


class TestChunker(IntegrationTestCase):
	def test_text_is_split_into_overlapping_chunks_within_size(self):
		self.assertEqual(chunk_text("   \n  ", chunk_size=100, overlap=10), [])
		self.assertEqual(chunk_text("hello world", chunk_size=100, overlap=10), ["hello world"])
		# no whitespace to break on: a hard split
		self.assertEqual([len(c) for c in chunk_text("a" * 250, chunk_size=100, overlap=0)], [100, 100, 50])

		words = [f"w{i}" for i in range(200)]
		chunks = chunk_text(" ".join(words), chunk_size=100, overlap=20)
		self.assertGreater(len(chunks), 1)
		self.assertTrue(all(len(c) <= 100 for c in chunks))
		joined = " ".join(chunks)
		self.assertTrue(all(w in joined for w in words))

		chunks = chunk_text(" ".join(f"token{i}" for i in range(100)), chunk_size=80, overlap=30)
		self.assertIn(chunks[0].split()[-1], chunks[1])

		for size, overlap in ((0, 0), (10, 10)):
			with self.subTest(size=size, overlap=overlap), self.assertRaises(ValueError):
				chunk_text("x", chunk_size=size, overlap=overlap)


class TestExtract(IntegrationTestCase):
	def tearDown(self):
		frappe.db.rollback()

	def test_text_and_file_sources_extract_one_document(self):
		docs = extract(frappe._dict(source_type="Text", content="  some knowledge  "))
		self.assertEqual(len(docs), 1)
		self.assertEqual(docs[0].text, "some knowledge")
		self.assertIsNone(docs[0].reference_name)
		self.assertEqual(extract(frappe._dict(source_type="Text", content="   ")), [])

		file_doc = frappe.get_doc(
			{"doctype": "File", "file_name": "note.txt", "content": "file body", "is_private": 1}
		).insert()
		docs = extract(frappe._dict(source_type="File", file=file_doc.file_url))
		self.assertEqual(docs[0].text, "file body")

		file_doc = frappe.get_doc(
			{"doctype": "File", "file_name": "data.bin", "content": "x", "is_private": 1}
		).insert()
		with self.assertRaisesRegex(frappe.ValidationError, "Unsupported file format"):
			extract(frappe._dict(source_type="File", file=file_doc.file_url))

	def test_a_doctype_source_extracts_each_matching_record_as_plain_text(self):
		marker = frappe.generate_hash(length=10)
		frappe.get_doc(
			{
				"doctype": "ToDo",
				"description": f"<p>{marker} Cannot <b>login</b></p><script>x=1</script>",
				"status": "Open",
			}
		).insert()
		frappe.get_doc(
			{"doctype": "ToDo", "description": f"{marker} second task", "status": "Cancelled"}
		).insert()
		source = frappe._dict(
			source_type="DocType",
			reference_doctype="ToDo",
			content_fields="description",
			filters=json.dumps({"status": "Open", "description": ["like", f"%{marker}%"]}),
		)
		docs = extract(source)
		self.assertEqual(len(docs), 1)
		self.assertEqual(docs[0].reference_doctype, "ToDo")
		self.assertTrue(docs[0].reference_name)
		self.assertIn("Cannot login", docs[0].text)
		self.assertNotIn("<", docs[0].text)
		self.assertNotIn("x=1", docs[0].text)

	def test_a_doctype_source_refuses_fields_and_filters_it_cannot_use(self):
		for doctype, content_fields, filters, error in (
			("ToDo", "description, not_a_field", None, "Unknown fields"),
			("User", "full_name, roles", None, "Child table fields"),
			("ToDo", "description", "not json", "valid JSON"),
		):
			source = frappe._dict(
				source_type="DocType",
				reference_doctype=doctype,
				content_fields=content_fields,
				filters=filters,
			)
			with self.subTest(error), self.assertRaisesRegex(frappe.ValidationError, error):
				extract(source)

	def test_rich_text_fields_render_as_plain_text(self):
		markdown = frappe._dict(fieldtype="Markdown Editor", options=None)
		out = _render_rich_text(markdown, "# Title\n\nSome **bold** [link](https://x.io) text")
		self.assertIn("Title", out)
		self.assertIn("bold", out)
		self.assertNotIn("**", out)
		self.assertNotIn("https://x.io", out)

		markdown_code = frappe._dict(fieldtype="Code", options="Markdown")
		self.assertEqual(_render_rich_text(markdown_code, "## Heading\n\ncontent"), "Heading content")

		code = "# a comment\nx = 1"
		self.assertEqual(_render_rich_text(frappe._dict(fieldtype="Code", options="Python"), code), code)

	def test_office_and_html_files_extract_to_text(self):
		import io

		import openpyxl
		from docx import Document

		workbook = openpyxl.Workbook()
		sheet = workbook.active
		sheet.title = "People"
		sheet.append(["Name", "Age"])
		sheet.append(["Alice", 30])
		buffer = io.BytesIO()
		workbook.save(buffer)
		text = _extract_xlsx(buffer.getvalue())
		self.assertIn("People", text)
		self.assertIn("Alice", text)

		document = Document()
		document.add_paragraph("First paragraph.")
		document.add_paragraph("")
		document.add_paragraph("Second paragraph.")
		buffer = io.BytesIO()
		document.save(buffer)
		self.assertEqual(_extract_docx(buffer.getvalue()), "First paragraph.\n\nSecond paragraph.")

		html = "<html><body><script>x=1</script><p>Hi</p> <p>there</p></body></html>"
		self.assertEqual(_extract_html(html), "Hi there")

	def test_pdfs_and_images_are_read_with_one_ocr_pass_per_page(self):
		import io

		from PIL import Image, ImageDraw
		from pypdf import PdfWriter

		writer = PdfWriter()
		writer.add_blank_page(width=72, height=72)
		buffer = io.BytesIO()
		writer.write(buffer)
		self.assertEqual(_extract_pdf(buffer.getvalue()), "")

		page = SimpleNamespace(
			images=[{"x0": 0, "top": 0, "x1": 100, "bottom": 100}] * 16,
			bbox=(0, 0, 612, 792),
			find_tables=lambda: [],
			extract_text=lambda: "Searchable text",
			crop=lambda bbox: object(),
		)
		with (
			patch("frappe.flow.knowledge.extract._render_page_png", return_value=b"page"),
			patch("frappe.flow.knowledge.extract._ocr_image", return_value="Text in images") as ocr,
		):
			text = _extract_pdf_page(page)
		self.assertIn("Searchable text", text)
		self.assertIn("Text in images", text)
		self.assertEqual(ocr.call_count, 1)

		def scan(size, at, words, **save):
			image = Image.new("RGB", size, "white")
			ImageDraw.Draw(image).text(at, words, fill="black")
			buffer = io.BytesIO()
			image.save(buffer, **save)
			return buffer.getvalue()

		png = scan((400, 120), (20, 45), "Hello World", format="PNG")
		self.assertIn("Hello", _extract_by_extension(png, "png"))
		pdf = scan((600, 200), (30, 80), "Scanned Document", format="PDF", resolution=100)
		self.assertIn("Scanned", _extract_pdf(pdf))

	def test_a_pdf_cannot_ask_for_a_huge_render_or_ocr_every_page(self):
		import io

		import pdfplumber
		from PIL import Image
		from pypdf import PdfWriter

		writer = PdfWriter()
		writer.add_blank_page(width=14400, height=7200)  # 200 inches wide: 40000 px at 200 DPI
		buffer = io.BytesIO()
		writer.write(buffer)
		with pdfplumber.open(buffer) as pdf:
			size = Image.open(io.BytesIO(_render_page_png(pdf.pages[0]))).size
		self.assertEqual(size, (4000, 2000))

		scans = [Image.new("RGB", (100, 100), "white") for _ in range(3)]
		buffer = io.BytesIO()
		scans[0].save(buffer, format="PDF", save_all=True, append_images=scans[1:])
		with (
			patch("frappe.flow.knowledge.extract._render_page_png", return_value=b"page"),
			patch("frappe.flow.knowledge.extract._ocr_image", return_value="text") as ocr,
		):
			self.assertTrue(
				_extract_pdf(buffer.getvalue(), max_ocr_pages=2).endswith(
					"after page 2 were not read: their text is missing.]"
				)
			)
			self.assertEqual(ocr.call_count, 2)
			self.assertEqual(_extract_pdf(buffer.getvalue(), max_ocr_pages=3), "text\n\ntext\n\ntext")
			self.assertEqual(ocr.call_count, 5)

	def test_only_public_http_urls_are_fetched(self):
		for url, error in (
			("ftp://example.com/x", "http"),
			("http://127.0.0.1/", "non-public"),
			("http://10.0.0.5/", "non-public"),
			("http://169.254.169.254/latest/meta-data/", "non-public"),
		):
			with self.subTest(url), self.assertRaisesRegex(frappe.ValidationError, error):
				_validate_public_url(url)
		with patch("socket.getaddrinfo", return_value=[(2, 1, 6, "", ("93.184.216.34", 0))]):
			_validate_public_url("https://example.com/page")

	def test_url_fetch_rechecks_resolved_address(self):
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		url = "https://example.com/page"
		addresses = iter(("93.184.216.34", "127.0.0.1"))

		def getaddrinfo(host, *args, **kwargs):
			return [(2, 1, 6, "", (next(addresses), 0))]

		with (
			patch("socket.getaddrinfo", side_effect=getaddrinfo),
			responses.RequestsMock(assert_all_requests_are_fired=False) as mocked,
		):
			mocked.add(responses.GET, url, body="<p>Opening hours</p>")
			self.assertRaises(frappe.ValidationError, extract, frappe._dict(source_type="URL", url=url))
			self.assertFalse(mocked.calls)


class TestIngest(IntegrationTestCase):
	def setUp(self):
		store.drop_table()
		self.model = _make_model()
		_set_settings(
			embedding_model=self.model.name,
			embedding_dimension=DIM,
			chunk_size=60,
			chunk_overlap=10,
		)
		self.kb = frappe.get_doc({"doctype": "Flow Knowledge Base", "title": "Ingest KB"}).insert()

	def tearDown(self):
		store.drop_table()
		frappe.db.rollback()

	def _make_source(self, **values):
		values.setdefault("source_type", "Text")
		values.setdefault("title", "Ingest Source")
		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion"):
			return frappe.get_doc(
				{"doctype": "Flow Knowledge Source", "knowledge_base": self.kb.name, **values}
			).insert()

	def _ingest(self, source_name, embedding=None, **kwargs):
		def fake(texts, **kwargs):
			return [[0.1, 0.2, 0.3, 0.4]] * len(texts)

		with (
			patch(EMBED, side_effect=embedding or fake),
			patch.object(frappe.db, "commit"),
			patch.object(frappe.db, "rollback"),
		):
			ingest_source(source_name, **kwargs)

	def _chunks(self, source_name):
		return frappe.get_all(
			"Flow Knowledge Chunk",
			filters={"source": source_name},
			fields=["name", "chunk_index", "knowledge_base"],
			order_by="chunk_index asc",
		)

	def _store_count(self):
		return len(_store_ids())

	def test_a_knowledge_base_is_renamed_with_its_chunks_once_no_source_processes(self):
		store.ensure_table_for_dimension(DIM)
		store.add([{**row, "kb": self.kb.name} for row in _rows()])
		source = self._make_source(content="Wifi keeps dropping every afternoon.")
		source.db_set("status", "Processing")
		with self.assertRaisesRegex(frappe.ValidationError, "still processing"):
			frappe.rename_doc("Flow Knowledge Base", self.kb.name, "Ingest KB Renamed")

		source.db_set("status", "Completed")
		frappe.rename_doc("Flow Knowledge Base", self.kb.name, "Ingest KB Renamed", rebuild_search=False)
		hits = store.search([1.0, 0.0, 0.0, 0.0], kbs=["Ingest KB Renamed"], limit=5)
		self.assertEqual(sorted(hit["id"] for hit in hits), [1, 2, 3])

	def test_a_source_is_indexed_reindexed_and_purged_in_both_stores(self):
		source = self._make_source(content="Wifi keeps dropping on the office network every afternoon. " * 4)
		self._ingest(source.name)

		source.reload()
		self.assertEqual(source.status, "Completed")
		chunks = self._chunks(source.name)
		self.assertGreater(len(chunks), 1)
		self.assertEqual(source.chunk_count, len(chunks))
		self.assertEqual([c["chunk_index"] for c in chunks], list(range(len(chunks))))
		self.assertTrue(all(c["knowledge_base"] == self.kb.name for c in chunks))
		self.assertEqual(_store_ids(), {int(c["name"]) for c in chunks})

		# a resync replaces the chunks instead of adding to them
		self._ingest(source.name)
		again = self._chunks(source.name)
		self.assertEqual(len(again), len(chunks))
		self.assertEqual(self._store_count(), len(again))
		self.assertEqual(len({c["name"] for c in again}), len(again))

		# a resync that cannot embed keeps the chunks it had, still searchable
		with self.assertRaises(frappe.ValidationError):
			self._ingest(source.name, embedding=ProviderError(**{**INVALID_KEY, "kind": "transport"}))
		self.assertEqual(self._chunks(source.name), again)
		self.assertEqual(self._store_count(), len(again))

		source.delete()
		self.assertEqual(frappe.db.count("Flow Knowledge Chunk", {"source": source.name}), 0)
		self.assertEqual(self._store_count(), 0)

	def test_an_empty_source_completes_and_a_failing_one_is_marked_failed(self):
		empty = self._make_source(content="   ")
		self._ingest(empty.name)
		empty.reload()
		self.assertEqual(empty.status, "Completed")
		self.assertEqual(empty.chunk_count, 0)
		self.assertEqual(self._chunks(empty.name), [])

		failing = self._make_source(source_type="URL", url="http://127.0.0.1/secret")
		with self.assertRaises(frappe.ValidationError):
			self._ingest(failing.name)
		failing.reload()
		self.assertEqual(failing.status, "Failed")
		self.assertIn("non-public", failing.error_log or "")

	def test_a_source_is_queued_for_indexing_on_insert_and_on_resync(self):
		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as enqueue:
			source = frappe.get_doc(
				{
					"doctype": "Flow Knowledge Source",
					"knowledge_base": self.kb.name,
					"source_type": "Text",
					"title": "Auto Ingest",
					"content": "indexed on creation",
				}
			).insert()
			enqueue.assert_called_once_with(source.name)
			enqueue.reset_mock()
			source.resync(rebuild=True)
		enqueue.assert_called_once_with(source.name, rebuild=True)

	def test_an_edit_during_ingestion_stays_pending_if_its_job_is_skipped(self):
		def edit_during_embedding(texts, **kwargs):
			with patch.dict(frappe.local.conf, {"disable_flow": 1}):
				source.reload().content = "new text"
				source.save()
				ingest_source(*enqueue.call_args.args, **enqueue.call_args.kwargs)
			return [[0.1, 0.2, 0.3, 0.4]] * len(texts)

		with (
			self.set_user("test@example.com"),
			patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as enqueue,
		):
			source = self._make_source(content="old text")
			self._ingest(source.name, embedding=edit_during_embedding)
			self.assertEqual(source.reload().status, "Pending")
			enqueue.reset_mock()
			sync_due_sources()
			enqueue.assert_called_once_with(source.name, rebuild=True, deduplicate=True, only_if_pending=True)
			self._ingest(source.name, rebuild=True, only_if_pending=True)

		self.assertEqual(
			frappe.db.get_value("Flow Knowledge Chunk", {"source": source.name}, "content"), "new text"
		)

	def test_a_source_can_override_the_chunk_size(self):
		content = "Wifi keeps dropping on the office network every afternoon. " * 4
		default_source = self._make_source(content=content, title="Default Chunking")
		self._ingest(default_source.name)
		big_source = self._make_source(content=content, title="Big Chunking", chunk_size=400)
		self._ingest(big_source.name)
		self.assertGreater(len(self._chunks(default_source.name)), len(self._chunks(big_source.name)))

		with self.assertRaisesRegex(frappe.ValidationError, "Chunk Overlap"):
			self._make_source(content="x", chunk_size=100, chunk_overlap=100)

	def test_knowledge_needs_an_embedding_model_first(self):
		_set_settings(embedding_model="")
		with (
			self.subTest("knowledge base"),
			self.assertRaisesRegex(frappe.ValidationError, "Flow Knowledge Settings"),
		):
			frappe.get_doc({"doctype": "Flow Knowledge Base", "title": "No Model KB"}).insert()
		with (
			self.subTest("source"),
			self.assertRaisesRegex(frappe.ValidationError, "Flow Knowledge Settings"),
		):
			self._make_source(content="needs a model")


class TestDoctypeSync(IntegrationTestCase):
	def setUp(self):
		store.drop_table()
		self.model = _make_model()
		_set_settings(
			embedding_model=self.model.name,
			embedding_dimension=DIM,
			chunk_size=200,
			chunk_overlap=20,
		)
		self.kb = frappe.get_doc({"doctype": "Flow Knowledge Base", "title": "Sync KB"}).insert()

	def tearDown(self):
		store.drop_table()
		frappe.db.rollback()

	def _todo(self, description, **values):
		return frappe.get_doc({"doctype": "ToDo", "description": description, **values}).insert()

	def _source(self, filters=None):
		filters = filters or {"description": ["like", "SYNCTEST%"]}
		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion"):
			return frappe.get_doc(
				{
					"doctype": "Flow Knowledge Source",
					"knowledge_base": self.kb.name,
					"source_type": "DocType",
					"title": "ToDo Source",
					"reference_doctype": "ToDo",
					"content_fields": "description",
					"filters": json.dumps(filters),
				}
			).insert()

	def _sync(self, source_name, **kwargs):
		def fake(texts, **kwargs):
			return [[0.1, 0.2, 0.3, 0.4]] * len(texts)

		embed = patch(EMBED, side_effect=fake)
		with embed as mock, patch.object(frappe.db, "commit"), patch.object(frappe.db, "rollback"):
			ingest_source(source_name, **kwargs)
		return mock

	def test_a_sync_stops_when_the_model_changes_under_it(self):
		self._todo("SYNCTEST alpha")
		source = self._source()
		other = _make_model(title="Embed Model Other", model_id="openai/text-embedding-3-large")

		def fake(texts, **kwargs):
			# saved while this page was being embedded
			frappe.db.set_single_value("Flow Knowledge Settings", "embedding_model", other.name)
			return [[0.1, 0.2, 0.3, 0.4]] * len(texts)

		with (
			patch(EMBED, side_effect=fake),
			patch.object(frappe.db, "commit"),
			patch.object(frappe.db, "rollback"),
		):
			ingest_source(source.name)
		self.assertEqual(frappe.db.count("Flow Knowledge Chunk", {"source": source.name}), 0)
		self.assertFalse(store.table_exists())
		self.assertNotEqual(frappe.db.get_value("Flow Knowledge Source", source.name, "status"), "Failed")

	def test_a_source_syncs_under_its_own_lock(self):
		from frappe.utils.file_lock import LockTimeoutError
		from frappe.utils.synchronization import filelock

		source = self._source()

		def sync(doc, settings):
			# a second job can't take the lock
			with (
				self.assertRaises(LockTimeoutError),
				filelock(f"flow_knowledge_source_{doc.name}", timeout=0),
			):
				pass

		with (
			patch("frappe.flow.knowledge.ingest._sync_doctype", side_effect=sync) as synced,
			patch("frappe.log_error"),
		):
			self._sync(source.name)
		synced.assert_called_once()
		with filelock(f"flow_knowledge_source_{source.name}", timeout=0):
			pass  # released

	def test_a_failed_rebuild_leaves_both_stores_alike(self):
		todos = {self._todo("SYNCTEST one").name, self._todo("SYNCTEST two").name}
		source = self._source()
		self._sync(source.name)
		calls, rollback = [], frappe.db.rollback

		def flaky(texts, **kwargs):
			calls.append(texts)
			if len(calls) == 2:
				raise Exception("rate limited")
			return [[0.1, 0.2, 0.3, 0.4]] * len(texts)

		with (
			patch("frappe.flow.knowledge.ingest.BATCH", 1),
			patch(EMBED, side_effect=flaky),
			# a failure rolls back to the last commit
			patch.object(frappe.db, "commit", side_effect=lambda: frappe.db.savepoint("ingest")),
			patch.object(frappe.db, "rollback", side_effect=lambda: rollback(save_point="ingest")),
			self.assertRaises(Exception),
		):
			ingest_source(source.name, rebuild=True)
		self._assert_store_mirrors_chunks(source.name)
		retry = self._sync(source.name)
		retry.assert_called_once()
		self.assertEqual(retry.call_args.kwargs["texts"], calls[1])
		self.assertEqual(self._references(source.name), todos)
		self._assert_store_mirrors_chunks(source.name)

	def _sync_while(self, source_name, action, **kwargs):
		def fake(texts, **kwargs):
			action()
			return [[0.1, 0.2, 0.3, 0.4]] * len(texts)

		with (
			patch(EMBED, side_effect=fake),
			patch.object(frappe.db, "commit"),
			patch.object(frappe.db, "rollback"),
		):
			ingest_source(source_name, **kwargs)

	def test_saving_an_old_form_keeps_the_sync_result(self):
		with self.set_user("test@example.com"), patch("frappe.flow.knowledge.ingest.enqueue_ingestion"):
			self._todo("SYNCTEST alpha")
			source = self._source()
			form = frappe.get_doc(source.doctype, source.name).as_dict()

			def save_form():
				form.title += " edited"
				form.modified = frappe.get_doc(form).save().modified

			def save_form_and_fail():
				save_form()
				raise Exception("rate limited")

			self._sync_while(source.name, save_form)
			self.assertEqual(source.reload().status, "Completed")
			save_form()
			self.assertEqual(source.reload().status, "Completed")
			self.assertEqual(source.chunk_count, 1)
			self.assertTrue(source.last_synced_at)

			source.resync(rebuild=True)
			with patch("frappe.log_error"), self.assertRaises(Exception):
				self._sync_while(source.name, save_form_and_fail, rebuild=True)
			self.assertEqual(source.reload().status, "Failed")
			self.assertIn("rate limited", source.error_log)

	def test_a_resync_during_a_full_sync_embeds_nothing_again(self):
		with self.set_user("test@example.com"), patch("frappe.flow.knowledge.ingest.enqueue_ingestion"):
			self._todo("SYNCTEST alpha")
			source = self._source()
			for rebuild in (False, True):
				with self.subTest(rebuild=rebuild):
					self._sync_while(source.name, lambda: source.reload().resync(), rebuild=rebuild)
					self._sync(source.name).assert_not_called()
					self.assertEqual(source.reload().status, "Completed")
					self.assertEqual(source.chunk_count, 1)
					self._assert_store_mirrors_chunks(source.name)

	def _chunks(self, source_name, reference_name=None):
		filters = {"source": source_name}
		if reference_name:
			filters["reference_name"] = reference_name
		return frappe.get_all(
			"Flow Knowledge Chunk",
			filters=filters,
			fields=["name", "reference_name", "content_hash"],
			order_by="name asc",
		)

	def _references(self, source_name):
		return {c["reference_name"] for c in self._chunks(source_name)}

	def _assert_store_mirrors_chunks(self, source_name):
		self.assertEqual(_store_ids(), {int(c["name"]) for c in self._chunks(source_name)})

	def _content(self, source_name, reference_name):
		return frappe.get_all(
			"Flow Knowledge Chunk",
			filters={"source": source_name, "reference_name": reference_name},
			pluck="content",
		)

	def test_a_sweep_indexes_new_and_changed_rows_only(self):
		printer = self._todo("SYNCTEST printer is offline again", priority="Low")
		wifi = self._todo("SYNCTEST wifi keeps dropping on the office network")
		self._todo("UNRELATED should not be indexed")
		src = self._source()
		self._sync(src.name)

		src.reload()
		self.assertEqual(src.status, "Completed")
		self.assertIsNotNone(src.last_synced_at)
		chunks = self._chunks(src.name)
		self.assertEqual({c["reference_name"] for c in chunks}, {printer.name, wifi.name})
		self.assertTrue(all(c["content_hash"] for c in chunks))
		self._assert_store_mirrors_chunks(src.name)

		# a new row is added, the indexed ones are kept
		scanner = self._todo("SYNCTEST second ticket about scanners")
		self._sync(src.name)
		self.assertEqual(self._references(src.name), {printer.name, wifi.name, scanner.name})
		self.assertTrue({c["name"] for c in chunks}.issubset({c["name"] for c in self._chunks(src.name)}))
		self._assert_store_mirrors_chunks(src.name)

		# a content edit replaces the row's chunks
		before = self._chunks(src.name, wifi.name)
		frappe.db.set_value(
			"ToDo",
			wifi.name,
			"description",
			"SYNCTEST wifi fixed by replacing the router",
			update_modified=True,
		)
		self._sync(src.name)
		after = self._chunks(src.name, wifi.name)
		self.assertNotEqual(after[0]["content_hash"], before[0]["content_hash"])
		self.assertTrue({c["name"] for c in before}.isdisjoint({c["name"] for c in after}))
		self._assert_store_mirrors_chunks(src.name)

		# any other edit is skipped without embedding
		before = {c["name"]: c["content_hash"] for c in self._chunks(src.name, printer.name)}
		frappe.db.set_value("ToDo", printer.name, "priority", "High", update_modified=True)
		self.assertEqual(self._sync(src.name).call_count, 0)
		self.assertEqual({c["name"]: c["content_hash"] for c in self._chunks(src.name, printer.name)}, before)

	def test_rows_that_leave_the_source_lose_their_chunks(self):
		keep = self._todo("SYNCTEST keep this one")
		closed = self._todo("SYNCTEST printer offline")
		deleted = self._todo("SYNCTEST delete this one")
		raw = self._todo("SYNCTEST delete this one without a trace")
		src = self._source(filters={"description": ["like", "SYNCTEST%"], "status": "Open"})
		self._sync(src.name)
		self.assertEqual(self._references(src.name), {keep.name, closed.name, deleted.name, raw.name})

		# leaving the filter
		frappe.db.set_value("ToDo", closed.name, "status", "Cancelled", update_modified=True)
		self.assertEqual(self._sync(src.name).call_count, 0)
		self.assertEqual(self._chunks(src.name, closed.name), [])
		self._assert_store_mirrors_chunks(src.name)

		# a delete leaves a tombstone the sweep reads
		frappe.delete_doc("ToDo", deleted.name)
		self._sync(src.name)
		self.assertEqual(self._references(src.name), {keep.name, raw.name})
		self._assert_store_mirrors_chunks(src.name)

		# a raw delete leaves none: the sweep misses it, a reconcile purges it
		frappe.db.delete("ToDo", {"name": raw.name})
		self._sync(src.name)
		self.assertEqual(self._references(src.name), {keep.name, raw.name})
		reconcile_source(src.name)
		self.assertEqual(self._references(src.name), {keep.name})
		self._assert_store_mirrors_chunks(src.name)
		src.reload()
		self.assertEqual(src.chunk_count, len(self._chunks(src.name)))

	def test_only_redefining_a_source_reindexes_it(self):
		todo = self._todo("SYNCTEST alpha", status="Closed")
		source = self._source()
		self._sync(source.name)
		self.assertNotIn("Status", " ".join(self._content(source.name, todo.name)))

		source.title = "Renamed source"
		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as enqueue:
			source.save()
		enqueue.assert_not_called()

		source.content_fields = "description, status"
		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as enqueue:
			source.save()
		enqueue.assert_called_once_with(source.name, rebuild=True)

		self._sync(source.name, rebuild=True)
		self.assertIn("Status: Closed", " ".join(self._content(source.name, todo.name)))

	def test_a_row_edited_mid_sweep_does_not_make_the_next_page_skip_one(self):
		from frappe.flow.knowledge.ingest import _upsert_page

		todos = [self._todo(f"SYNCTEST row {i}") for i in range(4)]
		source = self._source()
		self._sync(source.name)
		for i, todo in enumerate(todos):  # all changed since that sweep, in this order
			todo.db_set("modified", add_to_date(None, minutes=i + 1), update_modified=False)

		def edit_the_first_row(*args, **kwargs):
			_upsert_page(*args, **kwargs)
			todos[0].db_set("modified", add_to_date(None, minutes=10), update_modified=False)

		with (
			patch("frappe.flow.knowledge.ingest.BATCH", 2),
			patch("frappe.flow.knowledge.ingest._upsert_page", side_effect=edit_the_first_row),
		):
			self._sync(source.name)
		self.assertEqual(self._references(source.name), {todo.name for todo in todos})

	def test_a_retried_first_sync_drops_rows_that_left_the_filter(self):
		first, second = sorted((self._todo("SYNCTEST one"), self._todo("SYNCTEST two")), key=lambda t: t.name)
		source = self._source()
		calls, rollback = [], frappe.db.rollback

		def flaky(texts, **kwargs):
			calls.append(texts)
			if len(calls) == 2:
				raise Exception("rate limited")
			return [[0.1, 0.2, 0.3, 0.4]] * len(texts)

		with (
			patch("frappe.flow.knowledge.ingest.BATCH", 1),
			patch(EMBED, side_effect=flaky),
			# a failure rolls back to the last commit
			patch.object(frappe.db, "commit", side_effect=lambda: frappe.db.savepoint("ingest")),
			patch.object(frappe.db, "rollback", side_effect=lambda: rollback(save_point="ingest")),
			self.assertRaises(Exception),
		):
			ingest_source(source.name)
		self.assertEqual(self._references(source.name), {first.name})

		first.db_set("description", "no longer a sync row")
		self._sync(source.name)
		self.assertEqual(self._references(source.name), {second.name})
		self._assert_store_mirrors_chunks(source.name)

	def test_moving_a_source_moves_its_chunks(self):
		self._todo("SYNCTEST alpha")
		source = self._source()
		self._sync(source.name)
		other = frappe.get_doc({"doctype": "Flow Knowledge Base", "title": "Other Sync KB"}).insert()

		source.knowledge_base = other.name
		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as enqueue:
			source.save()
		# moved at once, with nothing to re-chunk that could fail
		enqueue.assert_not_called()

		query = [0.1, 0.2, 0.3, 0.4]
		self.assertEqual(store.search(query, kbs=[self.kb.name]), [])
		self.assertTrue(store.search(query, kbs=[other.name]))
		chunks = frappe.get_all("Flow Knowledge Chunk", {"source": source.name}, pluck="knowledge_base")
		self.assertEqual(set(chunks), {other.name})

		with self.subTest("not while processing"):
			source.db_set("status", "Processing", update_modified=False)
			source.knowledge_base = self.kb.name
			with self.assertRaisesRegex(frappe.ValidationError, "still processing"):
				source.save()

	def test_sync_due_sources_enqueues_only_auto_sync_doctypes(self):
		auto = self._source()
		auto.db_set("auto_sync", 1, update_modified=False)
		manual = self._source()
		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion"):
			text = frappe.get_doc(
				{
					"doctype": "Flow Knowledge Source",
					"knowledge_base": self.kb.name,
					"source_type": "Text",
					"title": "Text Source",
					"content": "not a doctype",
					"auto_sync": 1,
				}
			).insert()
		for source in (manual, text):
			source.db_set("status", "Completed", update_modified=False)

		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as mock:
			sync_due_sources()
		enqueued = {call.args[0] for call in mock.call_args_list}

		self.assertIn(auto.name, enqueued)
		self.assertNotIn(manual.name, enqueued)
		self.assertNotIn(text.name, enqueued)

	def test_a_restored_site_rebuilds_every_source(self):
		self._todo("SYNCTEST alpha")
		source = self._source()
		self._sync(source.name)
		store.drop_table()  # a restore brings back the chunk rows, not the store

		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as mock:
			sync_due_sources()
		mock.assert_called_once_with(source.name, rebuild=True, only_if_pending=False)

	def test_resync_after_restore_indexes_unchanged_rows_too(self):
		with self.set_user("test@example.com"):
			edited = self._todo("SYNCTEST refunds")
			unchanged = self._todo("SYNCTEST returns")
			source = self._source()
			self._sync(source.name)
			store.drop_table()
			edited.db_set("description", "SYNCTEST refunds edited")
			self._sync(source.name)

		self.assertEqual(self._references(source.name), {edited.name, unchanged.name})
		self._assert_store_mirrors_chunks(source.name)

	def test_sources_waiting_after_a_model_change_are_not_synced_twice(self):
		self._todo("SYNCTEST alpha")
		source = self._source()
		self._sync(source.name)
		store.drop_table()  # as a model change does, before the jobs it queues run
		source.db_set("status", "Pending", update_modified=False)

		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as mock:
			sync_due_sources()
		mock.assert_called_once_with(source.name, rebuild=True, only_if_pending=True)

	def test_resync_finishes_a_model_change_skipped_while_flow_was_off(self):
		edited = self._todo("SYNCTEST one")
		unchanged = self._todo("SYNCTEST two")
		source = self._source()
		self._sync(source.name)
		other = _make_model(title="Embed Model Other", model_id="openai/text-embedding-3-large")

		with (
			self.set_user("test@example.com"),
			patch("frappe.flow.knowledge.embedder.probe_dimension", return_value=DIM),
			patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as enqueue,
		):
			settings = frappe.get_doc("Flow Knowledge Settings")
			settings.embedding_model = other.name
			settings.save()
			store.drop_table()
			with patch.dict(frappe.local.conf, {"disable_flow": 1}):
				self._sync(*enqueue.call_args.args, **enqueue.call_args.kwargs).assert_not_called()

			store.ensure_table_for_dimension(DIM)
			edited.db_set("description", "SYNCTEST edited")
			enqueue.reset_mock()
			source.reload().resync()
			self._sync(*enqueue.call_args.args, **enqueue.call_args.kwargs)

		self.assertEqual(self._references(source.name), {edited.name, unchanged.name})
		self._assert_store_mirrors_chunks(source.name)
		self._sync(source.name).assert_not_called()

	def test_a_source_missing_from_the_store_is_rebuilt(self):
		self._todo("SYNCTEST alpha")
		indexed, missing = self._source(), self._source()
		self._sync(indexed.name)
		self._sync(missing.name)
		store.delete(source=missing.name)

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as mock:
			sync_due_sources()
		mock.assert_called_once_with(missing.name, rebuild=True, deduplicate=True)

	def test_a_rebuild_skipped_while_flow_was_off_runs_the_next_day(self):
		self._todo("SYNCTEST alpha")
		source = self._source()
		self._sync(source.name)
		with patch.dict(frappe.local.conf, {"disable_flow": 1}):
			with patch("frappe.flow.knowledge.ingest.enqueue_ingestion"):
				source.reload().resync(rebuild=True)
			self._sync(source.name, rebuild=True).assert_not_called()

		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as mock:
			sync_due_sources()
		mock.assert_called_once_with(source.name, rebuild=True, deduplicate=True, only_if_pending=True)
		self._sync(source.name, rebuild=True, only_if_pending=True).assert_called_once()

	def test_resync_applies_a_chunk_size_saved_while_flow_was_off(self):
		with (
			self.set_user("test@example.com"),
			patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as enqueue,
		):
			row = self._todo("SYNCTEST " + "A refund takes 3 days. " * 6)
			source = self._source()
			self._sync(source.name)
			(original,) = self._content(source.name, row.name)

			with patch.dict(frappe.local.conf, {"disable_flow": 1}):
				source.reload().chunk_size = 60
				source.save()
			enqueue.assert_not_called()
			source.reload().resync()
			self._sync(*enqueue.call_args.args, **enqueue.call_args.kwargs)

		self.assertCountEqual(
			self._content(source.name, row.name), chunk_text(original, chunk_size=60, overlap=20)
		)
		self._assert_store_mirrors_chunks(source.name)

	def test_resync_finishes_a_skipped_rebuild_even_when_the_text_is_unchanged(self):
		with (
			self.set_user("test@example.com"),
			patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as enqueue,
		):
			self._todo("SYNCTEST unchanged")
			source = self._source()
			self._sync(source.name)
			source.reload().resync(rebuild=True)
			with patch.dict(frappe.local.conf, {"disable_flow": 1}):
				self._sync(*enqueue.call_args.args, **enqueue.call_args.kwargs).assert_not_called()

			source.reload().resync()
			self._sync(*enqueue.call_args.args, **enqueue.call_args.kwargs).assert_called_once()

		self._assert_store_mirrors_chunks(source.name)
		self._sync(source.name).assert_not_called()

	def test_an_edit_made_while_flow_was_off_reaches_a_plain_resync(self):
		edited = self._todo("SYNCTEST alpha", status="Closed")
		source = self._source()
		self._sync(source.name)
		source.reload().content_fields = "description, status"
		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion"):
			with patch.dict(frappe.local.conf, {"disable_flow": 1}):
				source.save()
				self._sync(source.name, rebuild=True).assert_not_called()
			source.reload().resync()
		self._sync(source.name).assert_called_once()
		self.assertIn("Status: Closed", " ".join(self._content(source.name, edited.name)))

		# nothing changed since, so a second resync embeds nothing
		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion"):
			source.reload().resync()
		self._sync(source.name).assert_not_called()

	def test_saving_a_source_leaves_its_chunks_to_the_worker(self):
		with self.set_user("test@example.com"), patch("frappe.flow.knowledge.ingest.enqueue_ingestion"):
			row = self._todo("SYNCTEST alpha", status="Closed")
			source = self._source()
			self._sync(source.name)
			chunks = self._chunks(source.name)

			source.reload().content_fields = "description, status"
			source.save()
			self.assertEqual(self._chunks(source.name), chunks)
			self._sync(source.name)
			self.assertIn("Status: Closed", " ".join(self._content(source.name, row.name)))

	def test_a_pending_source_synced_meanwhile_is_not_synced_again(self):
		self._todo("SYNCTEST alpha")
		source = self._source()
		self._sync(source.name).assert_called_once()
		self._sync(source.name, rebuild=True, only_if_pending=True).assert_not_called()
		self.assertEqual(source.reload().status, "Completed")


class TestRetriever(IntegrationTestCase):
	def setUp(self):
		store.drop_table()
		self.model = _make_model()
		_set_settings(
			embedding_model=self.model.name,
			embedding_dimension=DIM,
			chunk_size=200,
			chunk_overlap=20,
		)
		self.kb = frappe.get_doc({"doctype": "Flow Knowledge Base", "title": "Retrieve KB"}).insert()

	def tearDown(self):
		store.drop_table()
		frappe.db.rollback()

	def _fake_embed(self, texts, **kwargs):
		return [[0.1, 0.2, 0.3, 0.4]] * len(texts)

	def _ingest(self, source_name):
		with (
			patch(EMBED, side_effect=self._fake_embed),
			patch.object(frappe.db, "commit"),
			patch.object(frappe.db, "rollback"),
		):
			ingest_source(source_name)

	def _text_source(self, kb, content, title="Doc"):
		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion"):
			source = frappe.get_doc(
				{
					"doctype": "Flow Knowledge Source",
					"knowledge_base": kb,
					"source_type": "Text",
					"title": title,
					"content": content,
				}
			).insert()
		self._ingest(source.name)
		return source

	def _retrieve(self, query, **kwargs):
		with patch(EMBED, side_effect=self._fake_embed):
			return retrieve(query, **kwargs)

	def test_retrieval_searches_only_the_given_enabled_knowledge_bases(self):
		other = frappe.get_doc({"doctype": "Flow Knowledge Base", "title": "Other KB"}).insert()
		mine = self._text_source(self.kb.name, "laptop onboarding steps. " * 4)
		self._text_source(other.name, "laptop onboarding steps. " * 4, title="Other Doc")

		for kbs in ([self.kb.name], [self.kb.name, "No Such KB"]):
			with self.subTest(kbs=kbs):
				results = self._retrieve("laptop", kbs=kbs)
				self.assertTrue(results)
				self.assertTrue(all("laptop" in r["content"] for r in results))
				self.assertTrue(all(r["source"] == mine.title for r in results))

		self.assertEqual(self._retrieve("   ", kbs=[self.kb.name]), [])
		# an empty scope is refused, never read as every knowledge base
		with self.assertRaises(frappe.ValidationError):
			retrieve("laptop", kbs=[])
		frappe.db.set_value("Flow Knowledge Base", self.kb.name, "enabled", 0)
		self.assertEqual(self._retrieve("laptop", kbs=[self.kb.name]), [])

	def test_the_search_type_decides_whether_text_is_searched(self):
		for search_type, text in (("Vector", None), ("Hybrid", "laptop")):
			with self.subTest(search_type):
				frappe.db.set_single_value("Flow Knowledge Settings", "search_type", search_type)
				with patch("frappe.flow.knowledge.store.search", return_value=[]) as mock:
					self._retrieve("laptop", kbs=[self.kb.name])
				self.assertEqual(mock.call_args.kwargs["text"], text)


class TestKnowledgeBuilder(IntegrationTestCase):
	def setUp(self):
		store.drop_table()
		self.model = _make_model()
		_set_settings(
			embedding_model=self.model.name,
			embedding_dimension=DIM,
			chunk_size=200,
			chunk_overlap=20,
		)

	def tearDown(self):
		store.drop_table()
		frappe.db.rollback()

	def _fake_embed(self, texts, **kwargs):
		return [[0.1, 0.2, 0.3, 0.4]] * len(texts)

	def _add(self, add, *args):
		with (
			patch(EMBED, side_effect=self._fake_embed),
			patch.object(frappe.db, "commit"),
			patch.object(frappe.db, "rollback"),
		):
			return add(*args)

	def _assert_searchable(self, kb, source_name):
		source = frappe.get_doc("Flow Knowledge Source", source_name)
		self.assertEqual(source.source_type, "Text")
		with patch(EMBED, side_effect=self._fake_embed):
			results = retrieve("laptop", kbs=[kb.name])
		self.assertTrue(results)
		self.assertTrue(all(r["source"] == source.title for r in results))
		return source

	def test_add_text_refuses_to_create_a_source_while_flow_is_off(self):
		with self.set_user("test@example.com"):
			kb = Knowledge("Builder KB")
			with (
				patch.dict(frappe.local.conf, {"disable_flow": 1}),
				self.assertRaisesRegex(frappe.PermissionError, "Flow is turned off"),
			):
				kb.add_text("Refund policy")

			self.assertFalse(frappe.db.exists("Flow Knowledge Source", {"knowledge_base": kb.name}))

	def test_added_text_and_local_files_are_searchable_on_return(self):
		import os
		import tempfile

		kb = Knowledge("Builder KB")
		self.assertEqual(Knowledge("Builder KB").name, kb.name)
		self.assertEqual(frappe.db.count("Flow Knowledge Base", {"title": "Builder KB"}), 1)
		with patch("frappe.flow.knowledge.ingest.enqueue_ingestion") as enqueue:
			source_name = self._add(kb.add_text, "laptop setup guide for new employees. " * 4)
		enqueue.assert_not_called()
		self.assertEqual(self._assert_searchable(kb, source_name).knowledge_base, kb.name)

		fd, path = tempfile.mkstemp(suffix=".txt")
		try:
			with os.fdopen(fd, "w") as handle:
				handle.write("laptop provisioning runbook for it staff. " * 4)
			local_kb = Knowledge("Local File KB")
			source_name = self._add(local_kb.add_local_file, path)
		finally:
			os.unlink(path)
		self.assertEqual(self._assert_searchable(local_kb, source_name).title, os.path.basename(path))

	def test_add_doctype_translates_fields_and_filters(self):
		kb = Knowledge("DocType KB")
		with patch("frappe.flow.knowledge.ingest.ingest_source") as ingest:
			source_name = kb.add_doctype(
				"ToDo",
				content_fields=["description", "status"],
				filters={"status": "Open"},
			)

		source = frappe.get_doc("Flow Knowledge Source", source_name)
		self.assertEqual(source.source_type, "DocType")
		self.assertEqual(source.reference_doctype, "ToDo")
		self.assertEqual(source.content_fields, "description, status")
		self.assertEqual(json.loads(source.filters), {"status": "Open"})
		ingest.assert_called_once_with(source_name)


class TestKnowledgeSearchTool(IntegrationTestCase):
	def setUp(self):
		_set_settings(embedding_model=_make_model().name)

	def tearDown(self):
		frappe.db.rollback()

	def _search_tool(self, knowledge):
		from frappe.flow.tools.builtins import bind_search_knowledge

		return bind_search_knowledge([kb.name for kb in knowledge])

	def test_the_tool_takes_only_a_query_and_searches_its_bound_bases(self):
		first = Knowledge("KB One")
		second = Knowledge("KB Two")
		search = self._search_tool([first, second])
		self.assertEqual(set(search.parameters["properties"]), {"query"})
		with patch("frappe.flow.knowledge.retriever.retrieve", return_value=[]) as mock:
			search(query="hi", ctx=CTX)
		mock.assert_called_once_with("hi", kbs=[first.name, second.name])

	def test_the_description_lists_bound_bases_that_have_one(self):
		kb = Knowledge("Travel KB", description="Company travel and reimbursement policy.")
		search = self._search_tool([kb])
		self.assertIn("Travel KB", search.description)
		self.assertIn("Company travel and reimbursement policy.", search.description)

		search = self._search_tool([Knowledge("Plain KB")])
		self.assertNotIn("This agent's knowledge bases:", search.description)


class TestAttachmentStore(IntegrationTestCase):
	def setUp(self):
		attachment_store.drop_table()

	def tearDown(self):
		attachment_store.drop_table()

	def _seed(self):
		attachment_store.ensure_table(DIM)
		attachment_store.add(
			"SES-a",
			"ATT-1",
			["wifi not connecting on macbook", "printer not detected on windows"],
			[[1.0, 0.0, 0.0, 0.0], [0.0, 1.0, 0.0, 0.0]],
		)
		attachment_store.add("SES-b", "ATT-2", ["how to set up your laptop"], [[0.9, 0.1, 0.0, 0.0]])

	def test_the_table_is_recreated_for_a_new_dimension(self):
		self.assertEqual(attachment_store.search([1.0, 0.0, 0.0, 0.0], session="SES-a"), [])
		with self.assertRaises(ValueError):
			attachment_store.ensure_table(0)

		attachment_store.ensure_table(DIM)
		attachment_store.ensure_table(DIM)
		self.assertTrue(attachment_store._table_exists())
		with self.assertRaises(ValueError):
			attachment_store.add("SES-a", "ATT-1", ["one", "two"], [[1.0, 0.0, 0.0, 0.0]])

		self._seed()
		attachment_store.ensure_table(DIM + 1)  # different width -> dropped and recreated
		self.assertEqual(attachment_store.search([1.0, 0.0, 0.0, 0.0, 0.0], session="SES-a"), [])

	def test_a_row_id_reused_by_another_session_is_not_returned(self):
		attachment_store.ensure_table(DIM)
		attachment_store.add("SES-a", "ATT-1", ["printer of a"], [[1.0, 0.0, 0.0, 0.0]])
		keyword_search = store._keyword_search

		def reuse_the_row_id(*args):
			found = keyword_search(*args)
			attachment_store.delete(session="SES-a")
			attachment_store.add("SES-b", "ATT-2", ["printer of b"], [[1.0, 0.0, 0.0, 0.0]])
			return found

		with patch.object(store, "_keyword_search", side_effect=reuse_the_row_id):
			hits = attachment_store.search([1.0, 0.0, 0.0, 0.0], session="SES-a", text="printer")
		self.assertEqual(hits, [])

	def test_a_zero_vector_is_left_out_of_vector_search(self):
		attachment_store.ensure_table(DIM)
		attachment_store.add("SES-a", "ATT-1", ["zero", "one"], [[0.0, 0.0, 0.0, 0.0], [1.0, 0.0, 0.0, 0.0]])
		hits = attachment_store.search([1.0, 0.0, 0.0, 0.0], session="SES-a")
		self.assertEqual([hit["content"] for hit in hits], ["one"])
		self.assertEqual(attachment_store.search([0.0, 0.0, 0.0, 0.0], session="SES-a"), [])

	def test_search_is_scoped_to_one_session(self):
		self._seed()
		with self.assertRaises(ValueError):
			attachment_store.search([1.0, 0.0, 0.0, 0.0], session="")

		hits = attachment_store.search([1.0, 0.0, 0.0, 0.0], session="SES-a", limit=5)
		self.assertTrue(hits)
		self.assertTrue(all("laptop" not in h["content"] for h in hits))  # SES-b not leaked
		hits = attachment_store.search([0.9, 0.1, 0.0, 0.0], session="SES-b", limit=5)
		self.assertEqual(
			[(h["attachment"], h["content"]) for h in hits], [("ATT-2", "how to set up your laptop")]
		)

		hits = attachment_store.search([1.0, 0.0, 0.0, 0.0], session="SES-a", text="printer", limit=2)
		self.assertTrue(any("printer" in h["content"] for h in hits))

	def test_delete_by_session_or_attachment(self):
		with self.assertRaises(ValueError):
			attachment_store.delete()
		for criteria, emptied, kept in (
			({"session": "SES-a", "attachment": "ATT-1"}, ["SES-a"], []),
			({"session": "SES-b"}, ["SES-b"], []),
			({"session": ["SES-a", "SES-b"]}, ["SES-a", "SES-b"], []),
			({"session": ["SES-a"]}, ["SES-a"], ["SES-b"]),
			({"session": []}, [], ["SES-b"]),
		):
			with self.subTest(criteria=criteria):
				attachment_store.drop_table()
				self._seed()
				attachment_store.delete(**criteria)
				for session in emptied:
					self.assertEqual(
						attachment_store.search([1.0, 0.0, 0.0, 0.0], session=session, limit=5), []
					)
				for session in kept:
					self.assertTrue(attachment_store.search([1.0, 0.0, 0.0, 0.0], session=session, limit=5))


class TestRetrieveAttachments(IntegrationTestCase):
	def setUp(self):
		attachment_store.drop_table()
		self.model = _make_model()
		_set_settings(embedding_model=self.model.name, embedding_dimension=DIM, search_type="Hybrid")
		attachment_store.ensure_table(DIM)
		self.file = frappe.get_doc(
			{"doctype": "File", "file_name": "refunds.txt", "content": "refunds", "is_private": 1}
		).insert(ignore_permissions=True)
		attachment_store.add(
			"SES-x",
			self.file.name,
			["the refund policy allows returns within thirty days"],
			[[1.0, 0.0, 0.0, 0.0]],
		)

	def tearDown(self):
		attachment_store.drop_table()
		frappe.db.rollback()

	def _fake_embed(self, texts, **kwargs):
		return [[1.0, 0.0, 0.0, 0.0]] * len(texts)

	def test_retrieval_is_scoped_to_the_session(self):
		with patch(EMBED, side_effect=self._fake_embed):
			results = retrieve_attachments("refund", session="SES-x")
			self.assertEqual(retrieve_attachments("refund", session="SES-other"), [])
		self.assertTrue(results)
		self.assertIn("refund", results[0]["content"])

		self.assertEqual(retrieve_attachments("refund", session=""), [])
		with patch(EMBED) as mocked:
			self.assertEqual(retrieve_attachments("   ", session="SES-x"), [])
		mocked.assert_not_called()  # no embedding call for an empty query

	def test_retrieval_leaves_out_a_file_the_user_cannot_read(self):
		self.addCleanup(frappe.set_user, "Administrator")
		with patch(EMBED, side_effect=self._fake_embed):
			self.assertEqual(
				[hit["attachment"] for hit in retrieve_attachments("refund", session="SES-x")],
				[self.file.name],
			)
			frappe.set_user("test@example.com")
			self.assertEqual(retrieve_attachments("refund", session="SES-x"), [])

	def test_a_file_the_user_cannot_read_does_not_crowd_out_one_they_can(self):
		public = frappe.get_doc(
			{"doctype": "File", "file_name": "public.txt", "content": "refunds", "is_private": 0}
		).insert(ignore_permissions=True)
		# more unreadable chunks than one search returns, each a better match than the readable one
		many = attachment_store.MAX_SEARCH_LIMIT + 1
		attachment_store.add("SES-x", self.file.name, ["refund rules"] * many, self._fake_embed([""] * many))
		attachment_store.add("SES-x", public.name, ["refunds in short"], [[1.0, 0.0, 0.0, 0.0]])
		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test@example.com")
		with patch(EMBED, side_effect=self._fake_embed):
			hits = retrieve_attachments("refund", session="SES-x", limit=1)
		self.assertEqual([hit["attachment"] for hit in hits], [public.name])

	def test_the_search_type_decides_whether_text_is_searched(self):
		for search_type, text in (("Vector", None), ("Hybrid", "refund")):
			with self.subTest(search_type):
				_set_settings(search_type=search_type)
				with (
					patch(EMBED, side_effect=self._fake_embed),
					patch.object(attachment_store, "search", return_value=[]) as mocked,
				):
					retrieve_attachments("refund", session="SES-x")
				self.assertEqual(mocked.call_args.kwargs["text"], text)


class TestSystemGeneratedProtection(IntegrationTestCase):
	"""Desk edits can't break app-owned system rows; the app's sync (ignore_permissions) can."""

	def setUp(self):
		self.model = _make_model()
		_set_settings(embedding_model=self.model.name, embedding_dimension=DIM)

	def tearDown(self):
		frappe.db.rollback()

	def _kb(self, system=True, title="Builtin KB"):
		return frappe.get_doc(
			{"doctype": "Flow Knowledge Base", "title": title, "is_system_generated": int(system)}
		).insert()

	def _source(self, kb, system=True, **values):
		values.setdefault("source_type", "Text")
		values.setdefault("title", "Builtin Source")
		values.setdefault("content", "some indexed content")
		doc = frappe.get_doc(
			{
				"doctype": "Flow Knowledge Source",
				"knowledge_base": kb.name,
				"is_system_generated": int(system),
				**values,
			}
		)
		doc.flags.skip_auto_ingest = True
		return doc.insert()

	def test_a_system_generated_kb_is_deleted_only_by_its_app_and_never_renamed(self):
		from frappe.model.rename_doc import rename_doc

		kb = self._kb()
		with (
			self.subTest("delete"),
			self.assertRaisesRegex(frappe.ValidationError, "Cannot delete standard"),
		):
			frappe.delete_doc("Flow Knowledge Base", kb.name)
		with (
			self.subTest("rename"),
			self.assertRaisesRegex(frappe.ValidationError, "Cannot rename standard"),
		):
			frappe.rename_doc("Flow Knowledge Base", kb.name, "Renamed KB")
		with (
			self.subTest("rename as the app"),
			self.assertRaisesRegex(frappe.ValidationError, "Cannot rename standard"),
		):
			rename_doc("Flow Knowledge Base", kb.name, "Renamed KB", ignore_permissions=True)
		with (
			self.subTest("unset the flag"),
			self.assertRaisesRegex(frappe.ValidationError, "Cannot turn off Is Standard"),
		):
			frappe.get_doc("Flow Knowledge Base", kb.name).update({"is_system_generated": 0}).save()

		frappe.delete_doc("Flow Knowledge Base", kb.name, ignore_permissions=True)
		self.assertFalse(frappe.db.exists("Flow Knowledge Base", kb.name))
		regular = self._kb(system=False, title="User KB")
		frappe.delete_doc("Flow Knowledge Base", regular.name)
		self.assertFalse(frappe.db.exists("Flow Knowledge Base", regular.name))

	def test_desk_may_edit_only_the_content_of_a_system_generated_source(self):
		source = self._source(self._kb())

		def saved():
			return frappe.get_doc("Flow Knowledge Source", source.name)

		with (
			self.subTest("delete"),
			self.assertRaisesRegex(frappe.ValidationError, "Cannot delete standard"),
		):
			frappe.delete_doc("Flow Knowledge Source", source.name)
		with (
			self.subTest("change type"),
			self.assertRaisesRegex(frappe.ValidationError, "Cannot change Source Type"),
		):
			saved().update({"source_type": "URL", "url": "https://example.com"}).save()
		with (
			self.subTest("unset the flag"),
			self.assertRaisesRegex(frappe.ValidationError, "Cannot turn off Is Standard"),
		):
			saved().update({"is_system_generated": 0}).save()

		saved().update({"content": "refreshed content"}).save()
		self.assertEqual(
			frappe.db.get_value("Flow Knowledge Source", source.name, "content"), "refreshed content"
		)
		saved().update({"source_type": "URL", "url": "https://example.com"}).save(ignore_permissions=True)
		self.assertEqual(frappe.db.get_value("Flow Knowledge Source", source.name, "source_type"), "URL")
