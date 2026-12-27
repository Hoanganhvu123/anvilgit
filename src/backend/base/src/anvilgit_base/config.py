"""Typed runtime configuration for AnvilGit v3.0.0."""

from __future__ import annotations

import os
import secrets
from functools import lru_cache
from pathlib import Path
from typing import Annotated

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

DEFAULT_GIT_HTTP_BACKEND = "C:/Program Files/Git/mingw64/libexec/git-core/git-http-backend.exe"


def _default_repo_root() -> Path:
    return Path(__file__).resolve().parents[5]


def _default_ephemeral_key() -> str:
    return os.getenv("ANVILGIT_JWT_SECRET") or secrets.token_urlsafe(48)


class Settings(BaseSettings):
    """Application settings loaded from environment variables and .env."""

    model_config = SettingsConfigDict(
        env_prefix="ANVILGIT_",
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
    )

    app_name: str = "AnvilGit"
    app_version: str = "3.0.0"
    env: str = "development"
    host: str = "127.0.0.1"
    port: int = 8930
    debug: bool = False
    log_level: str = "INFO"

    database_url: str = "sqlite:///./anvilgit.db"
    git_storage_dir: str = "./data/git_repos"
    worktree_base_dir: str = "./data/worktrees"
    git_http_backend: str = DEFAULT_GIT_HTTP_BACKEND
    git_binary: str = "git"

    max_stack_depth: int = 5
    max_blob_bytes: int = 25 * 1024 * 1024
    max_pack_bytes: int = 256 * 1024 * 1024
    default_branch: str = "main"
    worktree_lease_seconds: int = 3600

    jwt_secret: str = Field(default_factory=_default_ephemeral_key)
    jwt_algorithm: str = "HS256"
    jwt_issuer: str = "anvilgit"
    jwt_audience: str = "anvilgit-api"
    jwt_expire_minutes: int = 60

    api_key_prefix: str = "ag_live_"
    pbkdf2_iterations: int = 120_000
    seed_on_startup: bool = False

    cors_origins: Annotated[list[str], NoDecode] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:8930",
            "http://127.0.0.1:8930",
        ]
    )

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _parse_cors_origins(cls, value: object) -> list[str]:
        if isinstance(value, str):
            items = [item.strip() for item in value.split(",") if item.strip()]
            return items or ["http://localhost:5173"]
        if isinstance(value, (list, tuple)):
            return [str(item).strip() for item in value if str(item).strip()]
        return ["http://localhost:5173"]

    @field_validator("max_stack_depth")
    @classmethod
    def _clamp_stack_depth(cls, value: int) -> int:
        if value < 1 or value > 5:
            raise ValueError("max_stack_depth must be between 1 and 5")
        return value

    def resolved_git_storage_dir(self) -> Path:
        path = Path(self.git_storage_dir)
        if not path.is_absolute():
            path = Path.cwd() / path
        return path.resolve()

    def resolved_worktree_base_dir(self) -> Path:
        path = Path(self.worktree_base_dir)
        if not path.is_absolute():
            path = Path.cwd() / path
        return path.resolve()

    def resolved_git_http_backend(self) -> Path:
        return Path(self.git_http_backend)

    def cors_origin_set(self) -> set[str]:
        return {origin.rstrip("/") for origin in self.cors_origins}


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return cached singleton Settings instance."""
    return Settings()


def reset_settings_cache() -> None:
    """Clear settings cache (used by tests when env changes)."""
    get_settings.cache_clear()
