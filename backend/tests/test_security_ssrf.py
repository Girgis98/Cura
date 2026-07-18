from __future__ import annotations

import pytest
from app.security.ssrf import (
    EndpointPolicy,
    EndpointValidationError,
    ResponseSizeLimitExceeded,
    validate_custom_headers,
    validate_endpoint_url,
    validate_redirect_target,
    validate_response_content_length,
)


def _public_resolver(host: str, port: int) -> tuple[str, ...]:
    assert port == 443
    return ("93.184.216.34",)


def test_https_endpoint_requires_safe_resolution_and_canonicalizes_url() -> None:
    endpoint = validate_endpoint_url("https://API.Example.com/v1", resolver=_public_resolver)

    assert endpoint.url == "https://api.example.com/v1"
    assert endpoint.host == "api.example.com"
    assert endpoint.port == 443


@pytest.mark.parametrize(
    "url",
    (
        "http://api.example.com",
        "ftp://api.example.com",
        "https://user:password@api.example.com",
        "https://api.example.com?api_key=private",
        "https://api.example.com#fragment",
        "https://api.example.com:8443",
    ),
)
def test_unsafe_endpoint_shapes_are_rejected(url: str) -> None:
    with pytest.raises(EndpointValidationError):
        validate_endpoint_url(url, resolver=_public_resolver)


@pytest.mark.parametrize("address", ("127.0.0.1", "10.0.0.8", "169.254.169.254", "fd00:ec2::254"))
def test_private_and_metadata_addresses_are_rejected(address: str) -> None:
    with pytest.raises(EndpointValidationError):
        validate_endpoint_url("https://provider.example", resolver=lambda _host, _port: (address,))


def test_explicit_internal_http_service_can_use_a_private_container_address() -> None:
    policy = EndpointPolicy(
        allowed_http_hosts=frozenset({"ollama"}),
        allowed_http_ports=frozenset({11434}),
    )

    endpoint = validate_endpoint_url(
        "http://ollama:11434",
        policy=policy,
        resolver=lambda _host, _port: ("172.18.0.8",),
    )

    assert endpoint.url == "http://ollama:11434/"


def test_direct_private_ip_stays_blocked_even_if_misconfigured_as_http_host() -> None:
    policy = EndpointPolicy(
        allowed_http_hosts=frozenset({"127.0.0.1"}),
        allowed_http_ports=frozenset({80}),
    )

    with pytest.raises(EndpointValidationError):
        validate_endpoint_url("http://127.0.0.1", policy=policy)


def test_redirects_are_fully_revalidated_and_cross_host_is_denied_by_default() -> None:
    source = validate_endpoint_url("https://provider.example/v1", resolver=_public_resolver)

    same_host = validate_redirect_target(source, "/v2", resolver=_public_resolver)
    assert same_host.url == "https://provider.example/v2"

    with pytest.raises(EndpointValidationError):
        validate_redirect_target(
            source,
            "https://other.example/v2",
            resolver=lambda _host, _port: ("93.184.216.34",),
        )

    redirected = validate_redirect_target(
        source,
        "https://other.example/v2",
        policy=EndpointPolicy(allow_cross_host_redirects=True),
        resolver=lambda _host, _port: ("93.184.216.34",),
    )
    assert redirected.host == "other.example"


def test_custom_headers_and_response_size_have_explicit_limits() -> None:
    assert validate_custom_headers({"X-Title": "Cura", "Accept": "application/json"}) == {
        "x-title": "Cura",
        "accept": "application/json",
    }

    with pytest.raises(EndpointValidationError):
        validate_custom_headers({"Authorization": "secret"})
    with pytest.raises(EndpointValidationError):
        validate_custom_headers({"X-Title": "safe\r\nInjected: true"})

    policy = EndpointPolicy(max_response_bytes=100)
    validate_response_content_length("100", policy=policy)
    with pytest.raises(ResponseSizeLimitExceeded):
        validate_response_content_length("101", policy=policy)
