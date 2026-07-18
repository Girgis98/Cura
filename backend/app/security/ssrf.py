"""Server-side endpoint validation for configurable model providers.

Provider URLs are admin-supplied input and must never be passed directly to an
HTTP client.  This module validates a URL before connection and supplies a
separate redirect validator so callers can re-check every `Location` value.
It intentionally does not perform HTTP requests itself.
"""

from __future__ import annotations

import ipaddress
import socket
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import TypeAlias, cast
from urllib.parse import SplitResult, urljoin, urlsplit, urlunsplit

IPAddress: TypeAlias = ipaddress.IPv4Address | ipaddress.IPv6Address
HostnameResolver: TypeAlias = Callable[[str, int], Sequence[str | IPAddress]]

_DEFAULT_ALLOWED_CUSTOM_HEADERS = frozenset(
    {
        "accept",
        "content-type",
        "http-referer",
        "user-agent",
        "x-title",
    }
)
_FORBIDDEN_METADATA_ADDRESSES = frozenset(
    {
        ipaddress.ip_address("100.100.100.200"),  # Alibaba Cloud metadata service
        ipaddress.ip_address("169.254.169.254"),  # AWS/Azure/GCP link-local metadata
        ipaddress.ip_address("fd00:ec2::254"),  # AWS IPv6 metadata service
    }
)


class EndpointValidationError(ValueError):
    """A safe, client-facing validation error for a provider endpoint."""


class ResponseSizeLimitExceeded(EndpointValidationError):
    """Raised when an outbound response exceeds the configured safe limit."""


@dataclass(frozen=True)
class EndpointPolicy:
    """Outbound URL policy for a provider connection.

    HTTPS on port 443 is the default.  Plain HTTP is usable only for named
    internal services explicitly listed by the application (for example the
    Compose ``ollama`` service).  Direct private-IP URLs remain disallowed, and
    metadata/link-local addresses are always blocked even for internal hosts.
    """

    allowed_https_ports: frozenset[int] = frozenset({443})
    allowed_http_hosts: frozenset[str] = frozenset()
    allowed_http_ports: frozenset[int] = frozenset()
    allowed_internal_hosts: frozenset[str] = frozenset()
    allow_cross_host_redirects: bool = False
    max_response_bytes: int = 2_000_000
    allowed_custom_headers: frozenset[str] = field(
        default_factory=lambda: _DEFAULT_ALLOWED_CUSTOM_HEADERS
    )

    def __post_init__(self) -> None:
        if self.max_response_bytes < 1:
            raise ValueError("max_response_bytes must be at least one")
        for port in (*self.allowed_https_ports, *self.allowed_http_ports):
            if not 1 <= port <= 65_535:
                raise ValueError("Allowed endpoint ports must be between 1 and 65535")

    @property
    def normalized_http_hosts(self) -> frozenset[str]:
        return frozenset(_normalize_hostname(host) for host in self.allowed_http_hosts)

    @property
    def normalized_internal_hosts(self) -> frozenset[str]:
        # A host explicitly approved for plain HTTP is necessarily an internal
        # service.  Include it here so callers do not need to duplicate the
        # same name in two policy fields.
        return frozenset(
            _normalize_hostname(host)
            for host in self.allowed_internal_hosts | self.allowed_http_hosts
        )

    @property
    def normalized_custom_headers(self) -> frozenset[str]:
        return frozenset(header.lower() for header in self.allowed_custom_headers)


@dataclass(frozen=True)
class ValidatedEndpoint:
    """Canonical, DNS-checked endpoint data safe to hand to an HTTP adapter."""

    url: str
    scheme: str
    host: str
    port: int
    resolved_addresses: tuple[IPAddress, ...]

    @property
    def origin(self) -> tuple[str, str, int]:
        return (self.scheme, self.host, self.port)


def validate_endpoint_url(
    raw_url: str,
    *,
    policy: EndpointPolicy | None = None,
    resolver: HostnameResolver | None = None,
) -> ValidatedEndpoint:
    """Validate scheme, authority, port, DNS answers, and response policy inputs.

    Every resolved address must be safe.  This protects against hostnames with a
    benign public address plus a private or metadata address, and callers should
    use this function immediately before opening a connection.
    """

    active_policy = policy or EndpointPolicy()
    split_result = _parse_endpoint_url(raw_url)
    scheme = split_result.scheme.lower()
    host = _normalize_hostname(split_result.hostname or "")
    port = _effective_port(split_result, scheme)

    _validate_scheme_host_and_port(scheme=scheme, host=host, port=port, policy=active_policy)
    addresses = _resolve_and_validate_addresses(
        host=host,
        port=port,
        policy=active_policy,
        resolver=resolver or resolve_hostname,
    )

    netloc = _canonical_netloc(host=host, port=port, scheme=scheme, explicit_port=split_result.port)
    canonical_url = urlunsplit((scheme, netloc, split_result.path or "/", "", ""))
    return ValidatedEndpoint(
        url=canonical_url,
        scheme=scheme,
        host=host,
        port=port,
        resolved_addresses=addresses,
    )


def validate_redirect_target(
    source: ValidatedEndpoint,
    location: str,
    *,
    policy: EndpointPolicy | None = None,
    resolver: HostnameResolver | None = None,
) -> ValidatedEndpoint:
    """Resolve and fully validate an HTTP redirect target before following it.

    Cross-host redirects are denied by default.  An application may explicitly
    opt in only when a provider's documented redirect topology requires it.
    """

    if not isinstance(location, str) or not location.strip():
        raise EndpointValidationError("Provider redirect location is invalid")
    active_policy = policy or EndpointPolicy()
    target = validate_endpoint_url(
        urljoin(source.url, location),
        policy=active_policy,
        resolver=resolver,
    )
    if not active_policy.allow_cross_host_redirects and target.origin != source.origin:
        raise EndpointValidationError("Cross-host provider redirects are not allowed")
    return target


def validate_custom_headers(
    headers: Mapping[str, str],
    *,
    policy: EndpointPolicy | None = None,
) -> dict[str, str]:
    """Validate administrator-configurable non-secret headers.

    Authentication is deliberately not in the allowlist: provider adapters add
    credentials themselves after decrypting server-side secrets.  This prevents
    a custom connection form from forwarding arbitrary proxy, host, or cookie
    headers.
    """

    active_policy = policy or EndpointPolicy()
    safe_headers: dict[str, str] = {}
    for name, value in headers.items():
        normalized_name = name.lower()
        if normalized_name not in active_policy.normalized_custom_headers:
            raise EndpointValidationError("A configured provider header is not allowed")
        if not _is_valid_header_name(name) or not isinstance(value, str):
            raise EndpointValidationError("A configured provider header is invalid")
        if "\r" in value or "\n" in value:
            raise EndpointValidationError("A configured provider header is invalid")
        safe_headers[normalized_name] = value
    return safe_headers


def validate_response_content_length(
    content_length: str | int | None,
    *,
    policy: EndpointPolicy | None = None,
) -> None:
    """Reject a known-too-large provider response before reading its body.

    HTTP adapters must additionally enforce the same limit while streaming a
    chunked response because a peer may omit or lie about ``Content-Length``.
    """

    if content_length is None:
        return
    active_policy = policy or EndpointPolicy()
    try:
        size = int(content_length)
    except (TypeError, ValueError) as error:
        raise EndpointValidationError("Provider response content length is invalid") from error
    if size < 0:
        raise EndpointValidationError("Provider response content length is invalid")
    if size > active_policy.max_response_bytes:
        raise ResponseSizeLimitExceeded("Provider response exceeds the configured size limit")


def resolve_hostname(host: str, port: int) -> tuple[str, ...]:
    """Resolve a hostname at connection time, returning only IP address strings."""

    try:
        records = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except socket.gaierror as error:
        raise EndpointValidationError("Provider hostname could not be resolved") from error
    addresses = tuple(dict.fromkeys(cast(str, record[4][0]) for record in records))
    if not addresses:
        raise EndpointValidationError("Provider hostname could not be resolved")
    return addresses


def _parse_endpoint_url(raw_url: str) -> SplitResult:
    if not isinstance(raw_url, str) or not raw_url.strip():
        raise EndpointValidationError("Provider endpoint URL is required")
    if any(character in raw_url for character in ("\r", "\n", "\t")):
        raise EndpointValidationError("Provider endpoint URL is invalid")
    try:
        parsed = urlsplit(raw_url.strip())
        _ = parsed.port
    except ValueError as error:
        raise EndpointValidationError("Provider endpoint URL is invalid") from error
    if parsed.username is not None or parsed.password is not None:
        raise EndpointValidationError("Provider endpoint URL must not include credentials")
    if not parsed.scheme or not parsed.hostname:
        raise EndpointValidationError("Provider endpoint URL must include a scheme and hostname")
    if parsed.query or parsed.fragment:
        raise EndpointValidationError("Provider endpoint URL must not include a query or fragment")
    return parsed


def _normalize_hostname(host: str) -> str:
    if not isinstance(host, str) or not host:
        raise EndpointValidationError("Provider endpoint hostname is invalid")
    normalized = host.rstrip(".").lower()
    if not normalized or "%" in normalized:
        raise EndpointValidationError("Provider endpoint hostname is invalid")
    try:
        return normalized.encode("idna").decode("ascii")
    except UnicodeError as error:
        raise EndpointValidationError("Provider endpoint hostname is invalid") from error


def _effective_port(parsed: SplitResult, scheme: str) -> int:
    if scheme == "https":
        return parsed.port or 443
    if scheme == "http":
        return parsed.port or 80
    raise EndpointValidationError("Provider endpoint scheme is not allowed")


def _validate_scheme_host_and_port(
    *,
    scheme: str,
    host: str,
    port: int,
    policy: EndpointPolicy,
) -> None:
    if scheme == "https":
        if port not in policy.allowed_https_ports:
            raise EndpointValidationError("Provider endpoint port is not allowed")
    elif scheme == "http":
        if host not in policy.normalized_http_hosts or port not in policy.allowed_http_ports:
            raise EndpointValidationError("Plain HTTP is not allowed for this provider endpoint")
    else:
        raise EndpointValidationError("Provider endpoint scheme is not allowed")


def _resolve_and_validate_addresses(
    *,
    host: str,
    port: int,
    policy: EndpointPolicy,
    resolver: HostnameResolver,
) -> tuple[IPAddress, ...]:
    host_is_literal = _try_parse_ip(host)
    addresses: tuple[IPAddress, ...]
    if host_is_literal is not None:
        addresses = (host_is_literal,)
    else:
        try:
            addresses = tuple(_parse_ip(address) for address in resolver(host, port))
        except (TypeError, ValueError) as error:
            raise EndpointValidationError("Provider hostname could not be resolved") from error
    if not addresses:
        raise EndpointValidationError("Provider hostname could not be resolved")

    for address in addresses:
        _validate_resolved_address(
            address=address,
            host=host,
            host_is_literal=host_is_literal is not None,
            policy=policy,
        )
    return tuple(dict.fromkeys(addresses))


def _try_parse_ip(host: str) -> IPAddress | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def _parse_ip(address: str | IPAddress) -> IPAddress:
    try:
        return ipaddress.ip_address(address)
    except ValueError as error:
        raise EndpointValidationError("Provider hostname resolved to an invalid address") from error


def _validate_resolved_address(
    *,
    address: IPAddress,
    host: str,
    host_is_literal: bool,
    policy: EndpointPolicy,
) -> None:
    if address in _FORBIDDEN_METADATA_ADDRESSES or address.is_link_local:
        raise EndpointValidationError("Provider endpoint resolves to a blocked address")
    if address.is_global:
        return
    if not host_is_literal and host in policy.normalized_internal_hosts:
        return
    raise EndpointValidationError("Provider endpoint resolves to a blocked address")


def _canonical_netloc(*, host: str, port: int, scheme: str, explicit_port: int | None) -> str:
    display_host = f"[{host}]" if ":" in host else host
    default_port = 443 if scheme == "https" else 80
    if explicit_port is None and port == default_port:
        return display_host
    return f"{display_host}:{port}"


def _is_valid_header_name(value: str) -> bool:
    if not value:
        return False
    return all(character.isalnum() or character in "!#$%&'*+-.^_`|~" for character in value)
