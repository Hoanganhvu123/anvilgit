"""Zero-egress SSRF URL classifier, IP obfuscation decoder, redirect chain validator, and policy engine."""

from __future__ import annotations

import ipaddress
import re
from dataclasses import dataclass, field
from typing import Any, Sequence
from urllib.parse import unquote, urlsplit, urlunsplit

_CONTROL_RE = re.compile(r"[\x00-\x1f\x7f]")
_IPV4_PART_RE = re.compile(r"^(?:0[xX][0-9a-fA-F]+|0[0-7]+|[0-9]+)$")
_HOSTNAME_LABEL_RE = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_SECRET_QUERY_KEY_RE = re.compile(r"(?:token|secret|key|sig|signature|password|auth|credential)", re.IGNORECASE)

METADATA_HOSTNAMES = frozenset(
    {
        "metadata",
        "metadata.google.internal",
        "metadata.goog",
        "metadata.aws",
        "metadata.azure.internal",
        "metadata.packet.net",
        "metadata.platformequinix.com",
        "instance-data",
        "instance-data.ec2.internal",
    }
)
LOCAL_HOSTNAMES = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "ip6-localhost",
        "ip6-loopback",
        "kubernetes.default",
        "kubernetes.default.svc",
        "kubernetes.default.svc.cluster.local",
        "host.docker.internal",
        "gateway.docker.internal",
    }
)
BLOCKED_SUFFIXES = (".localhost", ".local", ".internal", ".home.arpa", ".svc.cluster.local")

METADATA_IPS = frozenset(
    {
        "169.254.169.254",
        "169.254.170.2",
        "169.254.169.253",
        "100.100.100.200",
        "168.63.129.16",
        "fd00:ec2::254",
    }
)

SPECIAL_BLOCKED_NETWORKS: tuple[tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, str, str], ...] = (
    (ipaddress.ip_network("0.0.0.0/8"), "unspecified_range", "RFC 1122 unspecified source network"),
    (ipaddress.ip_network("10.0.0.0/8"), "rfc1918_private", "RFC 1918 private network"),
    (ipaddress.ip_network("100.64.0.0/10"), "cgnat_shared", "RFC 6598 Carrier-Grade NAT space"),
    (ipaddress.ip_network("127.0.0.0/8"), "loopback", "IPv4 loopback network"),
    (ipaddress.ip_network("169.254.0.0/16"), "link_local", "IPv4 link-local / cloud metadata range"),
    (ipaddress.ip_network("172.16.0.0/12"), "rfc1918_private", "RFC 1918 private network"),
    (ipaddress.ip_network("192.0.0.0/24"), "ietf_protocol", "IETF protocol assignment block"),
    (ipaddress.ip_network("192.0.2.0/24"), "documentation", "TEST-NET-1 documentation range"),
    (ipaddress.ip_network("192.168.0.0/16"), "rfc1918_private", "RFC 1918 private network"),
    (ipaddress.ip_network("198.18.0.0/15"), "benchmark_range", "RFC 2544 benchmarking range"),
    (ipaddress.ip_network("198.51.100.0/24"), "documentation", "TEST-NET-2 documentation range"),
    (ipaddress.ip_network("203.0.113.0/24"), "documentation", "TEST-NET-3 documentation range"),
    (ipaddress.ip_network("224.0.0.0/4"), "multicast", "IPv4 multicast space"),
    (ipaddress.ip_network("240.0.0.0/4"), "reserved_class_e", "RFC 1112 reserved space"),
    (ipaddress.ip_network("::/128"), "unspecified_v6", "IPv6 unspecified address"),
    (ipaddress.ip_network("::1/128"), "loopback_v6", "IPv6 loopback address"),
    (ipaddress.ip_network("100::/64"), "discard_v6", "RFC 6666 discard-only prefix"),
    (ipaddress.ip_network("fc00::/7"), "ula_private_v6", "RFC 4193 unique local IPv6"),
    (ipaddress.ip_network("fd00:ec2::/32"), "aws_imds_v6", "AWS EC2 IPv6 metadata prefix"),
    (ipaddress.ip_network("fe80::/10"), "link_local_v6", "IPv6 link-local prefix"),
    (ipaddress.ip_network("ff00::/8"), "multicast_v6", "IPv6 multicast prefix"),
    (ipaddress.ip_network("2001:db8::/32"), "documentation_v6", "IPv6 documentation prefix"),
)

NAT64_WELL_KNOWN = ipaddress.IPv6Network("64:ff9b::/96")
NAT64_LOCAL_USE = ipaddress.IPv6Network("64:ff9b:1::/48")
SIXTOFOUR_NET = ipaddress.IPv6Network("2002::/16")
TEREDO_NET = ipaddress.IPv6Network("2001:0000::/32")
IPV4_COMPAT_NET = ipaddress.IPv6Network("::/96")

_CONFUSABLE_SCRIPTS = (
    (0x0400, 0x04FF, "cyrillic"),
    (0x0370, 0x03FF, "greek"),
    (0x0530, 0x058F, "armenian"),
    (0x0590, 0x05FF, "hebrew"),
    (0xFF00, 0xFFEF, "fullwidth"),
)


@dataclass(frozen=True)
class SsrfPolicy:
    """Declarative SSRF evaluation rules for outbound webhooks, mirrors, and fetches."""

    allow_http: bool = False
    allowed_ports: tuple[int, ...] = (80, 443)
    allowed_domains: tuple[str, ...] = ()
    denied_domains: tuple[str, ...] = ()
    allowed_cidrs: tuple[str, ...] = ()
    denied_cidrs: tuple[str, ...] = ()
    block_cloud_metadata: bool = True
    block_private_ips: bool = True
    allow_idn: bool = False
    max_redirects: int = 5
    enforce_same_origin_redirect: bool = False
    block_credentials: bool = True
    require_fqdn: bool = False


@dataclass(frozen=True)
class DecodedHostInfo:
    """Normalized host classification including decoded IPv4/IPv6 obfuscations."""

    raw_host: str
    normalized_host: str
    host_kind: str
    canonical_ip: str | None = None
    embedded_ipv4: str | None = None
    encoding_notes: tuple[str, ...] = field(default_factory=tuple)
    is_idn: bool = False
    punycode_host: str | None = None


@dataclass(frozen=True)
class SsrfVerdict:
    """Structured allow/deny decision with risk severity and audit metadata."""

    allowed: bool
    url: str
    risk_level: str
    reason_code: str
    reason: str
    host_info: DecodedHostInfo | None = None
    matched_rule: str | None = None
    telemetry: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RedirectChainReport:
    """Result of validating an entire sequence of HTTP redirect hops."""

    allowed: bool
    hop_count: int
    verdicts: tuple[SsrfVerdict, ...]
    blocked_at_hop: int | None
    final_url: str | None
    reason: str


def _parse_ipv4_part(part: str) -> tuple[int | None, str | None]:
    """Decode one decimal, hex, or octal IPv4 label with explicit encoding tag."""
    if part.lower().startswith("0x"):
        if len(part) <= 2:
            return None, "invalid_hex"
        return int(part, 16), "hex"
    if len(part) > 1 and part.startswith("0"):
        if any(ch not in "01234567" for ch in part):
            return None, "invalid_octal"
        return int(part, 8), "octal"
    return int(part, 10), "decimal"


def decode_obfuscated_ipv4(host: str) -> tuple[ipaddress.IPv4Address | None, list[str]]:
    """Decode decimal, hex, octal, or 2/3-part shorthand IPv4 literals per inet_aton rules."""
    stripped = host.rstrip(".")
    if not stripped:
        return None, []
    parts = stripped.split(".")
    if len(parts) > 4:
        return None, []
    if not all(_IPV4_PART_RE.match(p) for p in parts):
        return None, []

    notes: list[str] = []
    values: list[int] = []
    for part in parts:
        val, tag = _parse_ipv4_part(part)
        if val is None:
            return None, [f"malformed_ipv4_part:{tag}"]
        if tag in ("hex", "octal"):
            notes.append(f"{tag}_octet")
        values.append(val)

    try:
        if len(values) == 1:
            if values[0] > 0xFFFFFFFF:
                return None, ["integer_ipv4_overflow"]
            notes.append("decimal_integer_ipv4")
            return ipaddress.IPv4Address(values[0]), sorted(set(notes))
        if len(values) == 2:
            if values[0] > 255 or values[1] > 0xFFFFFF:
                return None, ["shorthand_ipv4_overflow"]
            notes.append("shorthand_2part_ipv4")
            return ipaddress.IPv4Address((values[0] << 24) | values[1]), sorted(set(notes))
        if len(values) == 3:
            if values[0] > 255 or values[1] > 255 or values[2] > 0xFFFF:
                return None, ["shorthand_ipv4_overflow"]
            notes.append("shorthand_3part_ipv4")
            return ipaddress.IPv4Address((values[0] << 24) | (values[1] << 16) | values[2]), sorted(set(notes))
        if any(v > 255 for v in values):
            return None, ["dotted_ipv4_overflow"]
        return ipaddress.IPv4Address(bytes(values)), sorted(set(notes))
    except ValueError:
        return None, ["invalid_ipv4_bytes"]


def extract_embedded_ipv4(addr: ipaddress.IPv6Address) -> tuple[ipaddress.IPv4Address | None, str | None]:
    """Unwrap embedded IPv4 addresses inside IPv4-mapped, NAT64, 6to4, Teredo, and ::/96 prefixes."""
    if addr.ipv4_mapped is not None:
        return addr.ipv4_mapped, "ipv4_mapped_v6"
    if addr in NAT64_WELL_KNOWN or addr in NAT64_LOCAL_USE:
        raw = int(addr) & 0xFFFFFFFF
        return ipaddress.IPv4Address(raw), "nat64_embedded_v4"
    if addr in SIXTOFOUR_NET:
        raw = (int(addr) >> 80) & 0xFFFFFFFF
        return ipaddress.IPv4Address(raw), "6to4_embedded_v4"
    if addr in TEREDO_NET:
        inverted_client = (int(addr) & 0xFFFFFFFF) ^ 0xFFFFFFFF
        return ipaddress.IPv4Address(inverted_client), "teredo_client_v4"
    if addr in IPV4_COMPAT_NET and addr not in (ipaddress.IPv6Address("::"), ipaddress.IPv6Address("::1")):
        return ipaddress.IPv4Address(int(addr) & 0xFFFFFFFF), "ipv4_compat_v6"
    return None, None


def inspect_idn_homoglyphs(host: str) -> tuple[bool, str | None, list[str]]:
    """Detect non-ASCII Unicode labels, punycode xn-- domains, and mixed-script homoglyph risks."""
    notes: list[str] = []
    is_idn = any(ord(ch) > 127 for ch in host) or "xn--" in host.lower()
    punycode: str | None = None
    if is_idn:
        try:
            punycode = host.encode("idna").decode("ascii").lower()
        except UnicodeError:
            notes.append("invalid_idna_encoding")
        scripts_found: set[str] = set()
        has_latin = any("a" <= ch.lower() <= "z" for ch in host)
        for ch in host:
            cp = ord(ch)
            if cp > 127:
                for low, high, name in _CONFUSABLE_SCRIPTS:
                    if low <= cp <= high:
                        scripts_found.add(name)
        if scripts_found and has_latin:
            notes.append(f"mixed_script_homoglyph:{','.join(sorted(scripts_found))}")
        elif scripts_found:
            notes.append(f"non_latin_script:{','.join(sorted(scripts_found))}")
        if "xn--" in host.lower():
            notes.append("punycode_label")
    return is_idn, punycode, notes


def classify_ip_address(
    addr: ipaddress.IPv4Address | ipaddress.IPv6Address,
    *,
    policy: SsrfPolicy | None = None,
) -> tuple[bool, str, str, str]:
    """Classify an IP address as allowed or blocked against cloud metadata and RFC special ranges."""
    pol = policy or SsrfPolicy()
    if pol.allowed_cidrs:
        hit = match_cidr_rule(addr, pol.allowed_cidrs)
        if hit:
            return False, "none", "allowlist_cidr_match", f"IP allowed by CIDR rule {hit}"
    if pol.denied_cidrs:
        hit = match_cidr_rule(addr, pol.denied_cidrs)
        if hit:
            return True, "high", "denylist_cidr_match", f"IP denied by CIDR rule {hit}"

    if isinstance(addr, ipaddress.IPv6Address):
        embedded, emb_kind = extract_embedded_ipv4(addr)
        if embedded is not None:
            sub_blocked, sub_risk, sub_code, sub_msg = classify_ip_address(embedded, policy=pol)
            if sub_blocked:
                return True, sub_risk, f"{emb_kind}_{sub_code}", f"Embedded IPv4 {embedded} via {emb_kind}: {sub_msg}"
            return True, "high", f"{emb_kind}_disallowed", f"Embedded IPv4 tunnel ({emb_kind}) is disallowed"

    if pol.block_cloud_metadata and str(addr) in METADATA_IPS:
        return True, "critical", "cloud_metadata_ip", f"Cloud metadata endpoint IP {addr} is blocked"

    if pol.block_private_ips:
        for net, code, desc in SPECIAL_BLOCKED_NETWORKS:
            if addr in net:
                sev = "critical" if code in ("loopback", "loopback_v6", "aws_imds_v6", "link_local") else "high"
                return True, sev, code, f"{desc} ({net})"
        if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_multicast or addr.is_unspecified:
            return True, "high", "non_global_ip", f"Non-public IP address {addr} is blocked"
    return False, "none", "public_ip_allowed", "Public routable IP allowed"


def parse_and_classify_host(raw_host: str) -> DecodedHostInfo:
    """Normalize a hostname or IP literal and decode obfuscations, IPv6 tunnels, and IDN risks."""
    cleaned = raw_host.strip().lower()
    notes: list[str] = []
    if "%" in cleaned:
        notes.append("ipv6_zone_id")
        return DecodedHostInfo(raw_host, cleaned, "invalid", encoding_notes=tuple(notes))
    if cleaned.endswith("."):
        notes.append("trailing_dot_stripped")
    normalized = cleaned.rstrip(".")
    if not normalized:
        return DecodedHostInfo(raw_host, "", "invalid", encoding_notes=("empty_host",))

    is_idn, punycode, idn_notes = inspect_idn_homoglyphs(normalized)
    notes.extend(idn_notes)

    if ":" in normalized:
        try:
            v6 = ipaddress.IPv6Address(normalized)
        except ValueError:
            notes.append("malformed_ipv6")
            return DecodedHostInfo(raw_host, normalized, "invalid", encoding_notes=tuple(notes), is_idn=is_idn, punycode_host=punycode)
        embedded, emb_kind = extract_embedded_ipv4(v6)
        if emb_kind:
            notes.append(emb_kind)
        return DecodedHostInfo(
            raw_host=raw_host,
            normalized_host=normalized,
            host_kind="ipv6",
            canonical_ip=str(v6),
            embedded_ipv4=str(embedded) if embedded else None,
            encoding_notes=tuple(sorted(set(notes))),
            is_idn=is_idn,
            punycode_host=punycode,
        )

    decoded_v4, v4_notes = decode_obfuscated_ipv4(normalized)
    if decoded_v4 is not None:
        notes.extend(v4_notes)
        is_obfuscated = any(n in v4_notes for n in ("hex_octet", "octal_octet", "decimal_integer_ipv4", "shorthand_2part_ipv4", "shorthand_3part_ipv4"))
        return DecodedHostInfo(
            raw_host=raw_host,
            normalized_host=normalized,
            host_kind="obfuscated_ip" if is_obfuscated else "ipv4",
            canonical_ip=str(decoded_v4),
            embedded_ipv4=None,
            encoding_notes=tuple(sorted(set(notes))),
            is_idn=False,
            punycode_host=None,
        )
    if v4_notes:
        notes.extend(v4_notes)
        return DecodedHostInfo(raw_host, normalized, "invalid", encoding_notes=tuple(sorted(set(notes))))

    probe_domain = punycode if punycode else normalized
    if ".." in probe_domain or probe_domain.startswith(".") or probe_domain.startswith("[") or probe_domain.endswith("]"):
        notes.append("malformed_domain_syntax")
        return DecodedHostInfo(raw_host, normalized, "invalid", encoding_notes=tuple(sorted(set(notes))), is_idn=is_idn, punycode_host=punycode)
    labels = probe_domain.split(".")
    if not all(_HOSTNAME_LABEL_RE.match(lbl) for lbl in labels):
        notes.append("invalid_hostname_chars")
        return DecodedHostInfo(raw_host, normalized, "invalid", encoding_notes=tuple(sorted(set(notes))), is_idn=is_idn, punycode_host=punycode)
    return DecodedHostInfo(
        raw_host=raw_host,
        normalized_host=probe_domain,
        host_kind="domain",
        encoding_notes=tuple(sorted(set(notes))),
        is_idn=is_idn,
        punycode_host=punycode,
    )


def match_domain_rule(host: str, patterns: Sequence[str]) -> str | None:
    """Match a normalized domain against exact or wildcard (*.example.com) rules on label boundaries."""
    target = host.strip().lower().rstrip(".")
    for raw_pattern in patterns:
        pat = raw_pattern.strip().lower().rstrip(".")
        if not pat:
            continue
        if pat.startswith("*."):
            suffix = pat[1:]
            if target.endswith(suffix) and len(target) > len(suffix):
                return raw_pattern
        elif pat.startswith("."):
            if target.endswith(pat) and len(target) > len(pat):
                return raw_pattern
        elif target == pat:
            return raw_pattern
    return None


def match_cidr_rule(addr: ipaddress.IPv4Address | ipaddress.IPv6Address, cidrs: Sequence[str]) -> str | None:
    """Return the first matching CIDR string for an IP address, or None."""
    for raw_cidr in cidrs:
        try:
            net = ipaddress.ip_network(raw_cidr.strip(), strict=False)
        except ValueError:
            continue
        if isinstance(addr, type(net.network_address)) and addr in net:
            return raw_cidr
    return None


def _redact_url_for_audit(raw_url: str) -> str:
    """Strip userinfo and redact sensitive query parameter values before logging."""
    try:
        parsed = urlsplit(raw_url)
    except ValueError:
        return "<unparseable-url>"
    netloc = parsed.hostname or ""
    if parsed.port is not None:
        netloc = f"{netloc}:{parsed.port}"
    redacted_query = ""
    if parsed.query:
        items: list[str] = []
        for pair in parsed.query.split("&"):
            k, sep, v = pair.partition("=")
            if _SECRET_QUERY_KEY_RE.search(k):
                items.append(f"{k}=[REDACTED]" if sep else k)
            else:
                items.append(pair)
        redacted_query = "&".join(items)
    return urlunsplit((parsed.scheme, netloc, parsed.path, redacted_query, ""))


def _deny(url: str, risk: str, code: str, msg: str, host_info: DecodedHostInfo | None = None, rule: str | None = None) -> SsrfVerdict:
    return SsrfVerdict(
        allowed=False,
        url=url,
        risk_level=risk,
        reason_code=code,
        reason=msg,
        host_info=host_info,
        matched_rule=rule,
        telemetry={"redacted_url": _redact_url_for_audit(url), "decision": "deny", "code": code},
    )


def evaluate_ssrf_url(
    raw_url: str,
    *,
    policy: SsrfPolicy | None = None,
    resolved_ips: Sequence[str] | None = None,
) -> SsrfVerdict:
    """Evaluate a URL (and optional pre-resolved IPs) against zero-egress SSRF protections."""
    pol = policy or SsrfPolicy()
    if not isinstance(raw_url, str) or not raw_url.strip():
        return _deny(str(raw_url), "medium", "empty_url", "URL must be a non-empty string")
    if _CONTROL_RE.search(raw_url) or "\\" in raw_url:
        return _deny(raw_url, "high", "control_or_backslash", "URL contains control characters, CRLF, or backslashes")
    if any(ch.isspace() for ch in raw_url.strip()):
        return _deny(raw_url, "high", "embedded_whitespace", "URL contains embedded whitespace")
    decoded_once = unquote(raw_url)
    if _CONTROL_RE.search(decoded_once):
        return _deny(raw_url, "high", "encoded_control_chars", "Percent-encoded control characters or CRLF detected")
    decoded_twice = unquote(decoded_once)
    if _CONTROL_RE.search(decoded_twice) or "\\" in decoded_twice:
        return _deny(raw_url, "high", "double_encoded_control", "Double-encoded control character or backslash detected")

    cleaned = raw_url.strip()
    try:
        parsed = urlsplit(cleaned)
    except ValueError:
        return _deny(cleaned, "medium", "malformed_url", "Malformed URL syntax")

    scheme = parsed.scheme.lower()
    allowed_schemes = ("https", "http") if pol.allow_http else ("https",)
    if scheme not in allowed_schemes:
        return _deny(cleaned, "high", "disallowed_scheme", f"Scheme '{scheme or '<empty>'}' is not permitted")
    if pol.block_credentials and (parsed.username is not None or parsed.password is not None or "@" in parsed.netloc):
        return _deny(cleaned, "high", "embedded_credentials", "Embedded URL credentials (@) are forbidden")
    if not parsed.netloc or not parsed.hostname:
        return _deny(cleaned, "medium", "missing_hostname", "URL hostname is missing")
    try:
        port = parsed.port
    except ValueError:
        return _deny(cleaned, "medium", "invalid_port", "Invalid URL port")
    effective_port = port if port is not None else (443 if scheme == "https" else 80)
    if pol.allowed_ports and effective_port not in pol.allowed_ports:
        return _deny(cleaned, "medium", "disallowed_port", f"Port {effective_port} is not in allowed port list")

    host_info = parse_and_classify_host(parsed.hostname)
    if "ipv6_zone_id" in host_info.encoding_notes:
        return _deny(cleaned, "high", "ipv6_zone_id", "IPv6 zone identifiers are forbidden", host_info)
    if host_info.host_kind == "invalid":
        return _deny(cleaned, "high", "invalid_host", f"Invalid hostname syntax ({','.join(host_info.encoding_notes)})", host_info)

    if host_info.is_idn and not pol.allow_idn:
        return _deny(cleaned, "high", "idn_disallowed", "IDN/punycode hostnames are disallowed by policy", host_info)
    if any(n.startswith("mixed_script_homoglyph:") for n in host_info.encoding_notes):
        return _deny(cleaned, "high", "idn_homoglyph_risk", "Mixed-script IDN homoglyph hostname detected", host_info)

    if host_info.host_kind in ("ipv4", "ipv6", "obfuscated_ip") and host_info.canonical_ip:
        ip_obj = ipaddress.ip_address(host_info.canonical_ip)
        blocked, risk, code, msg = classify_ip_address(ip_obj, policy=pol)
        if blocked:
            return _deny(cleaned, risk, code, msg, host_info)
        if host_info.host_kind == "obfuscated_ip":
            return _deny(cleaned, "high", "obfuscated_ip_literal", f"Obfuscated IPv4 encoding detected ({','.join(host_info.encoding_notes)})", host_info)
    else:
        host = host_info.normalized_host
        if pol.block_cloud_metadata and host in METADATA_HOSTNAMES:
            return _deny(cleaned, "critical", "cloud_metadata_host", f"Cloud metadata hostname '{host}' is blocked", host_info)
        if host in LOCAL_HOSTNAMES or host.endswith(BLOCKED_SUFFIXES):
            return _deny(cleaned, "high", "internal_hostname", f"Internal/local hostname '{host}' is blocked", host_info)
        if pol.require_fqdn and "." not in host:
            return _deny(cleaned, "medium", "non_fqdn_host", f"Hostname '{host}' is not a fully qualified domain name", host_info)
        if pol.denied_domains:
            deny_rule = match_domain_rule(host, pol.denied_domains)
            if deny_rule:
                return _deny(cleaned, "high", "denylist_domain_match", f"Domain matched denylist rule '{deny_rule}'", host_info, deny_rule)
        if pol.allowed_domains:
            allow_rule = match_domain_rule(host, pol.allowed_domains)
            if not allow_rule:
                return _deny(cleaned, "high", "allowlist_domain_miss", f"Domain '{host}' does not match allowed_domains", host_info)

    if resolved_ips:
        for ip_str in resolved_ips:
            try:
                resolved = ipaddress.ip_address(ip_str.strip())
            except ValueError:
                return _deny(cleaned, "high", "invalid_resolved_ip", f"Pre-resolved IP {ip_str!r} is malformed", host_info)
            blocked, risk, code, msg = classify_ip_address(resolved, policy=pol)
            if blocked:
                return _deny(cleaned, risk, f"dns_rebinding_{code}", f"Resolved IP {resolved} blocked: {msg}", host_info)

    matched_allow = match_domain_rule(host_info.normalized_host, pol.allowed_domains) if pol.allowed_domains and host_info.host_kind == "domain" else None
    return SsrfVerdict(
        allowed=True,
        url=cleaned,
        risk_level="none",
        reason_code="allowed",
        reason="URL passed all zero-egress SSRF checks",
        host_info=host_info,
        matched_rule=matched_allow,
        telemetry={"redacted_url": _redact_url_for_audit(cleaned), "decision": "allow", "port": effective_port},
    )


def validate_redirect_chain(
    urls: Sequence[str],
    *,
    policy: SsrfPolicy | None = None,
) -> RedirectChainReport:
    """Validate every hop of a redirect chain against SSRF, loops, HTTPS downgrade, and hop limits."""
    pol = policy or SsrfPolicy()
    if not urls:
        return RedirectChainReport(False, 0, (), 0, None, "Redirect chain is empty")
    if len(urls) - 1 > pol.max_redirects:
        return RedirectChainReport(False, len(urls), (), pol.max_redirects + 1, None, f"Redirect count {len(urls) - 1} exceeds max_redirects={pol.max_redirects}")
    verdicts: list[SsrfVerdict] = []
    seen: set[str] = set()
    initial_origin: tuple[str, str, int] | None = None
    prev_scheme = ""
    for hop_idx, url in enumerate(urls):
        v = evaluate_ssrf_url(url, policy=pol)
        verdicts.append(v)
        if not v.allowed:
            return RedirectChainReport(False, len(verdicts), tuple(verdicts), hop_idx, None, f"Hop {hop_idx} blocked: {v.reason_code}")
        parsed = urlsplit(v.url)
        cur_port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        cur_origin = (parsed.scheme.lower(), (parsed.hostname or "").lower().rstrip("."), cur_port)
        if prev_scheme == "https" and cur_origin[0] == "http":
            return RedirectChainReport(False, len(verdicts), tuple(verdicts), hop_idx, None, f"Hop {hop_idx} attempted HTTPS-to-HTTP downgrade")
        if hop_idx == 0:
            initial_origin = cur_origin
        elif pol.enforce_same_origin_redirect and cur_origin != initial_origin:
            return RedirectChainReport(False, len(verdicts), tuple(verdicts), hop_idx, None, f"Hop {hop_idx} crossed origin boundary")
        canon = v.url
        if canon in seen:
            return RedirectChainReport(False, len(verdicts), tuple(verdicts), hop_idx, None, f"Redirect loop detected at hop {hop_idx}")
        seen.add(canon)
        prev_scheme = cur_origin[0]
    return RedirectChainReport(True, len(verdicts), tuple(verdicts), None, verdicts[-1].url, "All redirect hops validated")


def build_ssrf_audit_event(
    verdict: SsrfVerdict,
    *,
    request_id: str = "",
    source: str = "webhook",
) -> dict[str, Any]:
    """Emit secret-redacted SSRF policy verdict telemetry for structured security auditing."""
    return {
        "request_id": request_id,
        "source": source,
        "allowed": verdict.allowed,
        "risk_level": verdict.risk_level,
        "reason_code": verdict.reason_code,
        "reason": verdict.reason,
        "matched_rule": verdict.matched_rule,
        "redacted_url": verdict.telemetry.get("redacted_url", _redact_url_for_audit(verdict.url)),
        "host_kind": verdict.host_info.host_kind if verdict.host_info else None,
        "canonical_ip": verdict.host_info.canonical_ip if verdict.host_info else None,
        "embedded_ipv4": verdict.host_info.embedded_ipv4 if verdict.host_info else None,
        "encoding_notes": list(verdict.host_info.encoding_notes) if verdict.host_info else [],
    }
