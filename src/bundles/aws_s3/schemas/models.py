"""Data models for AWS S3 bundle messages."""

from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(slots=True)
class AwsS3EventEnvelope:
    """Normalized event envelope emitted by `aws_s3`."""

    event_id: str
    event_type: str
    org: str = "anvil-labs"
    repo: str = "core-forge"
    data: dict[str, object] = field(default_factory=dict)


@dataclass(slots=True)
class AwsS3SyncResult:
    """Summary returned after a AWS S3 sync operation."""

    bundle: str = "aws_s3"
    ok: bool = True
    items_processed: int = 0
    errors: list[str] = field(default_factory=list)
