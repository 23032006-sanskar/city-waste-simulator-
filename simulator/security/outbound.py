"""Outbound decision URL validation for the v1 auto relay (SSRF hardening)."""

import ipaddress
import socket
from typing import Iterable, Optional

from config.settings import settings

_BLOCKED_NETWORKS = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
    ipaddress.ip_network("ff00::/8"),
    ipaddress.ip_network("100.64.0.0/10"),  # carrier-grade NAT
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("198.18.0.0/15"),
)


class OutboundUrlError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _resolve(host: str, port: int) -> list:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise OutboundUrlError("DNS_RESOLUTION_FAILED", f"Cannot resolve host {host}: {error}") from error
    addresses = []
    for info in infos:
        address = info[4][0]
        try:
            addresses.append(ipaddress.ip_address(address.split("%")[0]))
        except ValueError:
            continue
    if not addresses:
        raise OutboundUrlError("DNS_RESOLUTION_FAILED", f"Host {host} has no usable address.")
    return addresses


def _check_address(address, mode: str, host_allowlisted: bool) -> None:
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_link_local:
        raise OutboundUrlError(
            "METADATA_ADDRESS_BLOCKED",
            "Link-local and cloud metadata addresses are always blocked.",
        )
    if any(address in network for network in _BLOCKED_NETWORKS):
        if not host_allowlisted:
            raise OutboundUrlError("ADDRESS_NOT_ALLOWED", f"Address {address} is reserved.")
    if address.is_loopback:
        if mode != "local" and not host_allowlisted:
            raise OutboundUrlError(
                "LOOPBACK_BLOCKED",
                "Loopback addresses are allowed only in local developer mode or when allowlisted.",
            )
        return
    if address.is_private and not host_allowlisted:
        raise OutboundUrlError(
            "PRIVATE_ADDRESS_BLOCKED",
            "Private network addresses need an explicit host allowlist entry.",
        )
    if (address.is_reserved or address.is_multicast or address.is_unspecified) and not host_allowlisted:
        raise OutboundUrlError("ADDRESS_NOT_ALLOWED", f"Address {address} is not allowed.")


def validate_decision_url(
    url: str,
    *,
    deployment_mode: Optional[str] = None,
    allowed_hosts: Optional[Iterable[str]] = None,
    resolve_dns: bool = True,
) -> str:
    """Validate a decision-app URL. Raises OutboundUrlError with a reason code."""
    if not isinstance(url, str) or not url.strip():
        raise OutboundUrlError("INVALID_URL", "decision_url is required.")
    mode = (deployment_mode or settings.deployment_mode or "local").strip().lower()
    if mode not in {"local", "shared"}:
        mode = "shared"
    allowlist = {
        host.strip().lower()
        for host in (
            allowed_hosts if allowed_hosts is not None else settings.allowed_decision_hosts
        )
        if host and host.strip()
    }
    from urllib.parse import urlsplit

    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    if scheme not in {"http", "https"}:
        raise OutboundUrlError("UNSUPPORTED_SCHEME", "decision_url must use http or https.")
    if parts.username or parts.password:
        raise OutboundUrlError("CREDENTIALS_NOT_ALLOWED", "decision_url must not contain credentials.")
    host = (parts.hostname or "").lower()
    if not host:
        raise OutboundUrlError("INVALID_URL", "decision_url must contain a host.")
    try:
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as error:
        raise OutboundUrlError("INVALID_URL", "decision_url has an invalid port.") from error
    host_allowlisted = host in allowlist
    try:
        literal = ipaddress.ip_address(host)
    except ValueError:
        literal = None
    if literal is not None:
        addresses = [literal]
    elif resolve_dns:
        try:
            addresses = _resolve(host, port)
        except OutboundUrlError:
            raise
        except OSError as error:
            raise OutboundUrlError("DNS_RESOLUTION_FAILED", f"Cannot resolve host {host}: {error}") from error
    else:
        addresses = []
    for address in addresses:
        _check_address(address, mode, host_allowlisted)
    if scheme == "http":
        loopback_ok = bool(addresses) and all(
            getattr(address, "is_loopback", False) for address in addresses
        )
        if not loopback_ok or (mode != "local" and not host_allowlisted):
            raise OutboundUrlError(
                "HTTPS_REQUIRED",
                "Remote decision URLs must use https. http is allowed only for loopback in local mode or allowlisted loopback hosts.",
            )
    return url.strip()
