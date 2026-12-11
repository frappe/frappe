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


def get_connection_error_message(error: Exception) -> str:
	"""Why an IMAP or POP3 login failed, in one sentence."""
	if isinstance(error, socket.gaierror):
		return _("The email server address could not be found.")
	if isinstance(error, TimeoutError):
		return _("The email server did not respond in time.")
	if isinstance(error, ConnectionRefusedError):
		return _("The email server refused the connection.")
	if isinstance(error, ssl.SSLError):
		return _("A secure connection to the email server could not be made.")

	# poplib passes the server's reply as bytes
	reply = cstr(error.args[0]) if error.args and isinstance(error.args[0], bytes) else cstr(error)
	code = reply.lower().replace(" ", "")
	if any(t in code for t in ("[unavailable]", "[sys/temp]", "temporar", "tryagainlater")):
		return _("The email server is temporarily unavailable.")
	if "loginviayourwebbrowser" in code:
		return _("The email server needs you to sign in through a web browser first.")
	if any(
		t in code
		for t in ("[auth]", "authenticationfailed", "authenticatefailed", "loginfailed", "invalidcredentials")
	):
		return _("The email server did not accept the login details.")
	return _("The email server returned an error: {0}").format(reply)
