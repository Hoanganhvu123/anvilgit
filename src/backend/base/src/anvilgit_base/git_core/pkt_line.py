"""Git wire protocol v1/v2 pkt-line codec, sideband demuxer, capability negotiator, and packfile validator."""

from __future__ import annotations

import hashlib
import struct
import zlib
from dataclasses import dataclass, field
from typing import Iterator

FLUSH_PKT = b"0000"
DELIM_PKT = b"0001"
RESPONSE_END_PKT = b"0002"
MAX_PKT_DATA_LEN = 65516
MAX_PKT_TOTAL_LEN = 65520

SIDEBAND_DATA = 1
SIDEBAND_PROGRESS = 2
SIDEBAND_ERROR = 3

PACK_SIGNATURE = b"PACK"
PACK_OBJ_COMMIT = 1
PACK_OBJ_TREE = 2
PACK_OBJ_BLOB = 3
PACK_OBJ_TAG = 4
PACK_OBJ_OFS_DELTA = 6
PACK_OBJ_REF_DELTA = 7

DEFAULT_UPLOAD_CAPABILITIES = (
    "multi_ack",
    "multi_ack_detailed",
    "side-band-64k",
    "ofs-delta",
    "shallow",
    "deepen-since",
    "allow-tip-sha1-in-want",
    "allow-reachable-sha1-in-want",
    "agent=anvilgit/1.0.0",
)

DEFAULT_RECEIVE_CAPABILITIES = (
    "report-status",
    "report-status-v2",
    "delete-refs",
    "side-band-64k",
    "ofs-delta",
    "atomic",
    "push-options",
    "agent=anvilgit/1.0.0",
)


class PktLineError(ValueError):
    """Raised when encountering invalid pkt-line framing or lengths."""


class PackfileError(ValueError):
    """Raised when packfile header, varint, or trailer checksum fails validation."""


class NegotiationError(ValueError):
    """Raised when Git protocol v1/v2 negotiation payloads are malformed."""


@dataclass(frozen=True)
class PktPacket:
    kind: str
    payload: bytes = b""

    @property
    def is_flush(self) -> bool:
        return self.kind == "flush"

    @property
    def is_delim(self) -> bool:
        return self.kind == "delim"

    @property
    def is_response_end(self) -> bool:
        return self.kind == "response_end"

    @property
    def text(self) -> str:
        return self.payload.decode("utf-8", errors="replace")


@dataclass(frozen=True)
class SidebandFrame:
    channel: int
    data: bytes


@dataclass
class SidebandStream:
    pack_bytes: bytearray = field(default_factory=bytearray)
    progress_lines: list[str] = field(default_factory=list)
    error_lines: list[str] = field(default_factory=list)

    @property
    def has_errors(self) -> bool:
        return bool(self.error_lines)

    def summary(self) -> dict[str, int | bool]:
        return {
            "pack_size": len(self.pack_bytes),
            "progress_count": len(self.progress_lines),
            "error_count": len(self.error_lines),
            "has_errors": self.has_errors,
            "pack_crc32": zlib.crc32(self.pack_bytes) & 0xFFFFFFFF,
        }


@dataclass(frozen=True)
class RefAdvertisement:
    service: str
    refs: dict[str, str]
    capabilities: tuple[str, ...]
    symrefs: dict[str, str] = field(default_factory=dict)
    peeled: dict[str, str] = field(default_factory=dict)


@dataclass(frozen=True)
class PushCommand:
    old_oid: str
    new_oid: str
    ref_name: str

    @property
    def is_create(self) -> bool:
        return set(self.old_oid) == {"0"} and set(self.new_oid) != {"0"}

    @property
    def is_delete(self) -> bool:
        return set(self.new_oid) == {"0"} and set(self.old_oid) != {"0"}

    @property
    def is_update(self) -> bool:
        return not self.is_create and not self.is_delete


@dataclass(frozen=True)
class UpdateRequest:
    commands: tuple[PushCommand, ...]
    capabilities: tuple[str, ...]
    push_options: tuple[str, ...] = ()
    pack_offset: int = 0


@dataclass(frozen=True)
class ProtocolV2Request:
    command: str
    agent: str | None
    capabilities: tuple[str, ...]
    args: tuple[str, ...]


@dataclass(frozen=True)
class WantHaveRequest:
    wants: tuple[str, ...]
    haves: tuple[str, ...]
    capabilities: tuple[str, ...]
    depth: int | None = None
    done: bool = False


@dataclass(frozen=True)
class PackHeader:
    signature: bytes
    version: int
    object_count: int


@dataclass(frozen=True)
class PackObjectHeader:
    obj_type: int
    uncompressed_size: int
    bytes_consumed: int


def encode_pkt_flush() -> bytes:
    return FLUSH_PKT


def encode_pkt_delim() -> bytes:
    return DELIM_PKT


def encode_pkt_response_end() -> bytes:
    return RESPONSE_END_PKT


def encode_pkt_line(payload: bytes) -> bytes:
    total = len(payload) + 4
    if total > MAX_PKT_TOTAL_LEN:
        raise PktLineError(f"Packet payload too large: {len(payload)} > {MAX_PKT_DATA_LEN}")
    return f"{total:04x}".encode("ascii") + payload


def encode_pkt_str(text: str, *, append_newline: bool = True) -> bytes:
    body = text + ("\n" if append_newline and not text.endswith("\n") else "")
    return encode_pkt_line(body.encode("utf-8"))


def encode_pkt_stream(lines: list[bytes], *, terminate_flush: bool = True) -> bytes:
    parts = [encode_pkt_line(item) for item in lines]
    if terminate_flush:
        parts.append(FLUSH_PKT)
    return b"".join(parts)


def decode_pkt_line(buf: bytes, offset: int = 0) -> tuple[PktPacket, int]:
    if offset + 4 > len(buf):
        raise PktLineError(f"Truncated pkt-line length prefix at offset {offset}")
    prefix = buf[offset : offset + 4]
    if prefix == FLUSH_PKT:
        return PktPacket(kind="flush"), offset + 4
    if prefix == DELIM_PKT:
        return PktPacket(kind="delim"), offset + 4
    if prefix == RESPONSE_END_PKT:
        return PktPacket(kind="response_end"), offset + 4
    if prefix == b"0003":
        raise PktLineError("Reserved pkt-line length 0003 is invalid")
    try:
        total = int(prefix.decode("ascii"), 16)
    except (UnicodeDecodeError, ValueError) as exc:
        raise PktLineError(f"Invalid hex pkt-line prefix: {prefix!r}") from exc
    if total < 4 or total > MAX_PKT_TOTAL_LEN:
        raise PktLineError(f"Out-of-range pkt-line length: {total}")
    end = offset + total
    if end > len(buf):
        raise PktLineError(f"Truncated pkt-line body: need {total} bytes at offset {offset}")
    return PktPacket(kind="data", payload=buf[offset + 4 : end]), end


def iter_pkt_lines(buf: bytes, *, start: int = 0, stop_on_flush: bool = False) -> Iterator[tuple[PktPacket, int]]:
    pos = start
    length = len(buf)
    while pos < length:
        pkt, next_pos = decode_pkt_line(buf, pos)
        yield pkt, next_pos
        pos = next_pos
        if stop_on_flush and pkt.is_flush:
            break


def parse_pkt_stream(buf: bytes, *, stop_on_flush: bool = False) -> list[PktPacket]:
    return [pkt for pkt, _ in iter_pkt_lines(buf, stop_on_flush=stop_on_flush)]


def encode_sideband(channel: int, data: bytes) -> bytes:
    if channel not in (SIDEBAND_DATA, SIDEBAND_PROGRESS, SIDEBAND_ERROR):
        raise PktLineError(f"Invalid sideband channel: {channel}")
    chunk_limit = MAX_PKT_DATA_LEN - 1
    out: list[bytes] = []
    if not data:
        return encode_pkt_line(bytes([channel]))
    for idx in range(0, len(data), chunk_limit):
        out.append(encode_pkt_line(bytes([channel]) + data[idx : idx + chunk_limit]))
    return b"".join(out)


def demux_sideband(buf: bytes) -> SidebandStream:
    stream = SidebandStream()
    for pkt in parse_pkt_stream(buf):
        if pkt.is_flush or pkt.is_delim or pkt.is_response_end:
            continue
        if not pkt.payload:
            raise PktLineError("Empty sideband data packet")
        channel = pkt.payload[0]
        body = pkt.payload[1:]
        if channel == SIDEBAND_DATA:
            stream.pack_bytes.extend(body)
        elif channel == SIDEBAND_PROGRESS:
            stream.progress_lines.append(body.decode("utf-8", errors="replace"))
        elif channel == SIDEBAND_ERROR:
            stream.error_lines.append(body.decode("utf-8", errors="replace"))
        else:
            raise PktLineError(f"Unknown sideband channel byte: {channel}")
    return stream


def _extract_symrefs(capabilities: list[str]) -> dict[str, str]:
    symrefs: dict[str, str] = {}
    for cap in capabilities:
        if cap.startswith("symref=") and ":" in cap[7:]:
            src, dst = cap[7:].split(":", 1)
            symrefs[src] = dst
    return symrefs


def format_v1_ref_advertisement(
    service: str,
    refs: dict[str, str],
    *,
    capabilities: tuple[str, ...] | None = None,
    symref_head: str | None = None,
) -> bytes:
    if service not in ("git-upload-pack", "git-receive-pack"):
        raise NegotiationError(f"Unsupported Smart HTTP service: {service!r}")
    base_caps = list(capabilities or (DEFAULT_UPLOAD_CAPABILITIES if service == "git-upload-pack" else DEFAULT_RECEIVE_CAPABILITIES))
    if symref_head:
        base_caps.insert(0, f"symref=HEAD:{symref_head}")
    cap_blob = " ".join(base_caps)
    lines = [encode_pkt_str(f"# service={service}"), FLUSH_PKT]
    ordered = sorted(refs.items())
    if not ordered:
        lines.append(encode_pkt_line(f"{'0' * 40} capabilities^{{}}\x00{cap_blob}\n".encode("utf-8")))
    else:
        first_ref, first_oid = ordered[0]
        lines.append(encode_pkt_line(f"{first_oid} {first_ref}\x00{cap_blob}\n".encode("utf-8")))
        for ref_name, oid in ordered[1:]:
            lines.append(encode_pkt_str(f"{oid} {ref_name}"))
    lines.append(FLUSH_PKT)
    return b"".join(lines)


def parse_v1_ref_advertisement(payload: bytes) -> RefAdvertisement:
    service = ""
    refs: dict[str, str] = {}
    peeled: dict[str, str] = {}
    caps: list[str] = []
    first_ref_seen = False
    for pkt in parse_pkt_stream(payload):
        if pkt.is_flush or pkt.is_delim or pkt.is_response_end:
            continue
        raw = pkt.payload
        if raw.startswith(b"# service="):
            service = raw.decode("utf-8", errors="replace")[len("# service=") :].strip()
            continue
        if b"\x00" in raw and not first_ref_seen:
            head_part, cap_part = raw.split(b"\x00", 1)
            caps = [tok for tok in cap_part.decode("utf-8", errors="replace").strip().split(" ") if tok]
            line = head_part.decode("utf-8", errors="replace").strip()
            first_ref_seen = True
        else:
            line = raw.decode("utf-8", errors="replace").strip()
            first_ref_seen = True
        if not line or " " not in line:
            continue
        oid, ref_name = line.split(" ", 1)
        if ref_name == "capabilities^{}":
            continue
        if ref_name.endswith("^{}"):
            peeled[ref_name[:-3]] = oid.lower()
        else:
            refs[ref_name] = oid.lower()
    return RefAdvertisement(
        service=service,
        refs=refs,
        capabilities=tuple(caps),
        symrefs=_extract_symrefs(caps),
        peeled=peeled,
    )


def negotiate_capabilities(client_caps: list[str] | tuple[str, ...], server_caps: list[str] | tuple[str, ...]) -> list[str]:
    server_keys = {cap.split("=", 1)[0]: cap for cap in server_caps}
    agreed: list[str] = []
    seen: set[str] = set()
    for cap in client_caps:
        key = cap.split("=", 1)[0]
        if key in server_keys and key not in seen:
            agreed.append(cap if "=" in cap and key == "agent" else server_keys[key])
            seen.add(key)
    return agreed


def format_v2_capability_advertisement(
    *,
    agent: str = "anvilgit/1.0.0",
    object_format: str = "sha1",
) -> bytes:
    entries = [
        encode_pkt_str("version 2"),
        encode_pkt_str(f"agent={agent}"),
        encode_pkt_str("ls-refs=unborn"),
        encode_pkt_str("fetch=shallow wait-for-done filter"),
        encode_pkt_str(f"object-format={object_format}"),
        encode_pkt_str("server-option"),
        FLUSH_PKT,
    ]
    return b"".join(entries)


def parse_v2_command_request(payload: bytes) -> ProtocolV2Request:
    command = ""
    agent: str | None = None
    caps: list[str] = []
    args: list[str] = []
    in_args = False
    for pkt in parse_pkt_stream(payload):
        if pkt.is_delim:
            in_args = True
            continue
        if pkt.is_flush:
            break
        line = pkt.text.rstrip("\n")
        if in_args:
            args.append(line)
        elif line.startswith("command="):
            command = line[8:].strip()
        elif line.startswith("agent="):
            agent = line[6:].strip()
        else:
            caps.append(line)
    if not command:
        raise NegotiationError("Protocol v2 request missing command= packet")
    return ProtocolV2Request(command=command, agent=agent, capabilities=tuple(caps), args=tuple(args))


def parse_receive_pack_commands(payload: bytes) -> UpdateRequest:
    commands: list[PushCommand] = []
    caps: list[str] = []
    push_options: list[str] = []
    pack_offset = len(payload)
    stage = "commands"
    first_seen = False
    for pkt, next_pos in iter_pkt_lines(payload):
        if pkt.is_flush:
            if stage == "commands":
                if "push-options" in caps:
                    stage = "options"
                    pack_offset = next_pos
                    continue
                pack_offset = next_pos
                break
            pack_offset = next_pos
            break
        raw = pkt.payload
        if stage == "options":
            push_options.append(raw.decode("utf-8", errors="replace").rstrip("\n"))
            pack_offset = next_pos
            continue
        if b"\x00" in raw and not first_seen:
            cmd_bytes, cap_bytes = raw.split(b"\x00", 1)
            caps = [tok for tok in cap_bytes.decode("utf-8", errors="replace").strip().split(" ") if tok]
            text = cmd_bytes.decode("utf-8", errors="replace").strip()
            first_seen = True
        else:
            text = raw.decode("utf-8", errors="replace").strip()
            first_seen = True
        parts = text.split(" ")
        if len(parts) != 3:
            raise NegotiationError(f"Malformed receive-pack command: {text!r}")
        commands.append(PushCommand(old_oid=parts[0].lower(), new_oid=parts[1].lower(), ref_name=parts[2]))
        pack_offset = next_pos
    return UpdateRequest(
        commands=tuple(commands),
        capabilities=tuple(caps),
        push_options=tuple(push_options),
        pack_offset=pack_offset,
    )


def format_report_status(
    unpack_status: str = "ok",
    ref_results: dict[str, str | None] | None = None,
) -> bytes:
    lines = [encode_pkt_str(f"unpack {unpack_status}")]
    for ref_name, err_msg in sorted((ref_results or {}).items()):
        if err_msg is None:
            lines.append(encode_pkt_str(f"ok {ref_name}"))
        else:
            clean_err = err_msg.replace("\n", " ").strip()
            lines.append(encode_pkt_str(f"ng {ref_name} {clean_err}"))
    lines.append(FLUSH_PKT)
    return b"".join(lines)


def build_want_have_request(
    wants: list[str],
    haves: list[str] | None = None,
    *,
    capabilities: list[str] | None = None,
    depth: int | None = None,
    done: bool = True,
) -> bytes:
    if not wants:
        raise NegotiationError("want-have request requires at least one want OID")
    chunks: list[bytes] = []
    cap_suffix = (" " + " ".join(capabilities)) if capabilities else ""
    chunks.append(encode_pkt_str(f"want {wants[0]}{cap_suffix}"))
    for oid in wants[1:]:
        chunks.append(encode_pkt_str(f"want {oid}"))
    if depth is not None and depth > 0:
        chunks.append(encode_pkt_str(f"deepen {depth}"))
    chunks.append(FLUSH_PKT)
    for oid in haves or []:
        chunks.append(encode_pkt_str(f"have {oid}"))
    if done:
        chunks.append(encode_pkt_str("done"))
    else:
        chunks.append(FLUSH_PKT)
    return b"".join(chunks)


def parse_want_have_request(payload: bytes) -> WantHaveRequest:
    wants: list[str] = []
    haves: list[str] = []
    caps: list[str] = []
    depth: int | None = None
    done = False
    for pkt in parse_pkt_stream(payload):
        if pkt.is_flush or pkt.is_delim or pkt.is_response_end:
            continue
        line = pkt.text.strip()
        if line.startswith("want "):
            tokens = line.split(" ")
            wants.append(tokens[1].lower())
            if len(tokens) > 2 and not caps:
                caps = tokens[2:]
        elif line.startswith("have "):
            haves.append(line.split(" ", 1)[1].lower())
        elif line.startswith("deepen "):
            depth = int(line.split(" ", 1)[1])
        elif line == "done":
            done = True
    return WantHaveRequest(wants=tuple(wants), haves=tuple(haves), capabilities=tuple(caps), depth=depth, done=done)


def parse_pack_header(pack_data: bytes) -> PackHeader:
    if len(pack_data) < 12:
        raise PackfileError(f"Packfile too short for header: {len(pack_data)} bytes")
    sig, version, count = struct.unpack(">4sII", pack_data[:12])
    if sig != PACK_SIGNATURE:
        raise PackfileError(f"Invalid pack signature: {sig!r}")
    if version not in (2, 3):
        raise PackfileError(f"Unsupported pack version: {version}")
    return PackHeader(signature=sig, version=version, object_count=count)


def encode_pack_object_header(obj_type: int, size: int) -> bytes:
    if obj_type not in (1, 2, 3, 4, 6, 7):
        raise PackfileError(f"Invalid pack object type code: {obj_type}")
    if size < 0:
        raise PackfileError(f"Negative pack object size: {size}")
    first = (obj_type << 4) | (size & 0x0F)
    remaining = size >> 4
    out = bytearray()
    while remaining > 0:
        out.append(first | 0x80)
        first = remaining & 0x7F
        remaining >>= 7
    out.append(first)
    return bytes(out)


def decode_pack_object_header(pack_data: bytes, offset: int) -> PackObjectHeader:
    if offset >= len(pack_data):
        raise PackfileError(f"Offset {offset} past end of packfile")
    first = pack_data[offset]
    obj_type = (first >> 4) & 0x07
    size = first & 0x0F
    shift = 4
    pos = offset + 1
    byte = first
    while byte & 0x80:
        if pos >= len(pack_data):
            raise PackfileError("Truncated varint in pack object header")
        byte = pack_data[pos]
        size |= (byte & 0x7F) << shift
        shift += 7
        pos += 1
        if shift > 63:
            raise PackfileError("Pack object size varint overflow")
    if obj_type not in (1, 2, 3, 4, 6, 7):
        raise PackfileError(f"Invalid pack object type {obj_type} at offset {offset}")
    return PackObjectHeader(obj_type=obj_type, uncompressed_size=size, bytes_consumed=pos - offset)


def verify_pack_trailer(pack_data: bytes, *, object_format: str = "sha1") -> tuple[bool, str, str]:
    trailer_len = 32 if object_format == "sha256" else 20
    if len(pack_data) < 12 + trailer_len:
        raise PackfileError("Packfile shorter than header plus trailer")
    body = pack_data[:-trailer_len]
    embedded = pack_data[-trailer_len:].hex()
    if object_format == "sha256":
        computed = hashlib.sha256(body).hexdigest()
    else:
        computed = hashlib.sha1(body, usedforsecurity=False).hexdigest()
    return computed == embedded, computed, embedded


def build_minimal_pack(objects: list[tuple[int, bytes]], *, object_format: str = "sha1") -> bytes:
    header = struct.pack(">4sII", PACK_SIGNATURE, 2, len(objects))
    chunks = [header]
    for obj_type, raw in objects:
        chunks.append(encode_pack_object_header(obj_type, len(raw)))
        chunks.append(zlib.compress(raw))
    body = b"".join(chunks)
    if object_format == "sha256":
        trailer = hashlib.sha256(body).digest()
    else:
        trailer = hashlib.sha1(body, usedforsecurity=False).digest()
    return body + trailer
