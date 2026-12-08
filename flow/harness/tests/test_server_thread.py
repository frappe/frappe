"""The flow server on a thread of a host process, as Frappe's single process runner serves it."""

import json

import httpx
import pytest

from flow_harness.cli.daemon import bind_unix
from flow_harness.config import UDS_URL
from flow_harness.server.host import ServerThread, build_multi_tenant


def _tenants(tmp_path) -> str:
	site = tmp_path / "sites" / "site1.localhost"
	site.mkdir(parents=True)
	(site / "site_config.json").write_text(json.dumps({"flow_server_secret": "token-one"}))
	return json.dumps(
		{
			"token_file": str(tmp_path / "sites" / "{site}" / "site_config.json"),
			"token_key": "flow_server_secret",
			"allowed_roots": [str(tmp_path / "sites" / "{site}")],
			"data_dir": str(tmp_path / "sites" / "{site}" / "private" / "flow"),
		}
	)


def test_a_thread_serves_the_sites_and_stops_on_request(tmp_path):
	app, store = build_multi_tenant(str(tmp_path / "data"), _tenants(tmp_path))
	socket_path = str(tmp_path / "flow.sock")
	server = ServerThread(app, store, bind_unix(socket_path), shutdown_seconds=5)
	server.start()
	try:
		with httpx.Client(base_url=UDS_URL, transport=httpx.HTTPTransport(uds=socket_path)) as http:
			assert http.get("/healthz").json() == {"ok": True}
			assert http.get("/sessions", headers={"X-Flow-Site": "site1.localhost"}).status_code == 401
			response = http.get(
				"/sessions",
				headers={"Authorization": "Bearer token-one", "X-Flow-Site": "site1.localhost"},
			)
			assert response.status_code == 200
		assert not server.is_busy
	finally:
		server.stop()
		server.wait(10)
	assert not server.thread.is_alive()
	assert server.sock.fileno() == -1


def test_the_embedded_server_refuses_a_bad_tenants_template(tmp_path):
	with pytest.raises(ValueError, match="cannot load the tenants"):
		build_multi_tenant(str(tmp_path), json.dumps({"token_file": "relative"}))
