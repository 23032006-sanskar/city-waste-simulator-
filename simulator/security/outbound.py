"""Outbound decision URL validation and peer checks (SSRF hardening)."""

import ipaddress
import socket
from typing import Iterable, Optional
from urllib.parse import urlsplit

from config.settings import settings

_BLOCKED_NETWORKS = (
    ipaddress.ip_network("0.0.0.0/8"),
    ipaddress.ip_network("224.0.0.0/4"),
    ipaddress.ip_network("240.0.0.0/4"),
    ipaddress.ip_network("192.0.2.0/24"),
    ipaddress.ip_network("198.51.100.0/24"),
    ipaddress.ip_network("203.0.113.0/24"),
    ipaddress.ip_network("ff00::/8"),
    ipaddress.ip_network("100.64.0.0/10"),  # carrier-grade NAT
    ipaddress.ip_network("192.0.0.0/24"),
    ipaddress.ip_network("198.18.0.0/15"),
    ipaddress.ip_network("fc00::/7"),  # unique local IPv6
    ipaddress.ip_network("2001:db8::/32"),  # documentation prefix
    ipaddress.ip_network("64:ff9b::/96"),  # NAT64 prefix
)


class OutboundUrlError(ValueError):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


def _mode(deployment_mode: Optional[str]) -> str:
    mode = (deployment_mode or settings.deployment_mode or "local").strip().lower()
    return mode if mode in {"local", "shared"} else "shared"


def _normalise_host(host: str) -> str:
    return (host or "").strip().lower().rstrip(".")


def _allowlist(allowed_hosts: Optional[Iterable[str]]) -> set[str]:
    values = allowed_hosts if allowed_hosts is not None else settings.allowed_decision_hosts
    return {_normalise_host(host) for host in values if host and host.strip()}


def _resolve(host: str, port: int) -> list:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as error:
        raise OutboundUrlError("DNS_RESOLUTION_FAILED", "Decision host could not be resolved.") from error
    addresses = []
    for info in infos:
        address = info[4][0]
        try:
            parsed = ipaddress.ip_address(address.split("%")[0])
        except ValueError:
            continue
        if parsed not in addresses:
            addresses.append(parsed)
    if not addresses:
        raise OutboundUrlError("DNS_RESOLUTION_FAILED", "Decision host has no usable address.")
    return addresses


def check_address(address, mode: str, host_allowlisted: bool) -> None:
    """Validate one resolved or connected IP address against outbound rules."""
    if isinstance(address, str):
        try:
            address = ipaddress.ip_address(address.split("%")[0])
        except ValueError as error:
            raise OutboundUrlError("ADDRESS_NOT_ALLOWED", "Peer address is not a valid IP address.") from error
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    if address.is_link_local:
        raise OutboundUrlError(
            "METADATA_ADDRESS_BLOCKED",
            "Link-local and cloud metadata addresses are always blocked.",
        )
    if any(address in network for network in _BLOCKED_NETWORKS):
        if not host_allowlisted:
            raise OutboundUrlError("ADDRESS_NOT_ALLOWED", "Reserved network addresses are not allowed.")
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
        raise OutboundUrlError("ADDRESS_NOT_ALLOWED", "Address is not allowed.")


def validate_peer_address(
    peer: str | tuple | None,
    *,
    url: str,
    deployment_mode: Optional[str] = None,
    allowed_hosts: Optional[Iterable[str]] = None,
) -> None:
    """Re-check the connected peer IP to reduce DNS-rebinding/TOCTOU risk."""
    if peer is None:
        return
    if isinstance(peer, (tuple, list)) and peer:
        peer = peer[0]
    try:
        host = _normalise_host(urlsplit(url).hostname or "")
    except ValueError:
        host = ""
    check_address(peer, _mode(deployment_mode), host in _allowlist(allowed_hosts))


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
    cleaned = url.strip()
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
        raise OutboundUrlError("INVALID_URL", "decision_url contains whitespace or control characters.")
    if len(cleaned) > 2048:
        raise OutboundUrlError("INVALID_URL", "decision_url is too long.")
    mode = _mode(deployment_mode)
    allowlist = _allowlist(allowed_hosts)

    try:
        parts = urlsplit(cleaned)
        scheme = parts.scheme.lower()
        username, password = parts.username, parts.password
        host = _normalise_host(parts.hostname or "")
        port = parts.port or (443 if scheme == "https" else 80)
    except ValueError as error:
        raise OutboundUrlError("INVALID_URL", "decision_url is not a valid URL.") from error
    if scheme not in {"http", "https"}:
        raise OutboundUrlError("UNSUPPORTED_SCHEME", "decision_url must use http or https.")
    if username or password:
        raise OutboundUrlError("CREDENTIALS_NOT_ALLOWED", "decision_url must not contain credentials.")
    if not host:
        raise OutboundUrlError("INVALID_URL", "decision_url must contain a host.")
    if port < 1 or port > 65535:
        raise OutboundUrlError("INVALID_URL", "decision_url has an invalid port.")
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
            raise OutboundUrlError("DNS_RESOLUTION_FAILED", "Decision host could not be resolved.") from error
    elif host_allowlisted:
        addresses = []
    else:
        raise OutboundUrlError(
            "DNS_RESOLUTION_FAILED",
            "DNS resolution is required for hosts that are not allowlisted.",
        )
    for address in addresses:
        check_address(address, mode, host_allowlisted)
    if scheme == "http":
        loopback_ok = bool(addresses) and all(
            getattr(address, "is_loopback", False) for address in addresses
        )
        if not loopback_ok or (mode != "local" and not host_allowlisted):
            raise OutboundUrlError(
                "HTTPS_REQUIRED",
                "Remote decision URLs must use https. http is allowed only for loopback in local mode or allowlisted loopback hosts.",
            )
    return cleaned
