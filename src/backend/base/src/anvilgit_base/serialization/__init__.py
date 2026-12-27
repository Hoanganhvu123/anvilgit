"""AnvilGit domain package `serialization`: Deterministic canonical JSON, CBOR-lite, and hash payload encoders."""

from .contracts import SerializationContract
from .exceptions import SerializationError
from .types import SerializationContext, SerializationRecord

SUBMODULES: tuple[str, ...] = ("canonical", "datetime", "decimal", "enums", "hashes", "redaction", "diffs", "compat")

__all__ = [
    "SerializationContext",
    "SerializationContract",
    "SerializationError",
    "SerializationRecord",
    "SUBMODULES",
]
