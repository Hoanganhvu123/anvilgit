"""Worktrees service package: Isolated parallel AI agent worktree pool with stale lease reclamation."""

from .base import WorktreesBase
from .factory import create_worktrees_service
from .service import WorktreesService
from .settings import WorktreesSettings
from .types import WorktreesSnapshot, WorktreesState

__all__ = [
    "WorktreesBase",
    "WorktreesService",
    "WorktreesSettings",
    "WorktreesSnapshot",
    "WorktreesState",
    "create_worktrees_service",
]
