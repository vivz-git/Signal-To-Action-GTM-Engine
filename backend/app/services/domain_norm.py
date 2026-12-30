"""Company domain normalization and validation utilities."""

from __future__ import annotations

import ipaddress
import re
from urllib.parse import SplitResult, urlsplit

_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_TLD_RE = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")


class DomainValidationError(ValueError):
    """Raised when a company domain or URL cannot be normalized to a valid domain."""


def validate_url_port(parsed: SplitResult, raw_value: str) -> int | None:
    """Validate optional URL port syntax and range (1..65535)."""
    host_port = parsed.netloc.rsplit("@", 1)[-1]
    if not host_port.startswith("[") and ":" in host_port:
        _, port_str = host_port.split(":", 1)
        if not port_str or not port_str.isdigit():
            raise DomainValidationError(f"Malformed URL port in {raw_value!r}")

    try:
        port = parsed.port
    except ValueError as exc:
        raise DomainValidationError(f"Invalid URL port in {raw_value!r}") from exc

    if port is not None and not (1 <= port <= 65535):
        raise DomainValidationError(f"URL port {port} out of valid range (1-65535) in {raw_value!r}")
    return port


def normalize_domain(raw_value: str) -> str:
    """Normalize a raw domain or URL into a canonical lowercase domain name.

    Handles URL schemes, userinfo, ports, paths, query strings, fragments,
    trailing dots, IDNA unicode hostnames, and leading ``www.`` prefixes.
    """
    if raw_value is None:
        raise DomainValidationError("Domain is required")

    candidate = raw_value.strip()
    if not candidate:
        raise DomainValidationError("Domain cannot be empty")

    if any(ch.isspace() for ch in candidate):
        raise DomainValidationError(f"Domain contains whitespace: {raw_value!r}")

    # Reject non-HTTP(S) schemes such as mailto:, ftp:, javascript:, etc.
    if _SCHEME_RE.match(candidate):
        scheme = candidate.split("://", 1)[0].lower()
        if scheme not in {"http", "https"}:
            raise DomainValidationError(f"Unsupported URL scheme {scheme!r} in {raw_value!r}")
        parsed = urlsplit(candidate)
    elif candidate.startswith("//"):
        parsed = urlsplit(f"https:{candidate}")
    else:
        if "@" in candidate.split("/", 1)[0]:
            raise DomainValidationError(f"Unexpected email or userinfo in domain: {raw_value!r}")
        parsed = urlsplit(f"https://{candidate}")

    validate_url_port(parsed, raw_value)

    hostname = parsed.hostname
    if not hostname:
        raise DomainValidationError(f"Could not extract hostname from {raw_value!r}")

    hostname = hostname.rstrip(".").lower()
    if not hostname:
        raise DomainValidationError(f"Empty hostname in {raw_value!r}")

    # Reject IP literals (IPv4 or IPv6) as company domains.
    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        raise DomainValidationError(f"IP addresses are not valid company domains: {raw_value!r}")

    try:
        ascii_host = hostname.encode("idna").decode("ascii").lower()
    except UnicodeError as exc:
        raise DomainValidationError(f"Invalid internationalized domain {raw_value!r}") from exc

    if len(ascii_host) > 253 or ".." in ascii_host:
        raise DomainValidationError(f"Invalid domain structure: {raw_value!r}")

    labels = ascii_host.split(".")
    if len(labels) >= 3 and labels[0] == "www":
        labels = labels[1:]
        ascii_host = ".".join(labels)

    if len(labels) < 2:
        raise DomainValidationError(f"Domain must include a top-level domain: {raw_value!r}")

    for label in labels:
        if not _LABEL_RE.match(label):
            raise DomainValidationError(f"Invalid domain label {label!r} in {raw_value!r}")

    if not _TLD_RE.match(labels[-1]):
        raise DomainValidationError(f"Invalid top-level domain {labels[-1]!r} in {raw_value!r}")

    return ascii_host


def normalize_http_url(raw_url: str | None) -> str | None:
    """Validate and normalize an optional HTTP/HTTPS URL."""
    if raw_url is None:
        return None
    candidate = raw_url.strip()
    if not candidate:
        return None
    if not _SCHEME_RE.match(candidate):
        candidate = f"https://{candidate}"
    parsed = urlsplit(candidate)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValueError(f"Invalid HTTP/HTTPS URL: {raw_url!r}")
    # Ensure hostname itself is a valid domain.
    normalize_domain(candidate)
    return parsed.geturl()
