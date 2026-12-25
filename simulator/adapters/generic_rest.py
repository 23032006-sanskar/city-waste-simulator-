"""Generic HTTP decision adapter for the v1 contract.

Safety rules: validated URL (see security.outbound), no redirects, timeout,
response size cap, JSON depth cap, peer address re-check, and no secret
forwarding. Error messages stay generic so internal network details do not
leak through API responses.
"""

import json
import math
from typing import Any, Optional

import httpx

from adapters.base import AdapterError, DecisionAdapter
from config.settings import settings
from security.outbound import OutboundUrlError, validate_decision_url, validate_peer_address

_MAX_JSON_DEPTH = 10


def _json_depth(value: Any, depth: int = 0) -> int:
    if depth > _MAX_JSON_DEPTH:
        return depth
    if isinstance(value, dict):
        return max((_json_depth(item, depth + 1) for item in value.values()), default=depth)
    if isinstance(value, list):
        return max((_json_depth(item, depth + 1) for item in value), default=depth)
    return depth


def _check_peer(response: httpx.Response, url: str, deployment_mode, allowed_hosts) -> None:
    """Check the connected peer address when the transport exposes it."""
    stream = response.extensions.get("network_stream")
    if stream is None:
        return
    peer = None
    try:
        getter = getattr(stream, "get_extra_info", None)
        if getter is not None:
            peer = getter("server_addr") or getter("peername")
    except Exception:
        peer = None
    if peer is None:
        return
    try:
        validate_peer_address(
            peer,
            url=url,
            deployment_mode=deployment_mode,
            allowed_hosts=allowed_hosts,
        )
    except OutboundUrlError as error:
        raise AdapterError(f"{error.code}: {error.message}") from error


class GenericRestAdapter(DecisionAdapter):
    name = "generic-rest"
    version = "1.0"

    def __init__(
        self,
        url: str,
        *,
        timeout: Optional[float] = None,
        max_response_bytes: Optional[int] = None,
        deployment_mode: Optional[str] = None,
        allowed_hosts=None,
    ) -> None:
        try:
            self._url = validate_decision_url(
                url,
                deployment_mode=deployment_mode,
                allowed_hosts=allowed_hosts,
            )
        except OutboundUrlError as error:
            raise AdapterError(f"{error.code}: {error.message}") from error
        self._deployment_mode = deployment_mode
        self._allowed_hosts = allowed_hosts
        raw_timeout = timeout if timeout is not None else settings.relay_timeout_seconds
        if isinstance(raw_timeout, bool):
            raise AdapterError("INVALID_TIMEOUT: relay timeout must be between 0 and 120 seconds.")
        try:
            timeout_value = float(raw_timeout)
        except (TypeError, ValueError, OverflowError) as error:
            raise AdapterError("INVALID_TIMEOUT: relay timeout must be between 0 and 120 seconds.") from error
        if not math.isfinite(timeout_value) or timeout_value <= 0 or timeout_value > 120:
            raise AdapterError("INVALID_TIMEOUT: relay timeout must be between 0 and 120 seconds.")
        self._timeout = timeout_value
        raw_limit = max_response_bytes if max_response_bytes is not None else settings.relay_max_response_bytes
        if isinstance(raw_limit, bool):
            raise AdapterError("INVALID_RESPONSE_LIMIT: response size cap must be between 1 and 50000000 bytes.")
        try:
            max_bytes = int(raw_limit)
        except (TypeError, ValueError, OverflowError) as error:
            raise AdapterError("INVALID_RESPONSE_LIMIT: response size cap must be between 1 and 50000000 bytes.") from error
        if max_bytes < 1 or max_bytes > 50_000_000:
            raise AdapterError("INVALID_RESPONSE_LIMIT: response size cap must be between 1 and 50000000 bytes.")
        self._max_bytes = max_bytes

    def decide(self, snapshot: dict[str, Any]) -> dict[str, Any]:
        # Re-check the URL and DNS before each call to catch DNS rebinding.
        try:
            validate_decision_url(
                self._url,
                deployment_mode=self._deployment_mode,
                allowed_hosts=self._allowed_hosts,
            )
        except OutboundUrlError as error:
            raise AdapterError(f"{error.code}: {error.message}") from error
        try:
            with httpx.Client(
                timeout=httpx.Timeout(self._timeout),
                follow_redirects=False,
                trust_env=False,
            ) as client:
                with client.stream("POST", self._url, json=snapshot) as response:
                    _check_peer(response, self._url, self._deployment_mode, self._allowed_hosts)
                    if 300 <= response.status_code < 400:
                        raise AdapterError("decision app redirects are not allowed")
                    if response.status_code >= 400:
                        raise AdapterError(f"decision app returned HTTP {response.status_code}")
                    content_type = response.headers.get("content-type", "").lower()
                    if content_type.startswith(("text/html", "image/", "audio/", "video/")):
                        raise AdapterError("decision app returned an unsupported content type")
                    chunks = []
                    total = 0
                    for chunk in response.iter_bytes():
                        total += len(chunk)
                        if total > self._max_bytes:
                            raise AdapterError("decision app response is larger than the size cap")
                        chunks.append(chunk)
                    body = b"".join(chunks)
        except AdapterError:
            raise
        except httpx.TimeoutException as error:
            raise AdapterError("decision app call failed: request timed out") from error
        except httpx.HTTPError as error:
            raise AdapterError("decision app call failed: connection error") from error
        try:
            data = json.loads(body.decode("utf-8"))
        except RecursionError as error:
            raise AdapterError("decision app response JSON is nested too deeply") from error
        except (UnicodeDecodeError, ValueError) as error:
            raise AdapterError("decision app response is not valid JSON") from error
        if not isinstance(data, dict):
            raise AdapterError("decision app response must be a JSON object")
        if _json_depth(data) > _MAX_JSON_DEPTH:
            raise AdapterError("decision app response JSON is nested too deeply")
        return data
