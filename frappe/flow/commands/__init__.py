# Copyright (c) 2026, Frappe Technologies and contributors
# License: MIT. See LICENSE

from collections.abc import Callable

import click

import frappe


@click.group("flow-server")
def flow_server():
	"""Manage the bench-local Flow server daemon."""


@flow_server.command("setup")
def setup():
	"""Provision every site that has Flow and start the daemon."""
	from frappe.flow.daemon import lifecycle

	_run_on_every_flow_site(_provision)
	if lifecycle.supervised():
		lifecycle.ensure_running()
	else:
		lifecycle.restart()
	_run_on_every_flow_site(_sync_tools)
	click.secho(lifecycle.status(), fg="green")


@flow_server.command("start")
def start():
	"""Start the daemon unless it already answers."""
	from frappe.flow.daemon import lifecycle

	if lifecycle.ensure_running():
		_run_on_every_flow_site(_sync_tools)
	else:
		click.echo("already running; `bench flow-server restart` loads new extensions")
	click.secho(lifecycle.status(), fg="green")


@flow_server.command("serve")
def serve():
	"""Run the daemon in the foreground, for supervisor."""
	from frappe.flow.daemon import lifecycle

	lifecycle.serve()


@flow_server.command("stop")
def stop():
	"""Stop the daemon."""
	from frappe.flow.daemon import lifecycle

	if lifecycle.supervised():
		raise click.ClickException(_owner())
	lifecycle.stop()
	click.echo(lifecycle.status())


@flow_server.command("restart")
def restart():
	"""Restart the daemon."""
	from frappe.flow.daemon import lifecycle

	if lifecycle.supervised():
		raise click.ClickException(_owner())
	lifecycle.restart()
	_run_on_every_flow_site(_sync_tools)
	click.secho(lifecycle.status(), fg="green")


@flow_server.command("status")
def status():
	"""Show whether the daemon answers and which sites it serves."""
	from frappe.flow.daemon import lifecycle

	click.echo(lifecycle.status())


def _owner() -> str:
	from frappe.flow.daemon import lifecycle

	if lifecycle.manager() == "runner":
		return "frappe.runner serves the flow server; restart the runner, for example with `pilot restart`"
	return "supervisor runs the flow server; use supervisorctl or `pilot processes restart frappe`"


def _run_on_every_flow_site(step: Callable[[str], None]) -> None:
	"""Run `step` connected to every site on the bench."""
	from frappe.utils import get_sites

	for site in get_sites():
		frappe.init(site)
		try:
			frappe.connect()
			step(site)
		finally:
			frappe.destroy()


def _provision(site: str) -> None:
	from frappe.flow.daemon import lifecycle

	lifecycle.provision_site()
	click.echo(f"provisioned {site}")


def _sync_tools(_site: str) -> None:
	"""Mirror the daemon's extension tools as Flow Tool rows on this site."""
	from frappe.flow.doctype.flow_tool.flow_tool import sync_server_tools

	sync_server_tools()
	frappe.db.commit()  # a bench command has no request to commit its writes; nosemgrep: frappe-manual-commit


commands = [flow_server]
