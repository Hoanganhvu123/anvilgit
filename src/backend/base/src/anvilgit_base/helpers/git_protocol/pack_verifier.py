"""Git packfile v2/v3 header/object/delta verifier, zlib bomb guard, and idx v2 parser."""

from __future__ import annotations

import hashlib
import struct
import zlib
from dataclasses import dataclass, field
from typing import Any

PACK_MAGIC = b"PACK"
IDX_V2_MAGIC = b"\xfftOc"
SUPPORTED_PACK_VERSIONS = (2, 3)

OBJ_COMMIT = 1
OBJ_TREE = 2
OBJ_BLOB = 3
OBJ_TAG = 4
OBJ_OFS_DELTA = 6
OBJ_REF_DELTA = 7

OBJECT_TYPE_NAMES: dict[int, str] = {
    OBJ_COMMIT: "commit",
    OBJ_TREE: "tree",
    OBJ_BLOB: "blob",
    OBJ_TAG: "tag",
    OBJ_OFS_DELTA: "ofs_delta",
    OBJ_REF_DELTA: "ref_delta",
}

HASH_SIZES = {"sha1": 20, "sha256": 32}


class PackFormatError(ValueError):
    """Raised when packfile or index binary framing violates Git protocol rules."""


class DecompressionGuardError(PackFormatError):
    """Raised when zlib expansion exceeds byte size or ratio safety limits."""


class DeltaFormatError(PackFormatError):
    """Raised when Git delta headers or copy/insert opcodes are corrupt or out of bounds."""


@dataclass(frozen=True)
class PackHeader:
    """Parsed 12-byte Git packfile header."""

    magic: bytes
    version: int
    object_count: int
    hash_algorithm: str
    digest_size: int


@dataclass(frozen=True)
class PackObjectEntry:
    """Verification summary for one object stored sequentially inside a packfile."""

    index: int
    offset: int
    end_offset: int
    obj_type: int
    type_name: str
    declared_size: int
    compressed_size: int
    decompressed_size: int
    compression_ratio: float
    crc32: int
    oid_hex: str | None = None
    delta_base_offset: int | None = None
    delta_base_oid: str | None = None
    error: str | None = None


@dataclass(frozen=True)
class DeltaInstruction:
    """Single decoded Git delta copy or insert instruction."""

    op: str
    offset: int
    size: int
    data: bytes = b""


@dataclass(frozen=True)
class PackCorruptionLocation:
    """Pinpoints the byte offset and object index of a packfile corruption."""

    object_index: int | None
    byte_offset: int
    code: str
    message: str


@dataclass(frozen=True)
class PackIntegrityReport:
    """Full result of verifying a Git packfile's header, objects, deltas, and checksum."""

    valid: bool
    version: int | None
    hash_algorithm: str
    declared_objects: int
    parsed_objects: int
    checksum_valid: bool
    expected_checksum: str | None
    actual_checksum: str | None
    type_counts: dict[str, int]
    total_compressed_bytes: int
    total_decompressed_bytes: int
    max_expansion_ratio: float
    entries: tuple[PackObjectEntry, ...] = field(default_factory=tuple)
    corruptions: tuple[PackCorruptionLocation, ...] = field(default_factory=tuple)


@dataclass(frozen=True)
class IdxEntry:
    """Single object lookup entry parsed from a Git pack index v2 (.idx) file."""

    oid_hex: str
    crc32: int
    offset: int


@dataclass(frozen=True)
class IdxV2Report:
    """Verification result for a Git pack index v2 file."""

    valid: bool
    version: int | None
    hash_algorithm: str
    object_count: int
    fanout_monotonic: bool
    oids_sorted: bool
    pack_checksum: str | None
    idx_checksum_valid: bool
    entries: tuple[IdxEntry, ...] = field(default_factory=tuple)
    errors: tuple[str, ...] = field(default_factory=tuple)


def _hash_bytes(data: bytes, hash_algorithm: str) -> bytes:
    """Compute raw SHA-1 or SHA-256 digest matching packfile hash format."""
    if hash_algorithm == "sha1":
        return hashlib.sha1(data).digest()
    if hash_algorithm == "sha256":
        return hashlib.sha256(data).digest()
    raise PackFormatError(f"Unsupported Git hash algorithm: {hash_algorithm!r}")


def _digest_size_for(hash_algorithm: str) -> int:
    """Return raw digest byte size (20 for SHA-1, 32 for SHA-256)."""
    if hash_algorithm not in HASH_SIZES:
        raise PackFormatError(f"Unsupported Git hash algorithm: {hash_algorithm!r}")
    return HASH_SIZES[hash_algorithm]


def parse_pack_header(data: bytes, *, hash_algorithm: str = "sha1") -> PackHeader:
    """Parse and validate the 12-byte PACK v2/v3 header."""
    digest_size = _digest_size_for(hash_algorithm)
    if len(data) < 12 + digest_size:
        raise PackFormatError(f"Packfile too short ({len(data)} bytes); minimum is {12 + digest_size}")
    magic = data[:4]
    if magic != PACK_MAGIC:
        raise PackFormatError(f"Invalid packfile magic {magic!r}; expected {PACK_MAGIC!r}")
    version, object_count = struct.unpack(">II", data[4:12])
    if version not in SUPPORTED_PACK_VERSIONS:
        raise PackFormatError(f"Unsupported packfile version {version}; expected {SUPPORTED_PACK_VERSIONS}")
    return PackHeader(
        magic=magic,
        version=version,
        object_count=object_count,
        hash_algorithm=hash_algorithm,
        digest_size=digest_size,
    )


def verify_pack_checksum(data: bytes, *, hash_algorithm: str = "sha1") -> tuple[bool, str, str]:
    """Verify trailing SHA-1 or SHA-256 packfile trailer checksum."""
    digest_size = _digest_size_for(hash_algorithm)
    if len(data) < 12 + digest_size:
        raise PackFormatError("Packfile shorter than header plus trailing checksum")
    body = data[:-digest_size]
    recorded = data[-digest_size:]
    computed = _hash_bytes(body, hash_algorithm)
    return computed == recorded, computed.hex(), recorded.hex()


def encode_pack_object_header(obj_type: int, size: int) -> bytes:
    """Encode Git variable-length pack object type and uncompressed size header."""
    if obj_type not in OBJECT_TYPE_NAMES:
        raise PackFormatError(f"Invalid Git object type code: {obj_type}")
    if size < 0:
        raise PackFormatError("Pack object size must be non-negative")
    first = ((obj_type & 0x07) << 4) | (size & 0x0F)
    size >>= 4
    out = bytearray()
    while size > 0:
        out.append(first | 0x80)
        first = size & 0x7F
        size >>= 7
    out.append(first)
    return bytes(out)


def decode_pack_object_header(data: bytes, offset: int) -> tuple[int, int, int]:
    """Decode Git variable-length object header returning (obj_type, size, next_offset)."""
    if offset < 0 or offset >= len(data):
        raise PackFormatError(f"Object header offset {offset} out of bounds")
    first = data[offset]
    obj_type = (first >> 4) & 0x07
    if obj_type not in OBJECT_TYPE_NAMES:
        raise PackFormatError(f"Reserved or invalid pack object type {obj_type} at offset {offset}")
    size = first & 0x0F
    shift = 4
    cursor = offset + 1
    byte = first
    while byte & 0x80:
        if cursor >= len(data):
            raise PackFormatError(f"Truncated varint object header at offset {cursor}")
        if shift > 63:
            raise PackFormatError(f"Object header size overflow at offset {offset}")
        byte = data[cursor]
        size |= (byte & 0x7F) << shift
        shift += 7
        cursor += 1
    return obj_type, size, cursor


def encode_ofs_delta_distance(distance: int) -> bytes:
    """Encode positive backward byte offset for an OFS_DELTA base object."""
    if distance <= 0:
        raise DeltaFormatError("OFS_DELTA backward distance must be positive")
    buf = [distance & 0x7F]
    distance >>= 7
    while distance > 0:
        distance -= 1
        buf.append((distance & 0x7F) | 0x80)
        distance >>= 7
    buf.reverse()
    return bytes(buf)


def decode_ofs_delta_distance(data: bytes, offset: int) -> tuple[int, int]:
    """Decode OFS_DELTA negative backward distance returning (distance, next_offset)."""
    if offset >= len(data):
        raise DeltaFormatError(f"Truncated OFS_DELTA offset at {offset}")
    byte = data[offset]
    distance = byte & 0x7F
    cursor = offset + 1
    while byte & 0x80:
        if cursor >= len(data):
            raise DeltaFormatError(f"Truncated OFS_DELTA continuation at {cursor}")
        byte = data[cursor]
        distance = ((distance + 1) << 7) | (byte & 0x7F)
        cursor += 1
        if distance > 0x7FFFFFFFFFFFFFFF:
            raise DeltaFormatError("OFS_DELTA offset overflow")
    if distance <= 0:
        raise DeltaFormatError("OFS_DELTA decoded distance must be positive")
    return distance, cursor


def decompress_bounded_zlib(
    data: bytes,
    offset: int,
    end_limit: int,
    *,
    max_output_bytes: int = 64 * 1024 * 1024,
    max_ratio: float = 200.0,
) -> tuple[bytes, int]:
    """Decompress a single zlib stream while guarding against decompression bombs and truncation."""
    if offset >= end_limit:
        raise PackFormatError(f"No zlib data remaining at offset {offset}")
    stream = data[offset:end_limit]
    decompressor = zlib.decompressobj()
    chunks: list[bytes] = []
    total_out = 0
    try:
        chunk = decompressor.decompress(stream, max_length=max_output_bytes + 1)
        chunks.append(chunk)
        total_out += len(chunk)
        while decompressor.unconsumed_tail and not decompressor.eof:
            if total_out > max_output_bytes:
                raise DecompressionGuardError(f"zlib output exceeded {max_output_bytes} byte limit at offset {offset}")
            remaining = max_output_bytes + 1 - total_out
            nxt = decompressor.decompress(decompressor.unconsumed_tail, max_length=remaining)
            chunks.append(nxt)
            total_out += len(nxt)
        tail = decompressor.flush()
        total_out += len(tail)
        chunks.append(tail)
    except zlib.error as exc:
        raise PackFormatError(f"Corrupt zlib stream at offset {offset}: {exc}") from exc
    if not decompressor.eof:
        raise PackFormatError(f"Truncated zlib stream at offset {offset}")
    if total_out > max_output_bytes:
        raise DecompressionGuardError(f"zlib output {total_out} exceeded max_output_bytes={max_output_bytes}")
    consumed = len(stream) - len(decompressor.unused_data)
    if consumed <= 0:
        raise PackFormatError(f"Zero-length zlib stream at offset {offset}")
    ratio = total_out / float(consumed)
    if total_out > 4096 and ratio > max_ratio:
        raise DecompressionGuardError(f"zlib expansion ratio {ratio:.1f}x exceeds max_ratio={max_ratio:.1f}x at offset {offset}")
    return b"".join(chunks), offset + consumed


def _read_delta_varint(delta: bytes, pos: int) -> tuple[int, int]:
    """Decode little-endian 7-bit varint used for Git delta source/target sizes."""
    value = 0
    shift = 0
    while True:
        if pos >= len(delta):
            raise DeltaFormatError("Truncated delta size varint")
        byte = delta[pos]
        value |= (byte & 0x7F) << shift
        pos += 1
        if not (byte & 0x80):
            return value, pos
        shift += 7
        if shift > 63:
            raise DeltaFormatError("Delta size varint overflow")


def parse_delta_instructions(delta: bytes) -> tuple[int, int, list[DeltaInstruction]]:
    """Parse Git delta header sizes and copy/insert instructions with strict bounds checks."""
    if len(delta) < 2:
        raise DeltaFormatError("Delta payload too short")
    source_size, pos = _read_delta_varint(delta, 0)
    target_size, pos = _read_delta_varint(delta, pos)
    instructions: list[DeltaInstruction] = []
    produced = 0
    while pos < len(delta):
        cmd = delta[pos]
        pos += 1
        if cmd & 0x80:
            copy_off = 0
            copy_sz = 0
            for bit in range(4):
                if cmd & (1 << bit):
                    if pos >= len(delta):
                        raise DeltaFormatError("Truncated delta copy offset byte")
                    copy_off |= delta[pos] << (bit * 8)
                    pos += 1
            for bit in range(3):
                if cmd & (1 << (4 + bit)):
                    if pos >= len(delta):
                        raise DeltaFormatError("Truncated delta copy size byte")
                    copy_sz |= delta[pos] << (bit * 8)
                    pos += 1
            if copy_sz == 0:
                copy_sz = 0x10000
            if copy_off + copy_sz > source_size:
                raise DeltaFormatError(f"Delta copy range [{copy_off}:{copy_off + copy_sz}] exceeds source_size={source_size}")
            instructions.append(DeltaInstruction("copy", copy_off, copy_sz))
            produced += copy_sz
        elif cmd > 0:
            if pos + cmd > len(delta):
                raise DeltaFormatError(f"Delta insert length {cmd} exceeds remaining payload")
            chunk = delta[pos : pos + cmd]
            pos += cmd
            instructions.append(DeltaInstruction("insert", 0, cmd, chunk))
            produced += cmd
        else:
            raise DeltaFormatError("Reserved zero opcode encountered in Git delta stream")
    if produced != target_size:
        raise DeltaFormatError(f"Delta reconstructed size {produced} does not match declared target_size={target_size}")
    return source_size, target_size, instructions


def apply_git_delta(base: bytes, delta: bytes, *, max_target_bytes: int = 64 * 1024 * 1024) -> bytes:
    """Apply a verified Git delta instruction stream onto base bytes."""
    source_size, target_size, instructions = parse_delta_instructions(delta)
    if len(base) != source_size:
        raise DeltaFormatError(f"Delta base size {len(base)} != expected {source_size}")
    if target_size > max_target_bytes:
        raise DeltaFormatError(f"Delta target size {target_size} exceeds limit {max_target_bytes}")
    out = bytearray()
    for inst in instructions:
        if inst.op == "copy":
            out.extend(base[inst.offset : inst.offset + inst.size])
        else:
            out.extend(inst.data)
    return bytes(out)


def compute_git_object_oid(obj_type_name: str, content: bytes, *, hash_algorithm: str = "sha1") -> str:
    """Compute canonical Git object ID hex string over '<type> <size>\\0<content>'."""
    header = f"{obj_type_name} {len(content)}\x00".encode("ascii")
    return _hash_bytes(header + content, hash_algorithm).hex()


def verify_packfile(
    data: bytes,
    *,
    hash_algorithm: str = "sha1",
    max_object_bytes: int = 64 * 1024 * 1024,
    max_ratio: float = 200.0,
    max_objects: int = 200_000,
) -> PackIntegrityReport:
    """Parse and verify a complete Git packfile, locating corruptions and expansion anomalies."""
    try:
        header = parse_pack_header(data, hash_algorithm=hash_algorithm)
    except PackFormatError as exc:
        return PackIntegrityReport(
            False, None, hash_algorithm, 0, 0, False, None, None, {}, 0, 0, 0.0, (),
            (PackCorruptionLocation(None, 0, "BAD_HEADER", str(exc)),),
        )
    if header.object_count > max_objects:
        return PackIntegrityReport(
            False, header.version, hash_algorithm, header.object_count, 0, False, None, None, {}, 0, 0, 0.0, (),
            (PackCorruptionLocation(None, 8, "TOO_MANY_OBJECTS", f"object_count {header.object_count} exceeds {max_objects}"),),
        )
    checksum_ok, expected_ck, actual_ck = verify_pack_checksum(data, hash_algorithm=hash_algorithm)
    corruptions: list[PackCorruptionLocation] = []
    if not checksum_ok:
        corruptions.append(PackCorruptionLocation(None, len(data) - header.digest_size, "CHECKSUM_MISMATCH", "Trailing pack checksum mismatch"))

    end_limit = len(data) - header.digest_size
    cursor = 12
    entries: list[PackObjectEntry] = []
    offset_to_payload: dict[int, tuple[int, bytes]] = {}
    oid_to_payload: dict[str, tuple[int, bytes]] = {}
    type_counts: dict[str, int] = {}
    total_comp = 0
    total_decomp = 0
    max_seen_ratio = 0.0

    for idx in range(header.object_count):
        start = cursor
        try:
            obj_type, declared_size, after_hdr = decode_pack_object_header(data, cursor)
        except PackFormatError as exc:
            corruptions.append(PackCorruptionLocation(idx, cursor, "BAD_OBJECT_HEADER", str(exc)))
            break
        type_name = OBJECT_TYPE_NAMES[obj_type]
        type_counts[type_name] = type_counts.get(type_name, 0) + 1
        delta_base_offset: int | None = None
        delta_base_oid: str | None = None
        stream_start = after_hdr
        entry_error: str | None = None

        if obj_type == OBJ_OFS_DELTA:
            try:
                distance, stream_start = decode_ofs_delta_distance(data, after_hdr)
            except DeltaFormatError as exc:
                corruptions.append(PackCorruptionLocation(idx, after_hdr, "BAD_OFS_DELTA", str(exc)))
                break
            delta_base_offset = start - distance
            if delta_base_offset < 12 or delta_base_offset not in offset_to_payload:
                entry_error = f"OFS_DELTA references unknown base offset {delta_base_offset}"
                corruptions.append(PackCorruptionLocation(idx, start, "MISSING_DELTA_BASE", entry_error))
        elif obj_type == OBJ_REF_DELTA:
            if after_hdr + header.digest_size > end_limit:
                corruptions.append(PackCorruptionLocation(idx, after_hdr, "TRUNCATED_REF_DELTA", "REF_DELTA base OID truncated"))
                break
            delta_base_oid = data[after_hdr : after_hdr + header.digest_size].hex()
            stream_start = after_hdr + header.digest_size

        try:
            decompressed, next_cursor = decompress_bounded_zlib(
                data,
                stream_start,
                end_limit,
                max_output_bytes=max_object_bytes,
                max_ratio=max_ratio,
            )
        except DecompressionGuardError as exc:
            corruptions.append(PackCorruptionLocation(idx, stream_start, "DECOMPRESSION_BOMB", str(exc)))
            break
        except PackFormatError as exc:
            corruptions.append(PackCorruptionLocation(idx, stream_start, "CORRUPT_ZLIB", str(exc)))
            break

        comp_size = next_cursor - stream_start
        decomp_size = len(decompressed)
        ratio = round(decomp_size / float(comp_size), 3) if comp_size else 0.0
        total_comp += comp_size
        total_decomp += decomp_size
        if ratio > max_seen_ratio:
            max_seen_ratio = ratio
        crc_val = zlib.crc32(data[start:next_cursor]) & 0xFFFFFFFF

        if decomp_size != declared_size:
            entry_error = f"Declared size {declared_size} != decompressed size {decomp_size}"
            corruptions.append(PackCorruptionLocation(idx, start, "SIZE_MISMATCH", entry_error))

        resolved_oid: str | None = None
        if obj_type in (OBJ_COMMIT, OBJ_TREE, OBJ_BLOB, OBJ_TAG):
            resolved_oid = compute_git_object_oid(type_name, decompressed, hash_algorithm=hash_algorithm)
            offset_to_payload[start] = (obj_type, decompressed)
            oid_to_payload[resolved_oid] = (obj_type, decompressed)
        elif obj_type == OBJ_OFS_DELTA and delta_base_offset in offset_to_payload:
            base_type, base_bytes = offset_to_payload[delta_base_offset]
            try:
                rebuilt = apply_git_delta(base_bytes, decompressed, max_target_bytes=max_object_bytes)
                resolved_oid = compute_git_object_oid(OBJECT_TYPE_NAMES[base_type], rebuilt, hash_algorithm=hash_algorithm)
                offset_to_payload[start] = (base_type, rebuilt)
                oid_to_payload[resolved_oid] = (base_type, rebuilt)
            except DeltaFormatError as exc:
                entry_error = str(exc)
                corruptions.append(PackCorruptionLocation(idx, start, "INVALID_DELTA", entry_error))
        elif obj_type == OBJ_REF_DELTA and delta_base_oid in oid_to_payload:
            base_type, base_bytes = oid_to_payload[delta_base_oid]
            try:
                rebuilt = apply_git_delta(base_bytes, decompressed, max_target_bytes=max_object_bytes)
                resolved_oid = compute_git_object_oid(OBJECT_TYPE_NAMES[base_type], rebuilt, hash_algorithm=hash_algorithm)
                offset_to_payload[start] = (base_type, rebuilt)
                oid_to_payload[resolved_oid] = (base_type, rebuilt)
            except DeltaFormatError as exc:
                entry_error = str(exc)
                corruptions.append(PackCorruptionLocation(idx, start, "INVALID_DELTA", entry_error))

        entries.append(
            PackObjectEntry(
                index=idx,
                offset=start,
                end_offset=next_cursor,
                obj_type=obj_type,
                type_name=type_name,
                declared_size=declared_size,
                compressed_size=comp_size,
                decompressed_size=decomp_size,
                compression_ratio=ratio,
                crc32=crc_val,
                oid_hex=resolved_oid,
                delta_base_offset=delta_base_offset,
                delta_base_oid=delta_base_oid,
                error=entry_error,
            )
        )
        cursor = next_cursor

    if not corruptions and cursor != end_limit:
        corruptions.append(PackCorruptionLocation(None, cursor, "TRAILING_GARBAGE", f"Found {end_limit - cursor} unexpected byte(s) before checksum"))
    if len(entries) != header.object_count and not any(c.code == "BAD_OBJECT_HEADER" for c in corruptions):
        corruptions.append(PackCorruptionLocation(len(entries), cursor, "OBJECT_COUNT_SHORT", f"Parsed {len(entries)} of {header.object_count} declared objects"))

    return PackIntegrityReport(
        valid=checksum_ok and not corruptions and len(entries) == header.object_count,
        version=header.version,
        hash_algorithm=hash_algorithm,
        declared_objects=header.object_count,
        parsed_objects=len(entries),
        checksum_valid=checksum_ok,
        expected_checksum=expected_ck,
        actual_checksum=actual_ck,
        type_counts=dict(sorted(type_counts.items())),
        total_compressed_bytes=total_comp,
        total_decompressed_bytes=total_decomp,
        max_expansion_ratio=max_seen_ratio,
        entries=tuple(entries),
        corruptions=tuple(corruptions),
    )


def parse_and_verify_idx_v2(
    data: bytes,
    *,
    hash_algorithm: str = "sha1",
    expected_pack_checksum: str | None = None,
) -> IdxV2Report:
    """Parse and verify a Git pack index v2 (.idx) fan-out table, OIDs, CRCs, offsets, and checksums."""
    digest_size = _digest_size_for(hash_algorithm)
    min_size = 8 + 256 * 4 + digest_size * 2
    if len(data) < min_size:
        return IdxV2Report(False, None, hash_algorithm, 0, False, False, None, False, (), (f"idx v2 too short ({len(data)} bytes)",))
    if data[:4] != IDX_V2_MAGIC:
        return IdxV2Report(False, None, hash_algorithm, 0, False, False, None, False, (), ("Invalid idx v2 magic header",))
    (version,) = struct.unpack(">I", data[4:8])
    if version != 2:
        return IdxV2Report(False, version, hash_algorithm, 0, False, False, None, False, (), (f"Unsupported idx version {version}",))

    errors: list[str] = []
    fanout = struct.unpack(">256I", data[8 : 8 + 1024])
    fanout_monotonic = all(fanout[i] <= fanout[i + 1] for i in range(255))
    if not fanout_monotonic:
        errors.append("Fan-out table is not monotonically non-decreasing")
    obj_count = fanout[255]

    pos = 8 + 1024
    oids_end = pos + obj_count * digest_size
    crcs_end = oids_end + obj_count * 4
    offs_end = crcs_end + obj_count * 4
    if offs_end + digest_size * 2 > len(data):
        return IdxV2Report(False, 2, hash_algorithm, obj_count, fanout_monotonic, False, None, False, (), tuple(errors + ["Truncated idx v2 tables"]))

    raw_oids = [data[pos + i * digest_size : pos + (i + 1) * digest_size] for i in range(obj_count)]
    oids_sorted = all(raw_oids[i] < raw_oids[i + 1] for i in range(max(0, obj_count - 1)))
    if not oids_sorted:
        errors.append("OID table is not strictly sorted ascending")
    for bucket in range(256):
        lo = fanout[bucket - 1] if bucket > 0 else 0
        hi = fanout[bucket]
        for idx in range(lo, min(hi, obj_count)):
            if raw_oids[idx][0] != bucket:
                errors.append(f"OID index {idx} first byte 0x{raw_oids[idx][0]:02x} mismatches fan-out bucket 0x{bucket:02x}")
                break

    crcs = struct.unpack(f">{obj_count}I", data[oids_end:crcs_end]) if obj_count else ()
    offs32 = struct.unpack(f">{obj_count}I", data[crcs_end:offs_end]) if obj_count else ()
    large_table_end = len(data) - digest_size * 2
    large_bytes = data[offs_end:large_table_end]
    if len(large_bytes) % 8 != 0:
        errors.append("64-bit large-offset table length is not a multiple of 8 bytes")
    large_count = len(large_bytes) // 8
    large_offs = struct.unpack(f">{large_count}Q", large_bytes[: large_count * 8]) if large_count else ()

    entries: list[IdxEntry] = []
    for i in range(obj_count):
        raw_off = offs32[i]
        if raw_off & 0x80000000:
            lidx = raw_off & 0x7FFFFFFF
            if lidx >= len(large_offs):
                errors.append(f"Entry {i} large offset index {lidx} out of bounds")
                resolved_off = -1
            else:
                resolved_off = large_offs[lidx]
        else:
            resolved_off = raw_off
        entries.append(IdxEntry(oid_hex=raw_oids[i].hex(), crc32=crcs[i], offset=resolved_off))

    pack_checksum = data[large_table_end : large_table_end + digest_size].hex()
    recorded_idx_ck = data[large_table_end + digest_size :]
    computed_idx_ck = _hash_bytes(data[:-digest_size], hash_algorithm)
    idx_ck_ok = recorded_idx_ck == computed_idx_ck
    if not idx_ck_ok:
        errors.append("Index trailing checksum mismatch")
    if expected_pack_checksum and pack_checksum != expected_pack_checksum.lower():
        errors.append("Index embedded pack checksum does not match expected packfile checksum")

    return IdxV2Report(
        valid=not errors,
        version=2,
        hash_algorithm=hash_algorithm,
        object_count=obj_count,
        fanout_monotonic=fanout_monotonic,
        oids_sorted=oids_sorted,
        pack_checksum=pack_checksum,
        idx_checksum_valid=idx_ck_ok,
        entries=tuple(entries),
        errors=tuple(errors),
    )


def build_packfile(
    objects: list[tuple[int, bytes, dict[str, Any] | None]],
    *,
    version: int = 2,
    hash_algorithm: str = "sha1",
) -> bytes:
    """Build a valid Git packfile v2/v3 byte stream for testing, fixtures, and round-trip checks."""
    if version not in SUPPORTED_PACK_VERSIONS:
        raise PackFormatError(f"Unsupported pack version: {version}")
    _digest_size_for(hash_algorithm)
    buf = bytearray()
    buf.extend(PACK_MAGIC)
    buf.extend(struct.pack(">II", version, len(objects)))
    for obj_type, payload, meta in objects:
        buf.extend(encode_pack_object_header(obj_type, len(payload)))
        if obj_type == OBJ_OFS_DELTA:
            dist = int((meta or {})["distance"])
            buf.extend(encode_ofs_delta_distance(dist))
        elif obj_type == OBJ_REF_DELTA:
            base_oid = str((meta or {})["base_oid"])
            buf.extend(bytes.fromhex(base_oid))
        buf.extend(zlib.compress(payload))
    checksum = _hash_bytes(bytes(buf), hash_algorithm)
    buf.extend(checksum)
    return bytes(buf)


def build_idx_v2(
    entries: list[tuple[str, int, int]],
    pack_checksum_hex: str,
    *,
    hash_algorithm: str = "sha1",
) -> bytes:
    """Build a valid Git pack index v2 (.idx) stream from (oid_hex, crc32, offset) tuples."""
    digest_size = _digest_size_for(hash_algorithm)
    sorted_entries = sorted(entries, key=lambda item: bytes.fromhex(item[0]))
    fanout = [0] * 256
    oid_bytes_list: list[bytes] = []
    crc_list: list[int] = []
    off32_list: list[int] = []
    large_offs: list[int] = []
    for oid_hex, crc_val, offset in sorted_entries:
        raw_oid = bytes.fromhex(oid_hex)
        if len(raw_oid) != digest_size:
            raise PackFormatError(f"OID length {len(raw_oid)} != expected {digest_size}")
        oid_bytes_list.append(raw_oid)
        crc_list.append(crc_val & 0xFFFFFFFF)
        if offset >= 0x80000000:
            off32_list.append(0x80000000 | len(large_offs))
            large_offs.append(offset)
        else:
            off32_list.append(offset)
        for bucket in range(raw_oid[0], 256):
            fanout[bucket] += 1

    buf = bytearray()
    buf.extend(IDX_V2_MAGIC)
    buf.extend(struct.pack(">I", 2))
    buf.extend(struct.pack(">256I", *fanout))
    for raw_oid in oid_bytes_list:
        buf.extend(raw_oid)
    if crc_list:
        buf.extend(struct.pack(f">{len(crc_list)}I", *crc_list))
        buf.extend(struct.pack(f">{len(off32_list)}I", *off32_list))
    if large_offs:
        buf.extend(struct.pack(f">{len(large_offs)}Q", *large_offs))
    pack_ck_bytes = bytes.fromhex(pack_checksum_hex)
    if len(pack_ck_bytes) != digest_size:
        raise PackFormatError("pack_checksum_hex size mismatch")
    buf.extend(pack_ck_bytes)
    buf.extend(_hash_bytes(bytes(buf), hash_algorithm))
    return bytes(buf)
