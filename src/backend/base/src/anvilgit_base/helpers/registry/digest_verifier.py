"""OCI, PyPI, npm SRI, Cargo package digest verifier and supply-chain attestation checker."""

from __future__ import annotations

import base64
import hashlib
import hmac
import re
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Mapping, Sequence

DIGEST_ALGO_LENGTHS = {"sha256": 64, "sha512": 128, "sha1": 40, "md5": 32}
WEAK_ALGORITHMS = frozenset({"sha1", "md5"})
SRI_ALGO_BYTE_LENGTHS = {"sha256": 32, "sha384": 48, "sha512": 64}

OCI_MANIFEST_V2_TYPE = "application/vnd.oci.image.manifest.v1+json"
DOCKER_MANIFEST_V2_TYPE = "application/vnd.docker.distribution.manifest.v2+json"
OCI_INDEX_V1_TYPE = "application/vnd.oci.image.index.v1+json"
DOCKER_MANIFEST_LIST_TYPE = "application/vnd.docker.distribution.manifest.list.v2+json"
ALLOWED_MANIFEST_TYPES = frozenset({OCI_MANIFEST_V2_TYPE, DOCKER_MANIFEST_V2_TYPE})
ALLOWED_INDEX_TYPES = frozenset({OCI_INDEX_V1_TYPE, DOCKER_MANIFEST_LIST_TYPE})

_OCI_DIGEST_RE = re.compile(r"^([a-z0-9][a-z0-9+._-]*):([0-9a-fA-F]+)$")
_SRI_TOKEN_RE = re.compile(r"^(sha256|sha384|sha512)-([A-Za-z0-9+/=]+)$")
_PEP503_RE = re.compile(r"[-_.]+")
_WHEEL_RE = re.compile(
    r"^(?P<dist>[A-Za-z0-9_]+)-(?P<ver>[A-Za-z0-9_.!+]+)"
    r"(?:-(?P<build>[0-9][A-Za-z0-9_.]*))?"
    r"-(?P<py>[A-Za-z0-9_.]+)-(?P<abi>[A-Za-z0-9_.]+)-(?P<plat>[A-Za-z0-9_.]+)\.whl$"
)
_SDIST_RE = re.compile(r"^(?P<dist>[A-Za-z0-9._-]+)-(?P<ver>[0-9][A-Za-z0-9_.!+-]*)\.(?:tar\.gz|zip)$")
_HEX64_RE = re.compile(r"^[0-9a-f]{64}$")
_SEMVER_CRATE_RE = re.compile(r"^[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?(?:\+[0-9A-Za-z.-]+)?$")


class DigestFormatError(ValueError):
    """Raised when an OCI, SRI, PyPI, or Cargo digest expression is malformed."""


@dataclass(frozen=True)
class ParsedOciDigest:
    """Structured OCI content-addressable digest."""

    algorithm: str
    hex_digest: str
    canonical: str
    is_weak: bool


@dataclass(frozen=True)
class ParsedSriToken:
    """Single parsed W3C Subresource Integrity hash token."""

    algorithm: str
    base64_digest: str
    raw_bytes: bytes


@dataclass(frozen=True)
class WheelMetadata:
    """PEP 427 parsed wheel filename components."""

    filename: str
    normalized_name: str
    version: str
    build_tag: str | None
    python_tags: tuple[str, ...]
    abi_tags: tuple[str, ...]
    platform_tags: tuple[str, ...]
    is_pure_python: bool


@dataclass(frozen=True)
class ManifestValidationReport:
    """Validation result for an OCI v1 image manifest or multi-arch image index."""

    valid: bool
    kind: str
    media_type: str | None
    layer_count: int
    total_size_bytes: int
    layer_chain_root: str | None
    platforms: tuple[str, ...] = field(default_factory=tuple)
    errors: tuple[str, ...] = field(default_factory=tuple)
    warnings: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class AttestationCheckReport:
    """Result of verifying SBOM/provenance attestation subject bindings."""

    valid: bool
    predicate_type: str | None
    builder_id: str | None
    matched_subjects: tuple[str, ...]
    missing_subjects: tuple[str, ...]
    errors: tuple[str, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class MultiDigestReport:
    """Constant-time verification summary across one or more expected digests."""

    all_passed: bool
    passed_count: int
    failed_count: int
    weak_warnings: tuple[str, ...]
    results: dict[str, bool]


def parse_oci_digest(digest: str, *, allow_weak: bool = True) -> ParsedOciDigest:
    """Parse and validate an OCI digest string ('algo:hex')."""
    if not isinstance(digest, str) or not digest.strip():
        raise DigestFormatError("OCI digest must be a non-empty string")
    match = _OCI_DIGEST_RE.match(digest.strip())
    if not match:
        raise DigestFormatError(f"Malformed OCI digest syntax: {digest!r}")
    alg = match.group(1).lower()
    hex_val = match.group(2).lower()
    if alg not in DIGEST_ALGO_LENGTHS:
        raise DigestFormatError(f"Unsupported OCI digest algorithm: {alg!r}")
    expected_len = DIGEST_ALGO_LENGTHS[alg]
    if len(hex_val) != expected_len:
        raise DigestFormatError(f"Digest length {len(hex_val)} != expected {expected_len} for {alg}")
    is_weak = alg in WEAK_ALGORITHMS
    if is_weak and not allow_weak:
        raise DigestFormatError(f"Weak digest algorithm {alg!r} is forbidden by policy")
    return ParsedOciDigest(alg, hex_val, f"{alg}:{hex_val}", is_weak)


def compute_oci_digest(payload: bytes, *, algorithm: str = "sha256") -> str:
    """Compute canonical OCI digest ('algo:hex') over raw bytes."""
    alg = algorithm.lower().strip()
    if alg not in DIGEST_ALGO_LENGTHS:
        raise DigestFormatError(f"Unsupported algorithm: {alg!r}")
    hasher = hashlib.new(alg)
    hasher.update(payload)
    return f"{alg}:{hasher.hexdigest()}"


def verify_oci_digest(
    payload: bytes,
    expected_digest: str,
    *,
    allow_weak: bool = False,
) -> tuple[bool, str]:
    """Verify bytes against an expected OCI digest in constant time."""
    try:
        parsed = parse_oci_digest(expected_digest, allow_weak=allow_weak)
    except DigestFormatError as exc:
        return False, str(exc)
    actual = compute_oci_digest(payload, algorithm=parsed.algorithm)
    if hmac.compare_digest(actual, parsed.canonical):
        return True, "digest_matched"
    return False, f"digest_mismatch (expected {parsed.canonical}, got {actual})"


def parse_sri_header(integrity: str) -> list[ParsedSriToken]:
    """Parse space-separated npm/W3C Subresource Integrity tokens."""
    if not isinstance(integrity, str) or not integrity.strip():
        raise DigestFormatError("SRI integrity string must be non-empty")
    tokens: list[ParsedSriToken] = []
    for raw in integrity.strip().split():
        clean = raw.split("?", 1)[0]
        match = _SRI_TOKEN_RE.match(clean)
        if not match:
            raise DigestFormatError(f"Malformed SRI token: {raw!r}")
        alg = match.group(1).lower()
        b64_part = match.group(2)
        try:
            decoded = base64.b64decode(b64_part.encode("ascii"), validate=True)
        except Exception as exc:
            raise DigestFormatError(f"Invalid base64 in SRI token {raw!r}") from exc
        if len(decoded) != SRI_ALGO_BYTE_LENGTHS[alg]:
            raise DigestFormatError(f"Decoded SRI byte length {len(decoded)} != {SRI_ALGO_BYTE_LENGTHS[alg]} for {alg}")
        tokens.append(ParsedSriToken(alg, b64_part, decoded))
    if not tokens:
        raise DigestFormatError("No valid SRI tokens parsed")
    return tokens


def compute_sri_digest(payload: bytes, *, algorithm: str = "sha384") -> str:
    """Compute W3C/npm SRI integrity token ('sha384-<base64>')."""
    alg = algorithm.lower().strip()
    if alg not in SRI_ALGO_BYTE_LENGTHS:
        raise DigestFormatError(f"Unsupported SRI algorithm: {alg!r}")
    raw = hashlib.new(alg, payload).digest()
    return f"{alg}-{base64.b64encode(raw).decode('ascii')}"


def verify_sri_integrity(payload: bytes, integrity: str) -> tuple[bool, str | None, str]:
    """Verify bytes against the strongest supported hash algorithm in an SRI header."""
    try:
        tokens = parse_sri_header(integrity)
    except DigestFormatError as exc:
        return False, None, str(exc)
    strength_rank = {"sha512": 3, "sha384": 2, "sha256": 1}
    top_rank = max(strength_rank[t.algorithm] for t in tokens)
    strongest = [t for t in tokens if strength_rank[t.algorithm] == top_rank]
    for tok in strongest:
        actual = hashlib.new(tok.algorithm, payload).digest()
        if hmac.compare_digest(actual, tok.raw_bytes):
            return True, tok.algorithm, f"sri_matched:{tok.algorithm}"
    return False, strongest[0].algorithm, "sri_digest_mismatch"


def normalize_pep503_name(name: str) -> str:
    """Normalize a Python package distribution name per PEP 503."""
    if not isinstance(name, str) or not name.strip():
        raise DigestFormatError("Package name must not be empty")
    return _PEP503_RE.sub("-", name.strip()).lower()


def parse_pypi_artifact_filename(filename: str) -> WheelMetadata | dict[str, str]:
    """Parse PyPI wheel (.whl) or sdist (.tar.gz/.zip) filenames with PEP 503 normalization."""
    base = filename.rsplit("/", 1)[-1]
    wm = _WHEEL_RE.match(base)
    if wm:
        py_tags = tuple(wm.group("py").split("."))
        abi_tags = tuple(wm.group("abi").split("."))
        plat_tags = tuple(wm.group("plat").split("."))
        is_pure = abi_tags == ("none",) and plat_tags == ("any",)
        return WheelMetadata(
            filename=base,
            normalized_name=normalize_pep503_name(wm.group("dist")),
            version=wm.group("ver"),
            build_tag=wm.group("build"),
            python_tags=py_tags,
            abi_tags=abi_tags,
            platform_tags=plat_tags,
            is_pure_python=is_pure,
        )
    sm = _SDIST_RE.match(base)
    if sm:
        return {
            "kind": "sdist",
            "filename": base,
            "normalized_name": normalize_pep503_name(sm.group("dist")),
            "version": sm.group("ver"),
        }
    raise DigestFormatError(f"Unrecognized PyPI artifact filename: {filename!r}")


def verify_cargo_checksum(
    crate_bytes: bytes,
    expected_sha256: str,
    *,
    version: str | None = None,
    yanked: bool = False,
) -> tuple[bool, list[str]]:
    """Verify Cargo crate SHA-256 checksum hex, optional SemVer syntax, and yank state."""
    issues: list[str] = []
    ck = expected_sha256.strip().lower()
    if not _HEX64_RE.match(ck):
        return False, ["Cargo checksum must be a 64-character lowercase SHA-256 hex digest"]
    if version is not None and not _SEMVER_CRATE_RE.match(version.strip()):
        issues.append(f"Invalid Cargo SemVer version: {version!r}")
    if yanked:
        issues.append("Crate version is marked yanked in Cargo index")
    actual = hashlib.sha256(crate_bytes).hexdigest()
    if not hmac.compare_digest(actual, ck):
        issues.append(f"Cargo checksum mismatch (expected {ck}, got {actual})")
    return not issues, issues


def compute_layer_chain_root(layer_digests: Sequence[str]) -> str:
    """Compute chained domain-separated Merkle-style SHA-256 root over ordered OCI layer digests."""
    if not layer_digests:
        return f"sha256:{hashlib.sha256(b'anvilgit:empty-layers:v1').hexdigest()}"
    leaves = [
        hashlib.sha256(b"\x00layer:" + parse_oci_digest(d, allow_weak=True).canonical.encode("ascii")).digest()
        for d in layer_digests
    ]
    level = leaves
    while len(level) > 1:
        nxt: list[bytes] = []
        for idx in range(0, len(level), 2):
            if idx + 1 < len(level):
                nxt.append(hashlib.sha256(b"\x01node:" + level[idx] + level[idx + 1]).digest())
            else:
                nxt.append(level[idx])
        level = nxt
    return f"sha256:{level[0].hex()}"


def _validate_descriptor(desc: Any, label: str, *, allow_weak: bool, errors: list[str], warnings: list[str]) -> tuple[str | None, int]:
    if not isinstance(desc, Mapping):
        errors.append(f"{label} descriptor must be an object")
        return None, 0
    digest = desc.get("digest")
    size = desc.get("size")
    media_type = desc.get("mediaType")
    if not isinstance(media_type, str) or not media_type.strip():
        errors.append(f"{label} missing mediaType")
    if not isinstance(size, int) or isinstance(size, bool) or size < 0:
        errors.append(f"{label} has invalid size {size!r}")
        size_val = 0
    else:
        size_val = size
    parsed_d: str | None = None
    try:
        pd = parse_oci_digest(str(digest or ""), allow_weak=allow_weak)
        parsed_d = pd.canonical
        if pd.is_weak:
            warnings.append(f"{label} uses weak digest algorithm {pd.algorithm}")
    except DigestFormatError as exc:
        errors.append(f"{label}: {exc}")
    return parsed_d, size_val


def validate_oci_manifest(
    manifest: Mapping[str, Any],
    *,
    allow_weak: bool = False,
    max_layers: int = 128,
    max_total_bytes: int = 50 * 1024 * 1024 * 1024,
) -> ManifestValidationReport:
    """Validate an OCI v1 image manifest or multi-architecture image index schema and digests."""
    errors: list[str] = []
    warnings: list[str] = []
    schema_ver = manifest.get("schemaVersion")
    media_type = manifest.get("mediaType")
    if schema_ver != 2:
        errors.append(f"Unsupported schemaVersion {schema_ver!r}; expected 2")

    if media_type in ALLOWED_INDEX_TYPES or ("manifests" in manifest and "layers" not in manifest):
        if media_type is not None and media_type not in ALLOWED_INDEX_TYPES:
            errors.append(f"Unexpected index mediaType {media_type!r}")
        sub_manifests = manifest.get("manifests")
        if not isinstance(sub_manifests, list) or not sub_manifests:
            errors.append("OCI image index must declare a non-empty 'manifests' array")
            return ManifestValidationReport(False, "index", str(media_type), 0, 0, None, (), tuple(errors), tuple(warnings))
        seen_platforms: set[str] = set()
        platforms: list[str] = []
        total_size = 0
        digests: list[str] = []
        for idx, entry in enumerate(sub_manifests):
            dig, sz = _validate_descriptor(entry, f"manifests[{idx}]", allow_weak=allow_weak, errors=errors, warnings=warnings)
            total_size += sz
            if dig:
                digests.append(dig)
            if isinstance(entry, Mapping):
                plat = entry.get("platform")
                if isinstance(plat, Mapping):
                    os_name = str(plat.get("os", "")).strip()
                    arch = str(plat.get("architecture", "")).strip()
                    variant = str(plat.get("variant", "")).strip()
                    if not os_name or not arch:
                        errors.append(f"manifests[{idx}] platform missing os/architecture")
                    key = f"{os_name}/{arch}/{variant}" if variant else f"{os_name}/{arch}"
                    if key in seen_platforms:
                        errors.append(f"Duplicate platform entry '{key}' in OCI image index")
                    seen_platforms.add(key)
                    platforms.append(key)
        chain_root = compute_layer_chain_root(digests) if len(digests) == len(sub_manifests) else None
        return ManifestValidationReport(
            valid=not errors,
            kind="index",
            media_type=media_type,
            layer_count=len(sub_manifests),
            total_size_bytes=total_size,
            layer_chain_root=chain_root,
            platforms=tuple(platforms),
            errors=tuple(errors),
            warnings=tuple(warnings),
        )

    if media_type is not None and media_type not in ALLOWED_MANIFEST_TYPES:
        errors.append(f"Unsupported manifest mediaType {media_type!r}")
    config = manifest.get("config")
    _, cfg_size = _validate_descriptor(config, "config", allow_weak=allow_weak, errors=errors, warnings=warnings)
    layers = manifest.get("layers")
    if not isinstance(layers, list) or not layers:
        errors.append("OCI manifest must include a non-empty 'layers' array")
        return ManifestValidationReport(False, "manifest", media_type, 0, cfg_size, None, (), tuple(errors), tuple(warnings))
    if len(layers) > max_layers:
        errors.append(f"Layer count {len(layers)} exceeds maximum {max_layers}")
    layer_digests: list[str] = []
    total_size = cfg_size
    for idx, layer in enumerate(layers):
        dig, sz = _validate_descriptor(layer, f"layers[{idx}]", allow_weak=allow_weak, errors=errors, warnings=warnings)
        total_size += sz
        if dig:
            layer_digests.append(dig)
    if total_size > max_total_bytes:
        errors.append(f"Total image size {total_size} exceeds budget {max_total_bytes}")
    chain_root = compute_layer_chain_root(layer_digests) if len(layer_digests) == len(layers) else None
    return ManifestValidationReport(
        valid=not errors,
        kind="manifest",
        media_type=media_type,
        layer_count=len(layers),
        total_size_bytes=total_size,
        layer_chain_root=chain_root,
        platforms=(),
        errors=tuple(errors),
        warnings=tuple(warnings),
    )


def verify_attestation_binding(
    statement: Mapping[str, Any],
    expected_digests: Sequence[str],
    *,
    allowed_predicate_types: Sequence[str] = (
        "https://slsa.dev/provenance/v1",
        "https://spdx.dev/Document",
        "https://cyclonedx.org/bom",
    ),
    allowed_builders: Sequence[str] = (),
    now_ts: float | None = None,
) -> AttestationCheckReport:
    """Verify an in-toto SBOM or SLSA provenance statement binds expected artifact digests."""
    errors: list[str] = []
    if statement.get("_type") != "https://in-toto.io/Statement/v1":
        errors.append("Attestation _type must be 'https://in-toto.io/Statement/v1'")
    pred_type = str(statement.get("predicateType", "")).strip() or None
    if not pred_type or (allowed_predicate_types and pred_type not in allowed_predicate_types):
        errors.append(f"Disallowed or missing predicateType: {pred_type!r}")

    subjects = statement.get("subject")
    subject_digests: set[str] = set()
    if not isinstance(subjects, list) or not subjects:
        errors.append("Attestation missing non-empty 'subject' array")
    else:
        for idx, subj in enumerate(subjects):
            if not isinstance(subj, Mapping) or not isinstance(subj.get("digest"), Mapping):
                errors.append(f"subject[{idx}] missing digest mapping")
                continue
            for alg, hex_val in subj["digest"].items():
                try:
                    pd = parse_oci_digest(f"{alg}:{hex_val}", allow_weak=False)
                    subject_digests.add(pd.canonical)
                except DigestFormatError as exc:
                    errors.append(f"subject[{idx}]: {exc}")

    matched: list[str] = []
    missing: list[str] = []
    for raw_exp in expected_digests:
        try:
            canon = parse_oci_digest(raw_exp, allow_weak=False).canonical
        except DigestFormatError as exc:
            errors.append(str(exc))
            missing.append(raw_exp)
            continue
        if any(hmac.compare_digest(canon, sd) for sd in subject_digests):
            matched.append(canon)
        else:
            missing.append(canon)
    if missing:
        errors.append(f"Attestation does not bind expected digest(s): {', '.join(missing)}")

    predicate = statement.get("predicate")
    builder_id: str | None = None
    if isinstance(predicate, Mapping):
        run_details = predicate.get("runDetails")
        if isinstance(run_details, Mapping):
            builder = run_details.get("builder")
            if isinstance(builder, Mapping) and builder.get("id"):
                builder_id = str(builder["id"])
            meta = run_details.get("metadata")
            if isinstance(meta, Mapping) and meta.get("finishedOn"):
                raw_fin = str(meta["finishedOn"]).replace("Z", "+00:00")
                try:
                    fin_dt = datetime.fromisoformat(raw_fin)
                    ref_now = datetime.now(timezone.utc).timestamp() if now_ts is None else now_ts
                    if fin_dt.timestamp() > ref_now + 300.0:
                        errors.append("Attestation finishedOn timestamp is unreasonably far in the future")
                except ValueError:
                    errors.append(f"Malformed attestation finishedOn timestamp: {meta['finishedOn']!r}")
    if allowed_builders and (not builder_id or builder_id not in allowed_builders):
        errors.append(f"Builder identity {builder_id!r} not in allowed_builders")

    return AttestationCheckReport(
        valid=not errors,
        predicate_type=pred_type,
        builder_id=builder_id,
        matched_subjects=tuple(matched),
        missing_subjects=tuple(missing),
        errors=tuple(errors),
    )


def verify_multi_digests(
    payload: bytes,
    digests: Mapping[str, str],
    *,
    allow_weak: bool = False,
) -> MultiDigestReport:
    """Verify bytes against multiple named OCI or SRI digests in constant time."""
    results: dict[str, bool] = {}
    weak_warnings: list[str] = []
    for label, spec in digests.items():
        if ":" in spec:
            ok, _ = verify_oci_digest(payload, spec, allow_weak=allow_weak)
            try:
                parsed = parse_oci_digest(spec, allow_weak=True)
                if parsed.is_weak:
                    weak_warnings.append(f"{label} uses weak algorithm {parsed.algorithm}")
            except DigestFormatError:
                pass
            results[label] = ok
        elif "-" in spec:
            ok, _, _ = verify_sri_integrity(payload, spec)
            results[label] = ok
        else:
            results[label] = False
    passed = sum(1 for v in results.values() if v)
    return MultiDigestReport(
        all_passed=bool(results) and passed == len(results),
        passed_count=passed,
        failed_count=len(results) - passed,
        weak_warnings=tuple(weak_warnings),
        results=results,
    )


def is_wheel_compatible(
    wheel: WheelMetadata,
    *,
    python_tags: Sequence[str] = ("py3", "cp311", "cp312"),
    abi_tags: Sequence[str] = ("none",),
    platform_tags: Sequence[str] = ("any",),
) -> bool:
    """Return True if at least one (py, abi, platform) triple in the wheel matches the target set."""
    py_set = set(python_tags)
    abi_set = set(abi_tags)
    plat_set = set(platform_tags)
    for py in wheel.python_tags:
        if py not in py_set:
            continue
        for abi in wheel.abi_tags:
            if abi not in abi_set:
                continue
            for plat in wheel.platform_tags:
                if plat in plat_set:
                    return True
    return False


def verify_pypi_hash_url(
    url: str,
    payload: bytes,
    *,
    allow_weak: bool = False,
) -> tuple[bool, str]:
    """Extract PEP 503 '#algo=hex' fragment from a PyPI artifact URL and verify payload bytes."""
    if "#" not in url:
        return False, "PyPI artifact URL lacks '#algo=hex' digest fragment"
    _, fragment = url.rsplit("#", 1)
    if "=" not in fragment:
        return False, f"Malformed PyPI hash fragment: {fragment!r}"
    alg, hex_val = fragment.split("=", 1)
    return verify_oci_digest(payload, f"{alg.strip()}:{hex_val.strip()}", allow_weak=allow_weak)


def build_supply_chain_report(
    artifact_name: str,
    payload: bytes,
    *,
    oci_digest: str | None = None,
    sri_integrity: str | None = None,
    cargo_sha256: str | None = None,
    manifest: Mapping[str, Any] | None = None,
    attestation: Mapping[str, Any] | None = None,
    allowed_builders: Sequence[str] = (),
    allow_weak: bool = False,
) -> dict[str, Any]:
    """Run unified OCI/SRI/Cargo/manifest/attestation verification into a structured JSON report."""
    checks: dict[str, Any] = {}
    all_ok = True
    computed_sha256 = compute_oci_digest(payload, algorithm="sha256")
    if oci_digest is not None:
        ok, msg = verify_oci_digest(payload, oci_digest, allow_weak=allow_weak)
        checks["oci_digest"] = {"passed": ok, "detail": msg}
        all_ok = all_ok and ok
    if sri_integrity is not None:
        ok, alg, msg = verify_sri_integrity(payload, sri_integrity)
        checks["sri"] = {"passed": ok, "algorithm": alg, "detail": msg}
        all_ok = all_ok and ok
    if cargo_sha256 is not None:
        ok, issues = verify_cargo_checksum(payload, cargo_sha256)
        checks["cargo"] = {"passed": ok, "issues": issues}
        all_ok = all_ok and ok
    if manifest is not None:
        mrep = validate_oci_manifest(manifest, allow_weak=allow_weak)
        checks["manifest"] = {
            "passed": mrep.valid,
            "kind": mrep.kind,
            "layer_count": mrep.layer_count,
            "layer_chain_root": mrep.layer_chain_root,
            "errors": list(mrep.errors),
            "warnings": list(mrep.warnings),
        }
        all_ok = all_ok and mrep.valid
    if attestation is not None:
        arep = verify_attestation_binding(attestation, [oci_digest or computed_sha256], allowed_builders=allowed_builders)
        checks["attestation"] = {
            "passed": arep.valid,
            "predicate_type": arep.predicate_type,
            "builder_id": arep.builder_id,
            "matched_subjects": list(arep.matched_subjects),
            "errors": list(arep.errors),
        }
        all_ok = all_ok and arep.valid
    return {
        "artifact_name": artifact_name,
        "computed_sha256": computed_sha256,
        "size_bytes": len(payload),
        "verified": all_ok and bool(checks),
        "checks": checks,
    }
