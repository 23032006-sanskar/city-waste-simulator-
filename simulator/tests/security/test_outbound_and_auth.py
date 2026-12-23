"""Outbound decision URL safety, response caps, API token and rate limits."""

import pytest
from fastapi.testclient import TestClient

import security.outbound as outbound
from adapters.base import AdapterError
from adapters.generic_rest import GenericRestAdapter
from benchmark import run_store
from config.settings import settings
from main import create_app
from security.ratelimit import RateLimiter
from tests.v1_helpers import DecisionServer, make_app_client, snapshot


def _fake_resolve(addresses):
    def _resolve(host, port):
        return addresses
    return _resolve


PUBLIC = outbound.ipaddress.ip_address("93.184.216.34")
PRIVATE = outbound.ipaddress.ip_address("10.0.0.5")
METADATA = outbound.ipaddress.ip_address("169.254.169.254")


def test_https_public_url_is_allowed(monkeypatch):
    monkeypatch.setattr(outbound, "_resolve", _fake_resolve([PUBLIC]))
    assert outbound.validate_decision_url("https://decider.example.com/decide") == "https://decider.example.com/decide"


def test_remote_http_is_rejected_and_local_loopback_is_allowed(monkeypatch):
    monkeypatch.setattr(outbound, "_resolve", _fake_resolve([PUBLIC]))
    with pytest.raises(outbound.OutboundUrlError) as error:
        outbound.validate_decision_url("http://decider.example.com/decide")
    assert error.value.code == "HTTPS_REQUIRED"
    assert outbound.validate_decision_url("http://127.0.0.1:9000/decide", resolve_dns=False)
    with pytest.raises(outbound.OutboundUrlError) as loopback:
        outbound.validate_decision_url("http://127.0.0.1:9000/decide", deployment_mode="shared", resolve_dns=False)
    assert loopback.value.code == "LOOPBACK_BLOCKED"


def test_private_and_metadata_addresses_are_blocked(monkeypatch):
    monkeypatch.setattr(outbound, "_resolve", _fake_resolve([PRIVATE]))
    with pytest.raises(outbound.OutboundUrlError) as private:
        outbound.validate_decision_url("https://decider.example.com/decide")
    assert private.value.code == "PRIVATE_ADDRESS_BLOCKED"

    # An allowlisted private host is allowed for explicit test networks.
    assert outbound.validate_decision_url(
        "https://decider.example.com/decide", allowed_hosts=["decider.example.com"]
    )
    # Metadata addresses are never allowed, even when the host is allowlisted.
    monkeypatch.setattr(outbound, "_resolve", _fake_resolve([METADATA]))
    with pytest.raises(outbound.OutboundUrlError) as meta_error:
        outbound.validate_decision_url(
            "https://metadata.example.com/decide", allowed_hosts=["metadata.example.com"]
        )
    assert meta_error.value.code == "METADATA_ADDRESS_BLOCKED"


def test_mixed_dns_answer_with_private_address_is_rejected(monkeypatch):
    monkeypatch.setattr(outbound, "_resolve", _fake_resolve([PUBLIC, PRIVATE]))
    with pytest.raises(outbound.OutboundUrlError) as error:
        outbound.validate_decision_url("https://rebind.example.com/decide")
    assert error.value.code == "PRIVATE_ADDRESS_BLOCKED"


def test_bad_schemes_credentials_and_dns_failure(monkeypatch):
    with pytest.raises(outbound.OutboundUrlError) as scheme:
        outbound.validate_decision_url("ftp://127.0.0.1/decide", resolve_dns=False)
    assert scheme.value.code == "UNSUPPORTED_SCHEME"
    with pytest.raises(outbound.OutboundUrlError) as creds:
        outbound.validate_decision_url("https://user:pw@example.com/decide", resolve_dns=False)
    assert creds.value.code == "CREDENTIALS_NOT_ALLOWED"
    assert outbound.validate_decision_url(
        "https://example.com/decide", allowed_hosts=["example.com"], resolve_dns=False
    )
    monkeypatch.setattr(outbound, "_resolve", lambda host, port: (_ for _ in ()).throw(OSError("no dns")))
    with pytest.raises(outbound.OutboundUrlError) as dns:
        outbound.validate_decision_url("https://missing.example.com/decide")
    assert dns.value.code == "DNS_RESOLUTION_FAILED"


def test_adapter_rejects_bad_url_scheme():
    with pytest.raises(AdapterError):
        GenericRestAdapter("ftp://example.com/decide")


def test_adapter_enforces_response_size_cap_redirect_and_json():
    big = DecisionServer(lambda payload: {"padding": "x" * 5000})
    try:
        adapter = GenericRestAdapter(big.url, max_response_bytes=200)
        with pytest.raises(AdapterError, match="size cap"):
            adapter.decide({"tick": 0})
    finally:
        big.close()

    class RedirectHandler(DecisionServer):
        pass

    import http.server

    class RedirectHandler(http.server.BaseHTTPRequestHandler):
        def do_POST(self):
            self.send_response(302)
            self.send_header("Location", "http://127.0.0.1:1/other")
            self.end_headers()

        def log_message(self, *args):
            pass

    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), RedirectHandler)
    import threading

    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        adapter = GenericRestAdapter(f"http://127.0.0.1:{server.server_address[1]}/decide")
        with pytest.raises(AdapterError, match="redirects"):
            adapter.decide({"tick": 0})
    finally:
        server.shutdown()
        server.server_close()

    invalid = DecisionServer(lambda payload: None, raw_body=b"not json")
    try:
        adapter = GenericRestAdapter(invalid.url)
        with pytest.raises(AdapterError, match="not valid JSON"):
            adapter.decide({"tick": 0})
    finally:
        invalid.close()


def test_api_token_protects_writes_but_not_reads(tmp_path, monkeypatch):
    monkeypatch.setattr(run_store, "RUNS_FILE", tmp_path / "runs.json")
    monkeypatch.setattr(settings, "api_token", "s3cret-token")
    app = create_app()
    client = TestClient(app)
    assert client.get("/api/v1/world/snapshot").status_code == 200
    assert client.get("/api/v1/health").status_code == 200
    no_token = client.post("/api/v1/runs", json={"system_name": "No token"})
    assert no_token.status_code == 401
    wrong = client.post(
        "/api/v1/runs", json={"system_name": "Wrong"}, headers={"Authorization": "Bearer wrong"}
    )
    assert wrong.status_code == 401
    tick_without = client.post("/api/v1/simulation/tick")
    assert tick_without.status_code == 401
    ok = client.post(
        "/api/v1/runs", json={"system_name": "With token"},
        headers={"Authorization": "Bearer s3cret-token"},
    )
    assert ok.status_code == 200
    tick_ok = client.post("/api/v1/simulation/tick", headers={"Authorization": "Bearer s3cret-token"})
    assert tick_ok.status_code == 200


def test_rate_limiter_unit_and_run_limit(tmp_path, monkeypatch):
    now = {"value": 100.0}
    limiter = RateLimiter(2, window_seconds=60.0, clock=lambda: now["value"])
    assert limiter.allow() and limiter.allow()
    assert not limiter.allow()
    now["value"] += 61.0
    assert limiter.allow()

    app, client = make_app_client(tmp_path, monkeypatch)
    app.state.run_limiter = RateLimiter(1, window_seconds=60.0)
    first = client.post("/api/v1/runs", json={"system_name": "First"})
    assert first.status_code == 200
    run_id = first.json()["run_id"]
    assert client.post(f"/api/v1/runs/{run_id}/finish").status_code == 200
    second = client.post("/api/v1/runs", json={"system_name": "Second"})
    assert second.status_code == 429
    assert "Retry-After" in second.headers


def test_meta_reports_auth_and_deployment_mode(tmp_path, monkeypatch):
    _app, client = make_app_client(tmp_path, monkeypatch)
    meta = client.get("/api/v1/meta").json()
    assert meta["contract_version"] == "1.0"
    assert meta["auth_required"] is False
    assert meta["deployment_mode"] in {"local", "shared"}


def test_allowlisted_remote_http_is_still_rejected(monkeypatch):
    monkeypatch.setattr(outbound, "_resolve", _fake_resolve([PUBLIC]))
    with pytest.raises(outbound.OutboundUrlError) as error:
        outbound.validate_decision_url(
            "http://decider.example.com/decide", allowed_hosts=["decider.example.com"]
        )
    assert error.value.code == "HTTPS_REQUIRED"
    assert outbound.validate_decision_url(
        "http://127.0.0.1:9000/decide", allowed_hosts=["127.0.0.1"], deployment_mode="shared"
    )


def test_adapter_revalidates_url_before_each_call(monkeypatch):
    server = DecisionServer(lambda payload: {"commands": [], "done": True})
    loopback = outbound.ipaddress.ip_address("127.0.0.1")
    monkeypatch.setattr(outbound, "_resolve", _fake_resolve([loopback]))
    try:
        adapter = GenericRestAdapter(server.url.replace("127.0.0.1", "localhost"))
        monkeypatch.setattr(outbound, "_resolve", _fake_resolve([PRIVATE]))
        with pytest.raises(AdapterError, match="PRIVATE_ADDRESS_BLOCKED"):
            adapter.decide({"tick": 0})
        assert server.state["calls"] == 0
    finally:
        server.close()
