"""AnvilGit domain package `branch_protection`: Ref protection rules, fast-forward policies, and push guards."""

from .contracts import BranchProtectionContract
from .exceptions import BranchProtectionError
from .types import BranchProtectionContext, BranchProtectionRecord

SUBMODULES: tuple[str, ...] = ("patterns", "bypass", "signatures", "status_req", "depth_cap", "reviews", "locks", "audits")

__all__ = [
    "BranchProtectionContext",
    "BranchProtectionContract",
    "BranchProtectionError",
    "BranchProtectionRecord",
    "SUBMODULES",
]
