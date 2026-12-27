"""AnvilGit domain package `ai_evals`: Deterministic AI code evaluation metrics and scoring suites."""

from .contracts import AiEvalsContract
from .exceptions import AiEvalsError
from .types import AiEvalsContext, AiEvalsRecord

SUBMODULES: tuple[str, ...] = ("scorers", "thresholds", "benchmarks", "regressions", "calibration", "evidence", "prompts", "reports")

__all__ = [
    "AiEvalsContext",
    "AiEvalsContract",
    "AiEvalsError",
    "AiEvalsRecord",
    "SUBMODULES",
]
