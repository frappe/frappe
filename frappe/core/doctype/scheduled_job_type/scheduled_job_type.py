# Copyright (c) 2021, Frappe Technologies and contributors
# License: MIT. See LICENSE

import hashlib
import json
from datetime import datetime, timedelta
from functools import lru_cache

import click
from croniter import CroniterBadCronError, croniter

import frappe
from frappe import _
from frappe.app_state import get_disabled_modules
from frappe.model.document import Document
from frappe.utils import get_datetime, now_datetime
from frappe.utils.background_jobs import enqueue, is_job_enqueued

parse_cron = lru_cache(croniter)  # Cache parsed cron-expressions


class ScheduledJobType(Document):
	_DOCTYPE_NAME = "Scheduled Job Type"

	# begin: auto-generated types
	# This code is auto-generated. Do not modify anything in this block.

	from typing import TYPE_CHECKING

	if TYPE_CHECKING:
		from frappe.types import DF

		create_log: DF.Check
		cron_format: DF.Data
		frequency: DF.Literal[
			"All",
			"Hourly",
			"Hourly Long",
			"Hourly Maintenance",
			"Daily",
			"Daily Long",
			"Daily Maintenance",
			"Weekly",
			"Weekly Long",
			"Monthly",
			"Monthly Long",
			"Cron",
			"Yearly",
			"Annual",
		]
		last_execution: DF.Datetime | None
		method: DF.Data
		queue: DF.Literal["", "default", "short", "long"]
		scheduler_event: DF.Link | None
		server_script: DF.Link | None
		stopped: DF.Check
	# end: auto-generated types

	def validate(self):
		if self.frequency not in ("All", "Cron"):
			# force logging for all events other than All/Cron
			self.create_log = 1

		if self.frequency == "Cron":
			if not self.cron_format:
				frappe.throw(_("Cron format is required for job types with Cron frequency."))
			try:
				croniter(self.cron_format)
			except CroniterBadCronError:
				frappe.throw(
					_("{0} is not a valid Cron expression.").format(f"<code>{self.cron_format}</code>"),
					title=_("Bad Cron Expression"),
				)
		else:
			self.queue = ""

	@property
	def is_app_disabled(self) -> bool:
		"""True when this job belongs to an app that is disabled on this site."""
		if self.server_script:
			disabled_modules = get_disabled_modules()
			return (
				bool(disabled_modules)
				and frappe.db.get_value("Server Script", self.server_script, "module") in disabled_modules
			)
		return bool(self.method) and self.method.split(".", 1)[0] in frappe.get_disabled_apps()

	def enqueue(self, force=False) -> bool:
		if self.is_app_disabled:
			return False

		# enqueue event if last execution is done
		if self.is_event_due() or force:
			if not self.is_job_in_queue():
				enqueue(
					"frappe.core.doctype.scheduled_job_type.scheduled_job_type.run_scheduled_job",
					queue=self.get_queue_name(),
					job_type=self.method,  # Not actually used, kept for logging
					job_id=self.rq_job_id,
					scheduled_job_type=self.name,
				)
				return True
			else:
				frappe.logger("scheduler").error(
					f"Skipped queueing {self.method} because it was found in queue for {frappe.local.site}"
				)

		return False

	def is_event_due(self, current_time=None):
		"""Return true if event is due based on time lapsed since last execution"""
		# if the next scheduled event is before NOW, then its due!
		return self.get_next_execution() <= (current_time or now_datetime())

	def is_job_in_queue(self) -> bool:
		return is_job_enqueued(self.rq_job_id)

	@property
	def rq_job_id(self):
		"""Unique ID created to deduplicate jobs with single RQ call."""
		return f"scheduled_job||{self.name}"

	@property
	def next_execution(self):
		return self.get_next_execution()

	def get_next_execution(self):
		# Maintenance jobs run at random time, the time is specific to the site though.
		# This is done to avoid scheduling all maintenance task on all sites at the same time in
		# multitenant deployments.
		maintenance_offset = int(hashlib.sha1(frappe.local.site.encode()).hexdigest(), 16) % 60

		CRON_MAP = {
			"Yearly": "0 0 1 1 *",
			"Annual": "0 0 1 1 *",
			"Monthly": "0 0 1 * *",
			"Monthly Long": "0 0 1 * *",
			"Weekly": "0 0 * * 0",
			"Weekly Long": "0 0 * * 0",
			"Daily": "0 0 * * *",
			"Daily Long": "0 0 * * *",
			"Daily Maintenance": "0 0 * * *",
			"Hourly": "0 * * * *",
			"Hourly Long": "0 * * * *",
			"Hourly Maintenance": "0 * * * *",
			"All": f"*/{(frappe.get_conf().scheduler_interval or 240) // 60} * * * *",
		}

		if not self.cron_format:
			self.cron_format = CRON_MAP.get(self.frequency)

		# If this is a cold start then last_execution will not be set.
		# Creation is set as fallback because if very old fallback is set job might trigger
		# immediately, even when it's meant to be daily.
		# A dynamic fallback like current time might miss the scheduler interval and job will never start.
		last_execution = get_datetime(self.last_execution or self.creation)

		# an hourly run that starts after the hour would otherwise skip the next slot
		if self.frequency == "Hourly Maintenance":
			last_execution -= timedelta(minutes=maintenance_offset)
		next_execution = parse_cron(self.cron_format).get_next(datetime, start_time=last_execution)
		if self.frequency in ("Hourly Maintenance", "Daily Maintenance"):
			next_execution += timedelta(minutes=maintenance_offset)
		return next_execution

	def execute(self):
		if self.is_app_disabled:
			return

		if frappe.job:
			frappe.job.frequency = self.frequency
			frappe.job.cron_format = self.cron_format

		self.scheduler_log = None
		try:
			self.log_status("Start")
			if self.server_script:
				script_name = frappe.db.get_value("Server Script", self.server_script)
				if script_name:
					frappe.get_doc("Server Script", script_name).execute_scheduled_method()
			else:
				frappe.get_attr(self.method)()
			frappe.db.commit()
			self.log_status("Complete")
		except Exception:
			frappe.db.rollback()
			self.log_status("Failed")

	def log_status(self, status):
		# log file
		frappe.logger("scheduler").info(f"Scheduled Job {status}: {self.method} for {frappe.local.site}")
		self.update_scheduler_log(status)

	def update_scheduler_log(self, status):
		if not self.create_log:
			# self.get_next_execution will work properly iff self.last_execution is properly set
			self.db_set("last_execution", now_datetime(), update_modified=False)
			frappe.db.commit()
			return
		if not self.scheduler_log:
			self.scheduler_log = frappe.get_doc(
				doctype="Scheduled Job Log", scheduled_job_type=self.name
			).insert(ignore_permissions=True)
		self.scheduler_log.db_set("status", status)
		if frappe.debug_log:
			self.scheduler_log.db_set("debug_log", "\n".join(frappe.debug_log))
		if status == "Failed":
			self.scheduler_log.db_set("details", frappe.get_traceback(with_context=True))
		if status == "Start":
			self.db_set("last_execution", now_datetime(), update_modified=False)
		frappe.db.commit()

	def get_queue_name(self):
		if self.queue:
			return self.queue
		return "long" if ("Long" in self.frequency or "Maintenance" in self.frequency) else "default"

	def on_trash(self):
		frappe.db.delete("Scheduled Job Log", {"scheduled_job_type": self.name})


@frappe.whitelist(methods=["POST"])
def execute_event(doc: str | dict):
	frappe.only_for("System Manager")
	doc = frappe.parse_json(doc)
	frappe.get_doc("Scheduled Job Type", doc.get("name")).enqueue(force=True)
	return doc


@frappe.whitelist(methods=["POST"])
def skip_next_execution(doc: str | dict):
	frappe.only_for("System Manager")
	doc = frappe.parse_json(doc)
	doc: ScheduledJobType = frappe.get_doc("Scheduled Job Type", doc.get("name"))
	if doc.is_app_disabled:
		frappe.throw(_("Cannot modify a job of a disabled app"))

	doc.last_execution = doc.next_execution
	return doc.save()


def run_scheduled_job(scheduled_job_type: str, job_type: str | None = None):
	"""This is a wrapper function that runs a hooks.scheduler_events method"""
	if frappe.conf.maintenance_mode:
		raise frappe.InReadOnlyMode("Scheduled jobs can't run in maintenance mode.")
	try:
		frappe.get_doc("Scheduled Job Type", scheduled_job_type).execute()
	except Exception:
		print(frappe.get_traceback())


def sync_jobs(hooks: dict | None = None):
	frappe.reload_doc("core", "doctype", "scheduled_job_type")
	scheduler_events = hooks or get_scheduler_events()
	insert_events(scheduler_events)
	clear_events(scheduler_events)


def _collect_scheduler_events(apps: list[str]) -> dict:
	"""Collect merged `scheduler_events` hooks from the given app list."""
	hooks = {}
	for app in apps:
		frappe.append_hook(hooks, "events", frappe.get_hooks("scheduler_events", {}, app_name=app))
	return hooks.get("events", {})


def get_scheduler_events() -> dict:
	"""Collect `scheduler_events` from every installed app, disabled ones included.

	Disabled apps are skipped at enqueue time instead, so that a toggle does not delete
	their job rows along with `stopped` and `last_execution`.
	"""
	return _collect_scheduler_events(frappe.get_installed_apps())


def insert_events(scheduler_events: dict) -> list:
	cron_jobs, event_jobs = [], []
	for event_type in scheduler_events:
		events = scheduler_events.get(event_type)
		if isinstance(events, dict):
			cron_jobs += insert_cron_jobs(events)
		else:
			# hourly, daily etc
			event_jobs += insert_event_jobs(events, event_type)
	return cron_jobs + event_jobs


def insert_cron_jobs(events: dict) -> list:
	cron_jobs = []
	for cron_format in events:
		for event in events.get(cron_format):
			cron_jobs.append(event)
			insert_single_event("Cron", event, cron_format)
	return cron_jobs


def insert_event_jobs(events: list, event_type: str) -> list:
	event_jobs = []
	for event in events:
		event_jobs.append(event)
		frequency = event_type.replace("_", " ").title()
		insert_single_event(frequency, event)
	return event_jobs


def insert_single_event(frequency: str, event: str, cron_format: str | None = ""):
	try:
		frappe.get_attr(event)
	except Exception as e:
		click.secho(f"{event} is not a valid method: {e}", fg="yellow")
		return

	doc: ScheduledJobType

	if job_name := frappe.db.exists("Scheduled Job Type", {"method": event}):
		doc = frappe.get_doc("Scheduled Job Type", job_name)

		# Update only frequency and cron_format fields if they are different
		# Maintain existing values of other fields
		if doc.frequency != frequency or doc.cron_format != cron_format:
			doc.cron_format = cron_format
			doc.frequency = frequency
			doc.save()
	else:
		doc = frappe.get_doc(
			{
				"doctype": "Scheduled Job Type",
				"method": event,
				"cron_format": cron_format,
				"frequency": frequency,
			}
		)

		savepoint = "scheduled_job_type_creation"
		try:
			frappe.db.savepoint(savepoint)
			doc.insert()
		except frappe.UniqueValidationError:
			frappe.db.rollback(save_point=savepoint)
			doc.delete()
			doc.insert()


def clear_events(scheduler_events: dict):
	def event_exists(event) -> bool:
		if event.server_script:
			return True

		if event.scheduler_event:
			return True

		freq = frappe.scrub(event.frequency)
		if freq == "cron":
			return event.method in scheduler_events.get(freq, {}).get(event.cron_format, [])
		else:
			return event.method in scheduler_events.get(freq, [])

	for event in frappe.get_all("Scheduled Job Type", fields=["*"]):
		if not event_exists(event):
			frappe.delete_doc("Scheduled Job Type", event.name)


def get_disabled_app_job_methods() -> list[str]:
	methods = []
	for jobs in _collect_scheduler_events(frappe.get_disabled_apps()).values():
		if isinstance(jobs, dict):
			for method_list in jobs.values():
				methods.extend(method_list)
		else:
			methods.extend(jobs)
	return methods


def get_permission_query_conditions(user):
	"""Hide jobs belonging to apps that are disabled on this site."""
	methods = get_disabled_app_job_methods()
	if not methods:
		return None

	return frappe.qb.DocType("Scheduled Job Type").method.notin(methods)


def on_doctype_update():
	frappe.db.add_unique(
		"Scheduled Job Type", ["frequency", "cron_format", "method"], constraint_name="unique_scheduled_job"
	)
