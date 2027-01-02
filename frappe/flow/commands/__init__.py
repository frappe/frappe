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
	click.secho(lifecycle.status(), fg="green")


@flow_server.command("start")
def start():
	"""Start the daemon unless it already answers."""
	from frappe.flow.daemon import lifecycle

	if not lifecycle.ensure_running():
		click.echo("already running")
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
		raise click.ClickException("supervisor runs the flow server; stop it with supervisorctl")
	lifecycle.stop()
	click.echo(lifecycle.status())


@flow_server.command("restart")
def restart():
	"""Restart the daemon."""
	from frappe.flow.daemon import lifecycle

	if lifecycle.supervised():
		raise click.ClickException(
			"supervisor runs the flow server; restart it with supervisorctl or `pilot processes restart frappe`"
		)
	lifecycle.restart()
	click.secho(lifecycle.status(), fg="green")


@flow_server.command("status")
def status():
	"""Show whether the daemon answers and which sites it serves."""
	from frappe.flow.daemon import lifecycle

	click.echo(lifecycle.status())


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


commands = [flow_server]
