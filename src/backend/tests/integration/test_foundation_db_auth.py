"""Integration tests for 48-table ORM schema, Alembic round-trip, seed idempotency, SSRF guard, CORS, and credential middleware."""

from __future__ import annotations

import subprocess
import sys
from datetime import timedelta
from pathlib import Path

import pytest
from fastapi import HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from sqlalchemy.orm import sessionmaker

from anvilgit_base.api.utils.auto_codes import generate_change_id, generate_trail_code
from anvilgit_base.api.utils.exports import neutralize_csv_cell, rows_to_csv_bytes, sanitize_export_filename
from anvilgit_base.api.utils.pagination import paginate_sequence
from anvilgit_base.config import reset_settings_cache
from anvilgit_base.db.models import (
    ALL_MODEL_TABLES,
    ApiKey,
    AuditLog,
    Organization,
    User,
    build_foreign_key_graph,
    collect_table_row_counts,
    compute_audit_log_hash,
    validate_schema_completeness,
)
from anvilgit_base.db.seed import GENESIS_HASH, seed_demo_data
from anvilgit_base.db.session import build_engine, get_db, init_db
from anvilgit_base.main import create_app
from anvilgit_base.security import (
    clear_revoked_jtis,
    create_access_token,
    decode_access_token,
    generate_api_key,
    hash_password,
    revoke_jti,
    utc_now,
    validate_ssrf_url,
    verify_password,
)

REPO_ROOT = Path(__file__).resolve().parents[4]


def _make_isolated_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
    db_file = tmp_path / "integration.db"
    git_dir = tmp_path / "git_repos"
    git_dir.mkdir(exist_ok=True)
    monkeypatch.setenv("ANVILGIT_DATABASE_URL", f"sqlite:///{db_file.as_posix()}")
    monkeypatch.setenv("ANVILGIT_GIT_STORAGE_DIR", str(git_dir))
    monkeypatch.setenv("ANVILGIT_CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    reset_settings_cache()
    clear_revoked_jtis()

    engine = build_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)

    with SessionLocal() as session:
        seed_demo_data(session)

    app = create_app()

    def _override_get_db():
        db = SessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    return TestClient(app), app, SessionLocal, engine


def test_schema_completeness_and_seed_idempotency(tmp_path: Path) -> None:
    db_file = tmp_path / "seed.db"
    engine = build_engine(f"sqlite:///{db_file.as_posix()}")
    init_db(engine)
    report = validate_schema_completeness(34)
    assert report["meets_minimum"] is True
    assert report["table_count"] == 48
    assert len(ALL_MODEL_TABLES) == 48
    assert report["missing_in_registry"] == []
    assert report["extra_in_registry"] == []
    assert len(build_foreign_key_graph()) == 48

    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)
    with SessionLocal() as s1:
        first = seed_demo_data(s1)
        counts_1 = collect_table_row_counts(s1)
    with SessionLocal() as s2:
        second = seed_demo_data(s2)
        counts_2 = collect_table_row_counts(s2)
        assert first == second
        assert counts_1 == counts_2
        assert counts_2["organizations"] == 1
        assert counts_2["repositories"] == 3
        assert counts_2["agent_trails"] == 4
        assert counts_2["audit_logs"] == 4

        audits = s2.query(AuditLog).order_by(AuditLog.sequence.asc()).all()
        prev = GENESIS_HASH
        for row in audits:
            assert row.prev_hash == prev
            recomputed = compute_audit_log_hash(prev, row.sequence, row.actor_label, row.action, row.resource_type, row.resource_id, row.payload_json)
            assert row.entry_hash == recomputed
            prev = row.entry_hash
    engine.dispose()


def test_alembic_roundtrip_clean(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_test.db"
    env = {"ANVILGIT_DATABASE_URL": f"sqlite:///{db_file.as_posix()}", "PYTHONPATH": str(REPO_ROOT / "src" / "backend" / "base" / "src")}
    import os

    full_env = {**os.environ, **env}
    for cmd in (["upgrade", "head"], ["downgrade", "base"], ["upgrade", "head"]):
        proc = subprocess.run(
            [sys.executable, "-m", "alembic", *cmd],
            cwd=str(REPO_ROOT),
            env=full_env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
            check=False,
        )
        assert proc.returncode == 0, f"alembic {cmd} failed: {proc.stderr}"


def test_cors_outermost_and_forged_credentials_all_verbs(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client, app, SessionLocal, engine = _make_isolated_client(tmp_path, monkeypatch)
    try:
        # Confirm CORSMiddleware is OUTERMOST
        assert app.user_middleware[0].cls is CORSMiddleware

        origin = "http://localhost:5173"
        # Unauth open routes stay 200; /api/v1/auth/me stays 401
        assert client.get("/health").status_code == 200
        assert client.get("/ready").status_code == 200
        assert client.get("/metrics").status_code == 200
        assert client.get("/api/v1/health").status_code == 200

        me_unauth = client.get("/api/v1/auth/me", headers={"Origin": origin})
        assert me_unauth.status_code == 401
        assert me_unauth.headers.get("access-control-allow-origin") == origin

        # Valid JWT works, revoked JTI fails 401 + ACAO
        with SessionLocal() as db:
            admin = db.query(User).filter(User.username == "vanceshelby").one()
            org = db.query(Organization).filter(Organization.slug == "anvil-labs").one()
            raw_key, pfx, key_hash = generate_api_key()
            db.add(
                ApiKey(
                    org_id=org.id,
                    user_id=admin.id,
                    name="Active Test Key",
                    key_prefix=pfx,
                    key_hash=key_hash,
                    scopes_json=["repo:read"],
                    is_active=True,
                    expires_at=utc_now() + timedelta(days=1),
                )
            )
            expired_raw, exp_pfx, exp_hash = generate_api_key()
            db.add(
                ApiKey(
                    org_id=org.id,
                    user_id=admin.id,
                    name="Expired Test Key",
                    key_prefix=exp_pfx,
                    key_hash=exp_hash,
                    scopes_json=["repo:read"],
                    is_active=True,
                    expires_at=utc_now() - timedelta(minutes=5),
                )
            )
            db.commit()
            token, claims = create_access_token(admin.id, org_id=org.id, role=admin.role, email=admin.email)

        assert decode_access_token(token)["sub"] == admin.id
        assert client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}", "Origin": origin}).status_code == 200
        assert client.get("/api/v1/auth/me", headers={"X-API-Key": raw_key, "Origin": origin}).status_code == 200
        assert client.get("/api/v1/auth/me", headers={"X-API-Key": expired_raw, "Origin": origin}).status_code == 401

        revoke_jti(claims["jti"], claims["exp"])
        bad_headers_list = [
            {"Authorization": "Bearer forged.jwt.token", "Origin": origin},
            {"Authorization": "Bearer ", "Origin": origin},
            {"Authorization": "Basic dXNlcjpwYXNz", "Origin": origin},
            {"Authorization": f"Bearer {token}", "Origin": origin},
            {"X-API-Key": "ag_live_forged_key", "Origin": origin},
            {"X-API-Key": expired_raw, "Origin": origin},
        ]
        verbs = ("GET", "POST", "PUT", "PATCH", "DELETE")
        for target in ("/api/v1/auth/me", "/health"):
            for verb in verbs:
                for hdrs in bad_headers_list:
                    resp = client.request(verb, target, headers=hdrs)
                    assert resp.status_code == 401, f"Expected 401 for {verb} {target} with {hdrs}, got {resp.status_code}"
                    assert resp.headers.get("access-control-allow-origin") == origin

        # OPTIONS preflight exempt from credential rejection
        preflight = client.options(
            "/api/v1/auth/me",
            headers={
                "Origin": origin,
                "Access-Control-Request-Method": "POST",
                "Authorization": "Bearer forged.jwt.token",
            },
        )
        assert preflight.status_code == 200
        assert preflight.headers.get("access-control-allow-origin") == origin
    finally:
        engine.dispose()
        reset_settings_cache()


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://2130706433/admin",
        "http://0x7f000001/",
        "http://0177.0.0.1/",
        "http://127.1/",
        "http://127.0.1/",
        "http://[::ffff:127.0.0.1]/",
        "http://[::ffff:169.254.169.254]/latest",
        "http://100.64.0.1/internal",
        "http://100.100.100.200/latest/meta-data",
        "http://198.18.0.1/bench",
        "http://[fd00:ec2::254]/latest/meta-data",
        "http://0.0.0.0:8080/",
        "http://10.0.0.5/",
        "http://172.16.4.2/",
        "http://192.168.1.10/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "https://user:pass@example.com/hook",
        "https://example.com/a\r\nX-Injected: 1",
        "file:///etc/passwd",
        "gopher://127.0.0.1:6379/_INFO",
    ],
)
def test_ssrf_blocks_all_vectors_with_http_400(bad_url: str) -> None:
    with pytest.raises(HTTPException) as exc_info:
        validate_ssrf_url(bad_url)
    assert exc_info.value.status_code == 400


def test_security_and_api_utils() -> None:
    assert validate_ssrf_url("https://hooks.example.com/anvilgit") == "https://hooks.example.com/anvilgit"
    encoded = hash_password("StrongForge!99", iterations=50_000)
    assert verify_password("StrongForge!99", encoded) is True
    assert verify_password("WrongPass", encoded) is False

    assert neutralize_csv_cell("=CMD|' /C calc'!A0").startswith("'")
    assert neutralize_csv_cell(" +1+1").startswith("'")
    assert neutralize_csv_cell("@SUM(A1:A2)").startswith("'")
    csv_bytes = rows_to_csv_bytes([{"code": "TRL-0001", "title": "=1+1"}])
    assert b"'=1+1" in csv_bytes
    assert "/" not in sanitize_export_filename("../../evil.csv")
    assert generate_trail_code(42) == "TRL-0042"
    assert len(generate_change_id("seed-1")) == 12
    page = paginate_sequence(list(range(10)), limit=4, offset=2)
    assert page.items == [2, 3, 4, 5] and page.total == 10 and page.has_more is True
