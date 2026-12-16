# Copyright (c) 2019, Frappe Technologies Pvt. Ltd. and contributors
# License: MIT. See LICENSE

import imaplib
import poplib
import socket
import ssl

from frappe import _
from frappe.utils import cint, cstr


def get_port(doc):
	if not doc.incoming_port:
		if doc.use_imap:
			doc.incoming_port = imaplib.IMAP4_SSL_PORT if doc.use_ssl else imaplib.IMAP4_PORT

		else:
			doc.incoming_port = poplib.POP3_SSL_PORT if doc.use_ssl else poplib.POP3_PORT

	return cint(doc.incoming_port)


TEMPORARY_ERRORS = ("[unavailable]", "[sys/temp]", "temporar", "tryagainlater")
LOGIN_ERRORS = (
	"[auth]",
	"authenticationfailed",
	"loginfailed",
	"invalidcredentials",
	"loginviayourwebbrowser",
)


def get_connection_error_message(error: Exception) -> str:
	"""Why an IMAP or POP3 login failed, in one sentence, followed by the error itself."""
	if isinstance(error, socket.gaierror):
		return _("The email server address could not be found.")
	if isinstance(error, TimeoutError):
		return _("The email server did not respond in time.")
	if isinstance(error, ConnectionRefusedError):
		return _("The email server refused the connection.")

	reply = get_server_reply(error)
	code = reply.lower().replace(" ", "")
	if isinstance(error, ssl.SSLError):
		reason = _("A secure connection to the email server could not be made.")
	elif any(t in code for t in TEMPORARY_ERRORS):
		reason = _("The email server is temporarily unavailable.")
	elif "loginviayourwebbrowser" in code:
		reason = _("The email server needs you to sign in through a web browser first.")
	elif is_login_error(error) or "authenticatefailed" in code:
		reason = _("The email server did not accept the login details.")
	else:
		reason = _("The email server returned an error.")
	return _("{0} Details: {1}").format(reason, reply)


def is_login_error(error: Exception) -> bool:
	"""Whether the server rejected the login, as opposed to being unreachable or temporarily down."""
	if isinstance(error, OSError):
		return False
	code = get_server_reply(error).lower().replace(" ", "")
	return not any(t in code for t in TEMPORARY_ERRORS) and any(t in code for t in LOGIN_ERRORS)


def get_server_reply(error: Exception) -> str:
	# poplib passes the server's reply as bytes
	return (
		error.args[0].decode("utf-8", "replace")
		if error.args and isinstance(error.args[0], bytes)
		else cstr(error)
	)
