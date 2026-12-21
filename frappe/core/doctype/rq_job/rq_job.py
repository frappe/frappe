# Copyright (c) 2022, Frappe Technologies and contributors
# For license information, please see license.txt

import functools
import re

from rq.command import send_stop_job_command
from rq.exceptions import InvalidJobOperation, NoSuchJobError
from rq.job import Job
from rq.queue import Queue

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import (
	cint,
	compare,
	convert_utc_to_system_timezone,
	create_batch,
	make_filter_dict,
)
from frappe.utils.background_jobs import get_queue_args, get_queues, get_redis_conn

QUEUES = ["default", "long", "short"]
JOB_STATUSES = ["queued", "started", "failed", "finished", "deferred", "scheduled", "canceled"]
MAX_MATCHED_JOBS = 5000


def check_permissions(method):
	@functools.wraps(method)
	def wrapper(*args, **kwargs):
		frappe.only_for("System Manager")
		job = args[0].job
		if not for_current_site(job):
			raise frappe.PermissionError

		return method(*args, **kwargs)

	return wrapper


class RQJob(Document):
	_DOCTYPE_NAME = "RQ Job"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		arguments: DF.Code | None
		ended_at: DF.Datetime | None
		exc_info: DF.Code | None
		job_id: DF.Data | None
		job_name: DF.Data | None
		queue: DF.Literal["default", "short", "long"]
		started_at: DF.Datetime | None
		status: DF.Literal["queued", "started", "finished", "failed", "deferred", "scheduled", "canceled"]
		time_taken: DF.Duration | None
		timeout: DF.Duration | None
	# end: auto-generated types

	def load_from_db(self):
		try:
			job = Job.fetch(self.name, connection=get_redis_conn())
		except NoSuchJobError:
			raise frappe.DoesNotExistError

		if not for_current_site(job):
			raise frappe.PermissionError

		self.init_from_dict(serialize_job(job))
		self._job_obj = job

	@property
	def job(self):
		return self._job_obj

	@staticmethod
	def get_list(
		filters=None, start=0, page_length=20, order_by="creation desc", fields=None, as_list=False, **kwargs
	):
		matched_job_ids = RQJob.get_matching_job_ids(filters=filters)

		conn = get_redis_conn()
		jobs = [serialize_job(job) for job in Job.fetch_many(job_ids=matched_job_ids, connection=conn) if job]

		order_desc = "desc" in order_by
		jobs = sorted(jobs, key=lambda j: j.creation, reverse=order_desc)
		jobs = jobs[start : start + page_length]

		if as_list:
			fields = fields or ["name"]
			return [[job.get(f) if isinstance(f, str) else None for f in fields] for job in jobs]

		return jobs

	@staticmethod
	def get_matching_job_ids(filters) -> list[str]:
		filters = make_filter_dict(filters or [])

		queues = _eval_filters(filters.get("queue"), QUEUES + get_custom_queues())
		status_filter = has_filter_value(filters.get("status"))
		job_name_filter = has_filter_value(filters.get("job_name"))
		name_filter = has_filter_value(filters.get("name"))

		matched_job_ids = []
		for queue in get_queues():
			# RQ keys are prefixed with the bench path (e.g. `...bench:long`);
			# split on ":" and compare the short name exactly. `endswith` alone
			# would false-match custom queues whose name is a suffix of a
			# standard one (e.g. `schedulelong` under `queue=long`).
			if queue.name.rsplit(":", 1)[-1] not in queues:
				continue
			for status in JOB_STATUSES:
				matched_job_ids.extend(fetch_job_ids(queue, status))

		matched_job_ids = list(dict.fromkeys(filter_current_site_jobs(matched_job_ids)))
		matched_job_ids = _eval_filters(name_filter, matched_job_ids)

		if job_name_filter:
			matched_job_ids = filter_job_ids_by_field(matched_job_ids, job_name_filter, get_job_name)

		if status_filter:
			matched_job_ids = filter_job_ids_by_field(matched_job_ids, status_filter, get_job_status)

		return matched_job_ids[:MAX_MATCHED_JOBS]

	@check_permissions
	def delete(self):
		self.job.delete()

	@check_permissions
	def stop_job(self):
		try:
			send_stop_job_command(connection=get_redis_conn(), job_id=self.job_id)
		except InvalidJobOperation:
			frappe.msgprint(_("Job is not running."), title=_("Invalid Operation"))

	@check_permissions
	def cancel(self):
		if self.status == "queued":
			self.job.cancel()
		else:
			frappe.msgprint(
				_("Job is in {0} state and can't be cancelled").format(self.status),
				title=_("Invalid Operation"),
			)

	@staticmethod
	def get_count(filters=None) -> int:
		return len(RQJob.get_matching_job_ids(filters))

	# None of these methods apply to virtual job doctype, overriden for sanity.
	@staticmethod
	def get_stats():
		return {}

	def db_insert(self, *args, **kwargs):
		pass

	def db_update(self, *args, **kwargs):
		pass


def serialize_job(job: Job) -> frappe._dict:
	modified = job.last_heartbeat or job.ended_at or job.started_at or job.created_at
	queue_args = get_queue_args(job)
	job_kwargs = queue_args.get("kwargs", {})
	job_name = job_kwargs.get("job_type") or str(queue_args.get("job_name", job.description))
	if job_name == "frappe.utils.background_jobs.run_doc_method":
		doctype = job_kwargs.get("doctype")
		doc_method = job_kwargs.get("doc_method")
		if doctype and doc_method:
			job_name = f"{doctype}.{doc_method}"

	# function objects have this repr: '<function functionname at 0xmemory_address >'
	# This regex just removes unnecessary things around it.
	if matches := re.match(r"<function (?P<func_name>.*) at 0x.*>", job_name):
		job_name = matches.group("func_name")

	exc_info = None

	# Get exc_string from the job result if it exists
	if job_result := job.latest_result():
		exc_info = job_result.exc_string

	return frappe._dict(
		name=job.id,
		job_id=job.id,
		queue=job.origin.rsplit(":", 1)[1],
		job_name=job_name,
		# Use the fetched status: a re-read raises if the job expired after the fetch.
		status=job.get_status(refresh=False),
		started_at=convert_utc_to_system_timezone(job.started_at) if job.started_at else "",
		ended_at=convert_utc_to_system_timezone(job.ended_at) if job.ended_at else "",
		time_taken=(job.ended_at - job.started_at).total_seconds() if job.ended_at else "",
		exc_info=exc_info,
		arguments=frappe.as_json(queue_args),
		timeout=job.timeout,
		creation=convert_utc_to_system_timezone(job.created_at),
		modified=convert_utc_to_system_timezone(modified),
		_comment_count=0,
		owner=queue_args.get("user"),
		modified_by=queue_args.get("user"),
	)


def for_current_site(job: Job) -> bool:
	return job.id.startswith(f"{frappe.local.site}||")


def filter_current_site_jobs(job_ids: list[str]) -> list[str]:
	site = frappe.local.site

	return [j for j in job_ids if j.startswith(f"{site}||")]


def _eval_filters(filter, values: list[str]) -> list[str]:
	if filter:
		operator, operand = filter
		return [val for val in values if compare(val, operator, operand)]
	return values


def has_filter_value(field_filter):
	if field_filter and field_filter[1] not in (None, ""):
		return field_filter
	return None


def get_job_name(job: Job) -> str:
	return serialize_job(job).job_name


def get_job_status(job: Job) -> str | None:
	try:
		return job.get_status(refresh=True)
	except InvalidJobOperation:
		return None


def filter_job_ids_by_field(job_ids: list[str], field_filter, get_field_value) -> list[str]:
	operator, operand = field_filter

	conn = get_redis_conn()
	matched_ids = []
	for job in Job.fetch_many(job_ids=job_ids, connection=conn):
		if not job:
			continue
		value = get_field_value(job)
		if value is not None and compare(value, operator, operand):
			matched_ids.append(job.id)

	return matched_ids


def fetch_job_ids(queue: Queue, status: str) -> list[str]:
	registry_map = {
		"queued": queue,  # self
		"started": queue.started_job_registry,
		"finished": queue.finished_job_registry,
		"failed": queue.failed_job_registry,
		"deferred": queue.deferred_job_registry,
		"scheduled": queue.scheduled_job_registry,
		"canceled": queue.canceled_job_registry,
	}

	registry = registry_map.get(status)
	if registry is not None:
		if isinstance(registry, Queue):
			job_ids = registry.get_job_ids()
		else:
			job_ids = registry.get_job_ids(cleanup=False)
		return [j for j in job_ids if j]

	return []


@frappe.whitelist(methods=["POST"])
def remove_failed_jobs():
	frappe.only_for("System Manager")
	for queue in get_queues():
		fail_registry = queue.failed_job_registry
		failed_jobs = filter_current_site_jobs(fail_registry.get_job_ids(cleanup=False))

		# Delete in batches to avoid loading too many things in memory
		conn = get_redis_conn()
		for job_ids in create_batch(failed_jobs, 100):
			for job in Job.fetch_many(job_ids=job_ids, connection=conn):
				job and fail_registry.remove(job, delete_job=True)


def get_all_queued_jobs():
	jobs = []
	for q in get_queues():
		jobs.extend(q.get_jobs())

	return [job for job in jobs if for_current_site(job)]


@frappe.whitelist(methods=["POST"])
def stop_job(job_id: str):
	frappe.get_doc("RQ Job", job_id).stop_job()


@frappe.whitelist(methods=["GET", "POST"])
def get_custom_queues():
	frappe.has_permission("RQ Job", throw=True)
	return list((frappe.conf.workers or {}).keys())
