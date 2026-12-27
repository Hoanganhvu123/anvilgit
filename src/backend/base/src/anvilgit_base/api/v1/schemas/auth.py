"""Pydantic v2 schemas for identity, authentication, organizations, API keys, and RBAC."""

from __future__ import annotations

import re
from datetime import datetime
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

from anvilgit_base.db.models import DOMAIN_STATUS_ENUMS


class RoleName(str, Enum):
    """Canonical RBAC role names synced with db/models.py:DOMAIN_STATUS_ENUMS."""

    VIEWER = "viewer"
    DEVELOPER = "developer"
    REVIEWER = "reviewer"
    MAINTAINER = "maintainer"
    ADMIN = "admin"


PlanTier = Literal["starter", "team", "enterprise", "sovereign"]
ScopeType = Literal["org", "repo", "stack", "registry"]

assert tuple(r.value for r in RoleName) == DOMAIN_STATUS_ENUMS["role_name"]

ROLE_RANK: dict[str, int] = {
    "viewer": 10,
    "developer": 20,
    "reviewer": 30,
    "maintainer": 40,
    "admin": 50,
}

ROLE_PERMISSION_SLUGS: dict[str, tuple[str, ...]] = {
    "viewer": ("repo:read", "trail:read", "stack:read", "pipeline:read", "package:read"),
    "developer": (
        "repo:read",
        "repo:branch",
        "worktree:manage",
        "trail:create",
        "trail:read",
        "stack:create",
        "stack:read",
        "queue:enqueue",
        "pipeline:read",
        "package:read",
    ),
    "reviewer": (
        "repo:read",
        "trail:read",
        "trail:comment",
        "trail:approve",
        "waiver:request",
        "stack:read",
        "finding:triage",
    ),
    "maintainer": (
        "repo:read",
        "repo:write",
        "repo:protect",
        "trail:approve",
        "trail:merge",
        "waiver:approve",
        "queue:manage",
        "batch:override",
        "pipeline:run",
        "package:publish",
        "mirror:sync",
        "webhook:manage",
    ),
    "admin": (
        "org:manage",
        "user:manage",
        "role:grant",
        "apikey:admin",
        "audit:read",
        "repo:admin",
        "security:admin",
        "mcp:admin",
    ),
}

ALLOWED_API_KEY_SCOPES: frozenset[str] = frozenset(
    {
        "repo:read",
        "repo:write",
        "git:clone",
        "git:push",
        "trail:read",
        "trail:write",
        "trail:eval",
        "stack:write",
        "queue:write",
        "pipeline:read",
        "pipeline:trigger",
        "package:read",
        "package:write",
        "webhook:read",
        "webhook:write",
        "mcp:invoke",
        "audit:read",
        "admin:all",
    }
)

_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_SLUG_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")


def is_role_at_least(role: str, required: str) -> bool:
    """Return True when role meets or exceeds required privilege rank."""
    return ROLE_RANK.get(role.lower(), -1) >= ROLE_RANK.get(required.lower(), 999)


def expand_role_permissions(role: str) -> list[str]:
    """Return cumulative sorted permission slugs granted at or below role rank."""
    cutoff = ROLE_RANK.get(role.lower(), 0)
    merged: set[str] = set()
    for name, rank in ROLE_RANK.items():
        if rank <= cutoff:
            merged.update(ROLE_PERMISSION_SLUGS.get(name, ()))
    return sorted(merged)


def sanitize_email_address(raw: str | None) -> str | None:
    """Normalize email casing and reject malformed literals."""
    if raw is None:
        return None
    cleaned = raw.strip().lower()
    if cleaned and not _EMAIL_RE.match(cleaned):
        raise ValueError(f"Invalid email format: {raw!r}")
    return cleaned


def mask_key_material(prefix: str, total_visible: int = 12) -> str:
    """Render redacted display representation of an API key prefix."""
    head = (prefix or "ag_live_")[:total_visible]
    return f"{head}***redacted***"


def compute_org_stack_budget(max_stack_depth: int, plan_tier: str) -> dict[str, int]:
    """Derive org-level concurrency quotas from plan tier and stack depth."""
    tier_multipliers = {"starter": 1, "team": 3, "enterprise": 10, "sovereign": 25}
    factor = tier_multipliers.get(plan_tier, 2)
    return {
        "max_stack_depth": min(max(max_stack_depth, 1), 5),
        "max_concurrent_batches": factor * 2,
        "max_active_worktrees": factor * 12,
        "max_webhook_endpoints": factor * 10,
    }


class AuthPageMeta(BaseModel):
    model_config = ConfigDict(extra="ignore")
    total: int = 0
    limit: int = 50
    offset: int = 0
    has_more: bool = False


class OrganizationCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    slug: str | None = Field(default=None, max_length=64)
    name: str | None = Field(default=None, max_length=120)
    description: str = Field(default="", max_length=2000)
    plan_tier: PlanTier = "enterprise"
    max_stack_depth: int = Field(default=5, ge=1, le=5)
    default_branch: str = Field(default="main", max_length=64)
    is_active: bool = True

    @model_validator(mode="after")
    def _validate_org_fields(self) -> OrganizationCreate:
        fields = self.model_fields_set
        if "slug" in fields and self.slug is not None:
            if not _SLUG_RE.match(self.slug) or ".." in self.slug:
                raise ValueError("slug must match safe identifier pattern without '..'")
        if "default_branch" in fields and (not self.default_branch.strip() or ".." in self.default_branch):
            raise ValueError("default_branch must be a non-empty valid ref segment")
        if "plan_tier" in fields and "max_stack_depth" in fields:
            if self.plan_tier == "starter" and self.max_stack_depth > 3:
                raise ValueError("starter plan supports max_stack_depth <= 3")
        return self


class OrganizationUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = Field(default=None, max_length=120)
    description: str | None = Field(default=None, max_length=2000)
    plan_tier: PlanTier | None = None
    max_stack_depth: int | None = Field(default=None, ge=1, le=5)
    default_branch: str | None = Field(default=None, max_length=64)
    is_active: bool | None = None


class OrganizationResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    slug: str
    name: str
    description: str
    plan_tier: str
    max_stack_depth: int
    default_branch: str
    is_active: bool
    created_at: datetime
    updated_at: datetime


class OrganizationSummary(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str
    slug: str
    users_count: int = 0
    repos_count: int = 0
    active_trails_count: int = 0
    api_keys_active: int = 0
    quota: dict[str, int] = Field(default_factory=dict)


class OrganizationListResponse(AuthPageMeta):
    items: list[OrganizationResponse] = Field(default_factory=list)


class OrganizationFilterParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    plan_tier: PlanTier | None = None
    is_active: bool | None = None
    search: str | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class OrgQuotaSnapshot(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str
    plan_tier: str
    max_stack_depth: int
    max_concurrent_batches: int
    max_active_worktrees: int
    max_webhook_endpoints: int
    used_repos: int = 0
    used_users: int = 0


class BatchOrgActionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_ids: list[str] = Field(default_factory=list)
    action: Literal["activate", "deactivate", "reset_depth"] = "activate"


class UserCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    username: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=180)
    full_name: str | None = Field(default=None, max_length=140)
    password: str | None = Field(default=None, min_length=6, max_length=128)
    role: RoleName = RoleName.DEVELOPER
    is_agent_account: bool = False
    is_active: bool = True
    is_superuser: bool = False

    @model_validator(mode="after")
    def _validate_user_create(self) -> UserCreate:
        fields = self.model_fields_set
        if "email" in fields and self.email is not None:
            sanitize_email_address(self.email)
        if "username" in fields and self.username is not None and not _SLUG_RE.match(self.username):
            raise ValueError("username contains unsupported characters")
        if "is_agent_account" in fields and "is_superuser" in fields:
            if self.is_agent_account and self.is_superuser:
                raise ValueError("agent accounts cannot be provisioned as superusers")
        return self


class UserUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    full_name: str | None = Field(default=None, max_length=140)
    email: str | None = Field(default=None, max_length=180)
    role: RoleName | None = None
    is_active: bool | None = None
    is_agent_account: bool | None = None


class UserResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    org_id: str
    username: str
    email: str
    full_name: str
    role: str
    is_agent_account: bool
    is_active: bool
    is_superuser: bool
    last_login_at: datetime | None = None
    created_at: datetime
    updated_at: datetime


class UserListResponse(AuthPageMeta):
    items: list[UserResponse] = Field(default_factory=list)


class UserFilterParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = None
    role: RoleName | None = None
    is_agent_account: bool | None = None
    is_active: bool | None = None
    search: str | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class UserPasswordChangeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    current_password: str = Field(default="", min_length=1, max_length=128)
    new_password: str = Field(default="", min_length=8, max_length=128)

    @model_validator(mode="after")
    def _validate_distinct_passwords(self) -> UserPasswordChangeRequest:
        if "current_password" in self.model_fields_set and "new_password" in self.model_fields_set:
            if self.current_password == self.new_password:
                raise ValueError("new_password must differ from current_password")
        return self


class UserRolePromotionRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    target_role: RoleName
    reason: str = Field(default="", max_length=500)


class UserActivityDigest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user_id: str
    username: str
    active_keys: int = 0
    role_assignments: int = 0
    trails_created: int = 0
    comments_posted: int = 0
    last_login_at: datetime | None = None


class ApiKeyCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    user_id: str | None = Field(default=None, max_length=36)
    name: str | None = Field(default=None, max_length=120)
    scopes_json: list[str] = Field(default_factory=lambda: ["repo:read", "trail:read"])
    expires_at: datetime | None = None
    is_active: bool = True

    @model_validator(mode="after")
    def _validate_api_key_create(self) -> ApiKeyCreate:
        fields = self.model_fields_set
        if "scopes_json" in fields and self.scopes_json:
            invalid = sorted(set(self.scopes_json) - ALLOWED_API_KEY_SCOPES)
            if invalid:
                raise ValueError(f"Unsupported API key scopes: {invalid}")
        if "expires_at" in fields and "is_active" in fields:
            if self.expires_at is not None and self.expires_at.year < 2020 and self.is_active:
                raise ValueError("active API key cannot have pre-2020 expiration")
        return self


class ApiKeyUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    name: str | None = Field(default=None, max_length=120)
    scopes_json: list[str] | None = None
    is_active: bool | None = None
    expires_at: datetime | None = None


class ApiKeyResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    org_id: str
    user_id: str
    name: str
    key_prefix: str
    scopes_json: list[str]
    is_active: bool
    expires_at: datetime | None = None
    revoked_at: datetime | None = None
    last_used_at: datetime | None = None
    created_at: datetime


class ApiKeyIssuedResponse(ApiKeyResponse):
    raw_key: str
    warning: str = "Store this key securely; it is never returned again."


class ApiKeyListResponse(AuthPageMeta):
    items: list[ApiKeyResponse] = Field(default_factory=list)


class ApiKeyFilterParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = None
    user_id: str | None = None
    is_active: bool | None = None
    include_revoked: bool = False
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class ApiKeyRotateRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    expires_in_days: int = Field(default=90, ge=1, le=730)
    revoke_previous: bool = True


class ApiKeyRevokeRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    reason: str = Field(default="manual_revocation", max_length=240)


class ApiKeyUsageReport(BaseModel):
    model_config = ConfigDict(extra="ignore")
    key_id: str
    key_prefix_masked: str
    is_active: bool
    is_revoked: bool
    is_expired: bool
    scopes_count: int = 0


class RoleAssignmentCreate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = Field(default=None, max_length=36)
    user_id: str | None = Field(default=None, max_length=36)
    scope_type: ScopeType = "org"
    scope_id: str | None = Field(default=None, max_length=64)
    role_name: RoleName = RoleName.DEVELOPER
    permissions_json: list[str] | None = None
    granted_by: str | None = Field(default=None, max_length=36)
    expires_at: datetime | None = None

    @model_validator(mode="after")
    def _validate_role_assignment(self) -> RoleAssignmentCreate:
        fields = self.model_fields_set
        if "scope_type" in fields and "scope_id" in fields and self.scope_id is not None:
            if not self.scope_id.strip():
                raise ValueError("scope_id cannot be blank when explicitly supplied")
        if "role_name" in fields and "permissions_json" in fields and self.permissions_json:
            if self.role_name == RoleName.VIEWER and "role:grant" in self.permissions_json:
                raise ValueError("viewer role cannot carry role:grant permission")
        return self


class RoleAssignmentUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")
    role_name: RoleName | None = None
    permissions_json: list[str] | None = None
    expires_at: datetime | None = None


class RoleAssignmentResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: str
    org_id: str
    user_id: str
    scope_type: str
    scope_id: str
    role_name: str
    permissions_json: list[str]
    granted_by: str | None = None
    expires_at: datetime | None = None
    created_at: datetime


class RoleAssignmentListResponse(AuthPageMeta):
    items: list[RoleAssignmentResponse] = Field(default_factory=list)


class RoleFilterParams(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = None
    user_id: str | None = None
    scope_type: ScopeType | None = None
    role_name: RoleName | None = None
    limit: int = Field(default=50, ge=1, le=200)
    offset: int = Field(default=0, ge=0)


class RoleGrantBatchRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user_ids: list[str] = Field(default_factory=list)
    scope_type: ScopeType = "org"
    scope_id: str = ""
    role_name: RoleName = RoleName.VIEWER


class RolePermissionCheckRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user_id: str
    permission: str
    scope_type: ScopeType = "org"
    scope_id: str | None = None


class RolePermissionCheckResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    user_id: str
    permission: str
    allowed: bool
    matched_role: str | None = None
    scope_type: str


class LoginRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    email: str | None = None
    username: str | None = None
    password: str = ""

    @model_validator(mode="after")
    def _validate_login_identifier(self) -> LoginRequest:
        fields = self.model_fields_set
        if ("email" in fields or "username" in fields) and not (self.email or self.username):
            raise ValueError("Provide either email or username")
        return self


class RegisterRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str | None = None
    org_slug: str | None = None
    username: str | None = Field(default=None, max_length=64)
    email: str | None = Field(default=None, max_length=180)
    full_name: str | None = Field(default=None, max_length=140)
    password: str | None = Field(default=None, min_length=6, max_length=128)
    role: str = "developer"
    is_agent_account: bool = False

    @model_validator(mode="after")
    def _validate_register_payload(self) -> RegisterRequest:
        if "email" in self.model_fields_set and self.email is not None:
            sanitize_email_address(self.email)
        if "username" in self.model_fields_set and self.username is not None and " " in self.username:
            raise ValueError("username must not contain spaces")
        return self


class TokenResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    access_token: str
    token_type: str = "bearer"
    expires_in: int = 3600
    jti: str = ""
    user: UserResponse


class RefreshTokenRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    expires_minutes: int = Field(default=60, ge=5, le=1440)


class AuthMeResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    role: str
    org_id: str | None = None
    email: str | None = None
    username: str | None = None
    auth_method: str = "bearer"
    permissions: list[str] = Field(default_factory=list)


class LogoutResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    revoked: bool = True
    jti: str = ""
    detail: str = "Session token revoked"


class IntrospectRequest(BaseModel):
    model_config = ConfigDict(extra="ignore")
    token: str | None = None


class IntrospectResponse(BaseModel):
    model_config = ConfigDict(extra="ignore")
    active: bool
    sub: str | None = None
    org_id: str | None = None
    role: str | None = None
    jti: str | None = None
    exp: int | None = None
    revoked: bool = False


class AuthAuditSummary(BaseModel):
    model_config = ConfigDict(extra="ignore")
    org_id: str
    total_users: int = 0
    active_users: int = 0
    agent_accounts: int = 0
    active_api_keys: int = 0
    revoked_api_keys: int = 0
    role_counts: dict[str, int] = Field(default_factory=dict)


class AuthCapabilityMatrix(BaseModel):
    model_config = ConfigDict(extra="ignore")
    roles: list[str] = Field(default_factory=lambda: list(DOMAIN_STATUS_ENUMS["role_name"]))
    permissions_by_role: dict[str, list[str]] = Field(
        default_factory=lambda: {r: expand_role_permissions(r) for r in DOMAIN_STATUS_ENUMS["role_name"]}
    )
    allowed_api_key_scopes: list[str] = Field(default_factory=lambda: sorted(ALLOWED_API_KEY_SCOPES))


__all__ = [
    "ALLOWED_API_KEY_SCOPES",
    "ApiKeyCreate",
    "ApiKeyFilterParams",
    "ApiKeyIssuedResponse",
    "ApiKeyListResponse",
    "ApiKeyResponse",
    "ApiKeyRevokeRequest",
    "ApiKeyRotateRequest",
    "ApiKeyUpdate",
    "ApiKeyUsageReport",
    "AuthAuditSummary",
    "AuthCapabilityMatrix",
    "AuthMeResponse",
    "AuthPageMeta",
    "BatchOrgActionRequest",
    "IntrospectRequest",
    "IntrospectResponse",
    "LoginRequest",
    "LogoutResponse",
    "OrgQuotaSnapshot",
    "OrganizationCreate",
    "OrganizationFilterParams",
    "OrganizationListResponse",
    "OrganizationResponse",
    "OrganizationSummary",
    "OrganizationUpdate",
    "PlanTier",
    "RefreshTokenRequest",
    "RegisterRequest",
    "ROLE_PERMISSION_SLUGS",
    "ROLE_RANK",
    "RoleAssignmentCreate",
    "RoleAssignmentListResponse",
    "RoleAssignmentResponse",
    "RoleAssignmentUpdate",
    "RoleFilterParams",
    "RoleGrantBatchRequest",
    "RoleName",
    "RolePermissionCheckRequest",
    "RolePermissionCheckResponse",
    "ScopeType",
    "TokenResponse",
    "UserActivityDigest",
    "UserCreate",
    "UserFilterParams",
    "UserListResponse",
    "UserPasswordChangeRequest",
    "UserResponse",
    "UserRolePromotionRequest",
    "UserUpdate",
    "compute_org_stack_budget",
    "expand_role_permissions",
    "is_role_at_least",
    "mask_key_material",
    "sanitize_email_address",
]
