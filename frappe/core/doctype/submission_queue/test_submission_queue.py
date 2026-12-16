# Copyright (c) 2022, Frappe Technologies and Contributors
# See license.txt

import time
import typing

import frappe
from frappe.core.doctype.doctype.test_doctype import new_doctype
from frappe.core.doctype.rq_job.rq_job import JOB_STATUSES, fetch_job_ids, filter_current_site_jobs
from frappe.model.document import Document
from frappe.tests import IntegrationTestCase, timeout
from frappe.tests.utils import delete_committed_docs, drop_test_doctypes
from frappe.tests.utils.test_capabilities import TestService, requires_test_service
from frappe.utils.background_jobs import get_queue, get_queues, get_redis_conn

if typing.TYPE_CHECKING:
	from rq.job import Job


@requires_test_service(TestService.BACKGROUND_WORKER)
class TestSubmissionQueue(IntegrationTestCase):
	@classmethod
	def setUpClass(cls):
		super().setUpClass()
		cls.queue = get_queue(qtype="default")
		drop_test_doctypes("Test Submission Queue")
		new_doctype("Test Submission Queue", is_submittable=True, queue_in_background=True).insert()
		# background workers load the DocType on their own connections
		frappe.db.commit()  # nosemgrep
		cls.addClassCleanup(drop_test_doctypes, "Test Submission Queue")
		# the queued jobs keep the documents they act on, and RQ Job cannot list them without the DocType
		cls.addClassCleanup(delete_jobs_holding, "Test Submission Queue")
		cls.addClassCleanup(cls.delete_submissions)

	@staticmethod
	def delete_submissions():
		frappe.db.rollback()
		names = frappe.get_all("Submission Queue", {"ref_doctype": "Test Submission Queue"}, pluck="name")
		delete_committed_docs("Submission Queue", *names)

	@timeout(seconds=20)
	def check_status(self, job: "Job", status, wait=True):
		if wait:
			while True:
				if job.is_queued or job.is_started:
					time.sleep(0.2)
				else:
					break
		self.assertEqual(frappe.get_doc("RQ Job", job.id).status, status)

	def test_queue_operation(self):
		from frappe.core.doctype.submission_queue.submission_queue import queue_submission

		d = frappe.new_doc("Test Submission Queue")
		d.update({"some_fieldname": "Random"})
		d.insert()

		frappe.db.commit()  # the worker that submits it must see the document; nosemgrep
		queue_submission(d, "submit")
		with self.assertRaises(frappe.LinkExistsError):
			d.delete()
		frappe.db.commit()  # the job is queued, and its Submission Queue row seen, only after a commit; nosemgrep

		# Waiting for execution
		time.sleep(4)
		submission_queue = frappe.get_last_doc("Submission Queue")

		# Test queueing / starting
		job = self.queue.fetch_job(submission_queue.job_id)
		# Test completion
		self.check_status(job, status="finished")

		d.reload()
		d.cancel()
		d.delete()
		self.assertFalse(frappe.db.exists("Submission Queue", submission_queue.name))

	def test_force_delete_cleans_up_queued_submission(self):
		d = frappe.get_doc(doctype="Test Submission Queue", some_fieldname="Random").insert()
		submission_queue = frappe.get_doc(
			doctype="Submission Queue",
			ref_doctype=d.doctype,
			ref_docname=d.name,
			status="Queued",
		)
		submission_queue.db_insert()

		d.delete(force=True)
		self.assertFalse(frappe.db.exists("Submission Queue", submission_queue.name))

	def test_cancel_operation(self):
		from frappe.core.doctype.submission_queue.submission_queue import queue_submission

		d = frappe.new_doc("Test Submission Queue")
		d.update({"some_fieldname": "Random"})
		d.insert()
		d.submit()
		frappe.db.commit()  # the worker that cancels it must see the submitted document; nosemgrep

		self.assertEqual(d.docstatus, 1)

		queue_submission(d, "Cancel")
		frappe.db.commit()  # the job is queued, and its Submission Queue row seen, only after a commit; nosemgrep

		time.sleep(4)
		submission_queue = frappe.get_last_doc("Submission Queue")

		job = self.queue.fetch_job(submission_queue.job_id)
		self.check_status(job, status="finished")

		d.reload()
		self.assertEqual(d.docstatus, 2)

	def test_cancel_on_cancelled_doc(self):
		from frappe.core.doctype.submission_queue.submission_queue import queue_submission

		d = frappe.new_doc("Test Submission Queue")
		d.update({"some_fieldname": "Random"})
		d.insert()
		d.submit()
		frappe.db.commit()  # the worker that runs the queued job must see the document; nosemgrep

		existing = frappe.get_doc(
			{
				"doctype": "Submission Queue",
				"ref_doctype": d.doctype,
				"ref_docname": d.name,
				"status": "Queued",
			}
		)
		existing.insert(d, "Cancel")
		frappe.db.commit()  # the worker that runs the queued job must see its Submission Queue row; nosemgrep

		initial_count = frappe.db.count(
			"Submission Queue", {"ref_doctype": d.doctype, "ref_docname": d.name, "status": "Queued"}
		)

		queue_submission(d, "Cancel")

		final_count = frappe.db.count(
			"Submission Queue", {"ref_doctype": d.doctype, "ref_docname": d.name, "status": "Queued"}
		)

		self.assertEqual(initial_count, final_count)

		delete_committed_docs(existing.doctype, existing.name)

	def test_latest_submission_requires_read_permission(self):
		from frappe.core.doctype.submission_queue.submission_queue import get_latest_submissions

		d = frappe.get_doc(doctype="Test Submission Queue", some_fieldname="Random").insert()

		self.addCleanup(frappe.set_user, "Administrator")
		frappe.set_user("test1@example.com")
		with self.assertRaises(frappe.PermissionError):
			get_latest_submissions(d.doctype, d.name)


def delete_jobs_holding(doctype: str) -> None:
	from rq.job import Job

	job_ids = {
		job_id for queue in get_queues() for status in JOB_STATUSES for job_id in fetch_job_ids(queue, status)
	}
	for job in Job.fetch_many(filter_current_site_jobs(list(job_ids)), connection=get_redis_conn()):
		if job and _holds_doc_of(job.kwargs, doctype):
			job.delete()


def _holds_doc_of(value, doctype: str) -> bool:
	if isinstance(value, Document):
		return value.doctype == doctype
	if isinstance(value, dict):
		return any(_holds_doc_of(item, doctype) for item in value.values())
	if isinstance(value, list | tuple):
		return any(_holds_doc_of(item, doctype) for item in value)
	return False
