"""Unit tests for company domain normalization and validation."""

from __future__ import annotations

import pytest

from app.schemas.signals import validate_http_source_url
from app.services.domain_norm import DomainValidationError, normalize_domain, normalize_http_url


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("acme-cloud.example", "acme-cloud.example"),
        ("https://www.Acme-Cloud.example:8443/pricing?ref=1#hero", "acme-cloud.example"),
        ("https://acme-cloud.example:1/ok", "acme-cloud.example"),
        ("https://acme-cloud.example:65535/ok", "acme-cloud.example"),
        ("HTTP://WWW.NORTHSTAR-OPS.EXAMPLE/about/", "northstar-ops.example"),
        ("//www.beacon-ledger.example/careers", "beacon-ledger.example"),
        ("sub.domain.example.", "sub.domain.example"),
        ("www.sub.domain.example", "sub.domain.example"),
        ("  cobalt-security.example  ", "cobalt-security.example"),
    ],
)
def test_normalize_domain_valid_inputs(raw: str, expected: str) -> None:
    assert normalize_domain(raw) == expected


@pytest.mark.parametrize(
    "raw",
    [
        "",
        "   ",
        "localhost",
        "notadomain",
        "https://192.168.1.10/login",
        "http://[::1]:8000",
        "ftp://files.acme.example",
        "mailto:ops@acme.example",
        "ops@acme.example",
        "acme..example",
        "bad domain.example",
        "-leading-hyphen.example",
        "https://acme.123",
        "https://acme-cloud.example:0/path",
        "https://acme-cloud.example:65536/path",
        "https://acme-cloud.example:99999/path",
        "https://acme-cloud.example:abc/path",
        "https://acme-cloud.example:/path",
        "https://acme-cloud.example:80:90/path",
        "acme-cloud.example:-1",
    ],
)
def test_normalize_domain_rejects_invalid_inputs(raw: str) -> None:
    with pytest.raises(DomainValidationError):
        normalize_domain(raw)


def test_normalize_http_url_and_source_url_ports() -> None:
    assert normalize_http_url(None) is None
    assert normalize_http_url("  ") is None
    assert normalize_http_url("acme-cloud.example/news") == "https://acme-cloud.example/news"
    assert (
        normalize_http_url("https://acme-cloud.example:8443/api")
        == "https://acme-cloud.example:8443/api"
    )
    assert (
        validate_http_source_url("https://acme-cloud.example:8443/careers")
        == "https://acme-cloud.example:8443/careers"
    )

    for bad_url in (
        "ftp://acme-cloud.example",
        "https://acme-cloud.example:0/news",
        "https://acme-cloud.example:65536/news",
        "https://acme-cloud.example:abc/news",
        "https://acme-cloud.example:/news",
        "https://acme-cloud.example:80:90/news",
    ):
        with pytest.raises(ValueError):
            normalize_http_url(bad_url)
        with pytest.raises(ValueError):
            validate_http_source_url(bad_url)
