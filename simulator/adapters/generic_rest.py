"""Generic HTTP decision adapter for the v1 contract.

Safety rules: validated URL (see security.outbound), no redirects, timeout,
response size cap, JSON depth cap, and no secret forwarding.
"""

import json
from typing import Any, Optional

import httpx

from adapters.base import AdapterError, DecisionAdapter
from config.settings import settings
from security.outbound import OutboundUrlError, validate_decision_url

_MAX_JSON_DEPTH = 10


def _json_depth(value: Any, depth: int = 0) -> int:
    if depth > _MAX_JSON_DEPTH:
        return depth
    if isinstance(value, dict):
        return max((_json_depth(item, depth + 1) for item in value.values()), default=depth)
    if isinstance(value, list):
        return max((_json_depth(item, depth + 1) for item in value), default=depth)
    return depth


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
        self._timeout = float(timeout if timeout is not None else settings.relay_timeout_seconds)
        self._max_bytes = int(
            max_response_bytes if max_response_bytes is not None else settings.relay_max_response_bytes
        )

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
            with httpx.Client(timeout=self._timeout, follow_redirects=False) as client:
                with client.stream("POST", self._url, json=snapshot) as response:
                    if response.status_code in {301, 302, 303, 307, 308}:
                        raise AdapterError("decision app redirects are not allowed")
                    if response.status_code >= 400:
                        raise AdapterError(f"decision app returned HTTP {response.status_code}")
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
        except httpx.HTTPError as error:
            raise AdapterError(f"decision app call failed: {error}") from error
        try:
            data = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, ValueError) as error:
            raise AdapterError("decision app response is not valid JSON") from error
        if not isinstance(data, dict):
            raise AdapterError("decision app response must be a JSON object")
        if _json_depth(data) > _MAX_JSON_DEPTH:
            raise AdapterError("decision app response JSON is nested too deeply")
        return data
